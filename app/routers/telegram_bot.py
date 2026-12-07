"""Telegram-бот QOSYU.

Принципы безопасности:
- токен берётся ТОЛЬКО из переменной окружения TELEGRAM_BOT_TOKEN;
- никакие пароли в переписке не запрашиваются и не хранятся:
  аккаунт привязывается к telegram_chat_id;
- бот работает с БД напрямую, без HTTP-запросов к собственному API.

Навигация — постоянные кнопки внизу чата (своё меню у бизнеса, переработчика,
администратора и у ещё не зарегистрированного пользователя); команды со «/»
остаются для тех, кто к ним привык.
"""

import asyncio
import logging
import re
import secrets

import httpx
from sqlalchemy import func, select
from telegram import (
    BotCommand,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
    Update,
)
from telegram.error import TelegramError
from telegram.ext import (
    Application,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)

from auth import get_password_hash
from config import settings
from database import async_session_maker
from security import rate_limiter
from services import telegram_notify
from models import PilotApplication, RequestStatus, User, UserRole, WasteRequest, WasteType
from services.esg import CO2E_FORMULA_RU, calculate_co2_saved, collected_weights_query

logger = logging.getLogger("qosyu.bot")

# Состояния диалогов
REG_COMPANY = 0
REQ_TYPE, REQ_WEIGHT, REQ_LOCATION = range(1, 4)
LINK_CODE = 4

WASTE_LABELS = {
    "plastic": "♻️ Пластик",
    "cardboard": "📦 Картон",
    "glass": "🍾 Стекло",
    "metal": "🔩 Металл",
}

STATUS_LABELS = {
    "pending": "⏳ ожидает",
    "clustered": "🧩 в зоне сбора",
    "assigned": "🚚 назначен вывоз",
    "collected": "✅ вывезено",
    "verified": "✔️ подтверждено",
}

# ---------- Кнопки внизу чата ----------

BTN_CREATE = "📝 Создать заявку"
BTN_MY = "📋 Мои заявки"
BTN_ESG = "🌱 ESG-отчёт"
BTN_HELP = "❓ Помощь"
BTN_START = "🚀 Зарегистрироваться"
BTN_LINK = "🔗 Привязать аккаунт"
BTN_CANCEL = "❌ Отмена"
BTN_PENDING = "🧾 На проверке"
BTN_STATS = "📊 Метрики пилота"
BTN_PILOTS = "📨 Заявки на пилот"
MENU_LABELS = (BTN_CREATE, BTN_MY, BTN_ESG, BTN_HELP, BTN_START, BTN_LINK, BTN_CANCEL,
               BTN_PENDING, BTN_STATS, BTN_PILOTS)
WEIGHT_PRESETS = (("5", "10", "20"), ("50", "100", "200"))


def button(*labels: str) -> filters.MessageFilter:
    """Сообщение — ровно текст одной из кнопок."""
    return filters.Regex("^(" + "|".join(re.escape(label) for label in labels) + ")$")


# Свободный ввод внутри диалога: не команда и не кнопка меню.
FREE_TEXT = filters.TEXT & ~filters.COMMAND & ~button(*MENU_LABELS)


def _keyboard(rows, placeholder: str = "Выберите действие кнопкой ниже") -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(rows, resize_keyboard=True, is_persistent=True,
                               input_field_placeholder=placeholder)


def menu_for(user: User | None) -> ReplyKeyboardMarkup | ReplyKeyboardRemove:
    """Главное меню под роль; у заблокированного аккаунта кнопок нет."""
    if user is None:
        return _keyboard([[BTN_START], [BTN_LINK, BTN_HELP]])
    if not user.is_active:
        return ReplyKeyboardRemove()
    if user.role == UserRole.ADMIN:
        return _keyboard([[BTN_PENDING, BTN_STATS], [BTN_PILOTS, BTN_HELP]])
    if user.role == UserRole.SME:
        return _keyboard([[BTN_CREATE], [BTN_MY, BTN_ESG], [BTN_HELP]])
    return _keyboard([[BTN_HELP]])


def cancel_keyboard(placeholder: str) -> ReplyKeyboardMarkup:
    return _keyboard([[BTN_CANCEL]], placeholder)


def weight_keyboard() -> ReplyKeyboardMarkup:
    return _keyboard([*map(list, WEIGHT_PRESETS), [BTN_CANCEL]], "Вес в кг, например 15")


def location_keyboard() -> ReplyKeyboardMarkup:
    return _keyboard([[KeyboardButton("📍 Отправить геолокацию", request_location=True)], [BTN_CANCEL]],
                     "или: широта долгота")


def waste_type_keyboard() -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(label, callback_data=value)]
        for value, label in WASTE_LABELS.items()
    ]
    rows.append([InlineKeyboardButton("❌ Отмена", callback_data="cancel")])
    return InlineKeyboardMarkup(rows)


async def show(update: Update, text: str, markup=None):
    """Нажата inline-кнопка — правим это сообщение; иначе отвечаем новым.

    Клавиатуру внизу чата можно прислать только новым сообщением."""
    query = update.callback_query
    if query is not None and not isinstance(markup, (ReplyKeyboardMarkup, ReplyKeyboardRemove)):
        await query.edit_message_text(text, reply_markup=markup, disable_web_page_preview=True)
    else:
        await update.effective_message.reply_text(text, reply_markup=markup, disable_web_page_preview=True)


BLOCKED_TEXT = "⛔ Аккаунт заблокирован. Свяжитесь с оператором QOSYU."
NOT_REGISTERED_TEXT = "Сначала зарегистрируйтесь — кнопка «🚀 Зарегистрироваться» внизу."
# Попыток привязки с одного чата за 10 минут.
LINK_ATTEMPTS = 5
# Заявок из бота на один аккаунт за час (как у веб-формы).
BOT_REQUESTS_PER_HOUR = 30


async def find_chat_user(chat_id: int) -> User | None:
    """Аккаунт, привязанный к чату, в том числе заблокированный."""
    async with async_session_maker() as db:
        result = await db.execute(select(User).where(User.telegram_chat_id == chat_id))
        return result.scalar_one_or_none()


async def get_bot_user(chat_id: int) -> User | None:
    """Только активный аккаунт: заблокированный пользователь не работает и через бота."""
    user = await find_chat_user(chat_id)
    return user if user is not None and user.is_active else None


def greeting(user: User) -> str:
    if user.role == UserRole.ADMIN:
        return ("🛠 Панель администратора QOSYU\n\n"
                f"{BTN_PENDING} — одобрить или заблокировать новых переработчиков\n"
                f"{BTN_STATS} — цифры за 30 дней\n"
                f"{BTN_PILOTS} — последние обращения с сайта")
    if user.role == UserRole.RECYCLER:
        text = (f"👋 {user.company_name}, сюда приходят уведомления QOSYU.\n"
                "Зоны, маршруты и вывоз — в кабинете на сайте qosyu.com.")
        if not user.is_approved:
            text += "\n\n⏳ Аккаунт ждёт проверки администратором."
        return text
    return (f"👋 С возвращением, {user.company_name}!\n\n"
            "QOSYU — цифровая первая миля переработки.\n"
            "Создавайте заявки на вывоз вторсырья за 20 секунд — кнопки внизу.")


# ---------- Старт и регистрация ----------

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    # Ссылка с сайта t.me/<бот>?start=<код> приходит как «/start <код>»: привязываем сразу.
    args = getattr(context, "args", None)
    if args:
        await redeem_link_code(update, args[0])
        return ConversationHandler.END
    user = await find_chat_user(update.effective_chat.id)
    if user and not user.is_active:
        await update.message.reply_text(BLOCKED_TEXT, reply_markup=ReplyKeyboardRemove())
        return ConversationHandler.END
    if user:
        await update.message.reply_text(greeting(user), reply_markup=menu_for(user))
        return ConversationHandler.END
    await update.message.reply_text(
        "👋 Здравствуйте! Это бот QOSYU — цифровой платформы первой мили "
        "экологической логистики.\n\n"
        "Мы объединяем небольшие партии вторсырья от бизнеса в выгодные "
        "маршруты для переработчиков.\n\n"
        "Регистрируясь, вы соглашаетесь с политикой конфиденциальности: "
        "https://qosyu.com/privacy\n\n"
        "Как называется ваша компания (кафе, магазин, офис)?",
        reply_markup=cancel_keyboard("Название компании"),
        disable_web_page_preview=True,
    )
    return REG_COMPANY


async def register_company(update: Update, context: ContextTypes.DEFAULT_TYPE):
    company = " ".join(update.message.text.split())[:120]
    if len(company) < 2:
        await update.message.reply_text("Название слишком короткое, попробуйте ещё раз:")
        return REG_COMPANY
    chat_id = update.effective_chat.id
    async with async_session_maker() as db:
        result = await db.execute(select(User).where(User.telegram_chat_id == chat_id))
        if result.scalar_one_or_none() is None:
            # Синтетический email и случайный пароль: вход только через Telegram
            db.add(
                User(
                    email=f"tg-{chat_id}@telegram.qosyu.kz",
                    hashed_password=get_password_hash(secrets.token_urlsafe(24)),
                    company_name=company,
                    role=UserRole.SME,
                    telegram_chat_id=chat_id,
                    consent_at=func.now(),
                )
            )
            await db.commit()
    await update.message.reply_text(
        f"✅ Готово! Компания «{company}» зарегистрирована.\n\n"
        f"Чтобы сдать вторсырьё, нажмите «{BTN_CREATE}» внизу.",
        reply_markup=menu_for(await find_chat_user(chat_id)),
    )
    return ConversationHandler.END


# ---------- Создание заявки ----------

async def create_request_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.callback_query is not None:
        await update.callback_query.answer()
    context.user_data.clear()
    user = await get_bot_user(update.effective_chat.id)
    if not user:
        await show(update, NOT_REGISTERED_TEXT, menu_for(await find_chat_user(update.effective_chat.id)))
        return ConversationHandler.END
    if user.role != UserRole.SME:
        await show(update, "Заявки на вывоз создаёт бизнес-аккаунт.")
        return ConversationHandler.END
    await show(update, "📝 Новая заявка на вывоз.\n\nВыберите тип вторсырья:", waste_type_keyboard())
    return REQ_TYPE


async def select_waste_type(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if query.data == "cancel":
        await query.edit_message_text("Создание заявки отменено.")
        return ConversationHandler.END
    context.user_data["waste_type"] = query.data
    await query.edit_message_text(f"Тип: {WASTE_LABELS.get(query.data, query.data)}")
    await query.message.reply_text(
        "Сколько килограммов? Нажмите кнопку или введите число:", reply_markup=weight_keyboard()
    )
    return REQ_WEIGHT


async def enter_weight(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        weight = float(update.message.text.strip().replace(",", "."))
        if not (0 < weight <= 50_000):
            raise ValueError
    except ValueError:
        await update.message.reply_text("Введите число от 1 до 50000:")
        return REQ_WEIGHT
    context.user_data["weight"] = weight
    await update.message.reply_text(
        f"Вес: {weight} кг\n\n"
        "Отправьте геолокацию точки сбора кнопкой ниже\n"
        "или введите координаты текстом: широта долгота\n"
        "(например: 47.1167 51.8833)",
        reply_markup=location_keyboard(),
    )
    return REQ_LOCATION


async def enter_location(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.message.location:
        latitude = update.message.location.latitude
        longitude = update.message.location.longitude
    else:
        try:
            parts = update.message.text.strip().split()
            latitude, longitude = float(parts[0]), float(parts[1])
            if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
                raise ValueError
        except (ValueError, IndexError):
            await update.message.reply_text(
                "Неверный формат. Отправьте геолокацию или два числа через пробел:"
            )
            return REQ_LOCATION

    user = await get_bot_user(update.effective_chat.id)
    if not user or user.role != UserRole.SME:
        context.user_data.clear()
        await update.message.reply_text(NOT_REGISTERED_TEXT, reply_markup=menu_for(user))
        return ConversationHandler.END
    if not await rate_limiter.hit(f"bot-request:{user.id}", BOT_REQUESTS_PER_HOUR, 3600):
        context.user_data.clear()
        await update.message.reply_text(
            "Слишком много заявок за час. Попробуйте позже.", reply_markup=menu_for(user)
        )
        return ConversationHandler.END

    waste_type = context.user_data.get("waste_type", "cardboard")
    weight = context.user_data.get("weight", 1.0)
    async with async_session_maker() as db:
        new_req = WasteRequest(
            sme_id=user.id,
            waste_type=WasteType(waste_type),
            weight_kg=weight,
            latitude=latitude,
            longitude=longitude,
            location_geom=func.ST_SetSRID(func.ST_MakePoint(longitude, latitude), 4326),
            status=RequestStatus.PENDING,
        )
        db.add(new_req)
        await db.commit()
        await db.refresh(new_req)

    await update.message.reply_text(
        "✅ Заявка создана!\n\n"
        f"📋 Номер: #{new_req.id}\n"
        f"♻️ Тип: {WASTE_LABELS.get(waste_type, waste_type)}\n"
        f"⚖️ Вес: {weight} кг\n\n"
        "AI объединит вашу заявку с соседними в общий маршрут — "
        "мы сообщим дату вывоза.",
        reply_markup=menu_for(user),
    )
    context.user_data.clear()
    # Оператор узнаёт о заявке из бота так же, как о заявке с сайта; send_alert не падает.
    await telegram_notify.send_alert(telegram_notify.request_text(new_req, user.company_name))
    return ConversationHandler.END


# ---------- Мои заявки и ESG ----------

async def my_requests(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.callback_query is not None:
        await update.callback_query.answer()
    user = await get_bot_user(update.effective_chat.id)
    if not user:
        await show(update, NOT_REGISTERED_TEXT, menu_for(await find_chat_user(update.effective_chat.id)))
        return ConversationHandler.END
    async with async_session_maker() as db:
        result = await db.execute(
            select(WasteRequest)
            .where(WasteRequest.sme_id == user.id)
            .order_by(WasteRequest.created_at.desc())
            .limit(10)
        )
        reqs = result.scalars().all()
    if not reqs:
        await show(update, f"У вас пока нет заявок. Создайте первую — «{BTN_CREATE}» внизу.")
        return ConversationHandler.END
    lines = ["📋 Ваши последние заявки:\n"]
    for r in reqs:
        status = STATUS_LABELS.get(r.status.value, r.status.value)
        label = WASTE_LABELS.get(r.waste_type.value, r.waste_type.value)
        lines.append(f"#{r.id} · {label} · {r.weight_kg} кг · {status}")
    await show(update, "\n".join(lines))
    return ConversationHandler.END


async def esg_report(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.callback_query is not None:
        await update.callback_query.answer()
    user = await get_bot_user(update.effective_chat.id)
    if not user:
        await show(update, NOT_REGISTERED_TEXT, menu_for(await find_chat_user(update.effective_chat.id)))
        return ConversationHandler.END
    async with async_session_maker() as db:
        result = await db.execute(
            collected_weights_query().where(
                WasteRequest.sme_id == user.id,
                WasteRequest.status.in_([RequestStatus.COLLECTED, RequestStatus.VERIFIED]),
            )
        )
        total, cardboard_kg = result.one()
    co2 = calculate_co2_saved(cardboard_kg)
    await show(
        update,
        "🌱 Ваш ESG-отчёт\n\n"
        f"♻️ Передано на переработку: {round(total, 1)} кг\n"
        f"🌍 {co2} кг CO₂-экв.\n{CO2E_FORMULA_RU}\n"
        f"🌳 Эквивалент деревьев: {round(co2 / 22.0, 1)}\n\n"
        "Полная отчётность доступна в личном кабинете на сайте.",
    )
    return ConversationHandler.END


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    user = await find_chat_user(update.effective_chat.id)
    await update.message.reply_text("Действие отменено.", reply_markup=menu_for(user))
    return ConversationHandler.END


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = await find_chat_user(update.effective_chat.id)
    if user is None:
        text = (f"{BTN_START} — бизнес-аккаунт за минуту, без пароля\n"
                f"{BTN_LINK} — если вы уже зарегистрированы на сайте: "
                "код выдаётся в личном кабинете, кнопка «Привязать Telegram»")
    elif user.role == UserRole.ADMIN:
        text = greeting(user)
    elif user.role == UserRole.SME:
        text = (f"{BTN_CREATE} — тип → вес → геолокация, 20 секунд\n"
                f"{BTN_MY} — статусы последних заявок\n"
                f"{BTN_ESG} — сколько вы сдали и сколько CO₂ сэкономлено\n\n"
                "О вывозе мы напишем сюда же.")
    else:
        text = greeting(user)
    await update.message.reply_text(
        f"🤖 QOSYU Bot — всё делается кнопками внизу.\n\n{text}\n\n{BTN_CANCEL} — прервать любое действие.",
        reply_markup=menu_for(user),
    )
    return ConversationHandler.END


async def unknown_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Любой текст вне диалога: возвращаем кнопки (например, если клавиатуру скрыли)."""
    user = await find_chat_user(update.effective_chat.id)
    if user is not None and not user.is_active:
        await update.message.reply_text(BLOCKED_TEXT, reply_markup=ReplyKeyboardRemove())
        return
    await update.message.reply_text("Выберите действие кнопкой внизу 👇", reply_markup=menu_for(user))


# ---------- Привязка веб-аккаунта ----------

async def link_account(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """«/link <код>» сразу, либо кнопка/«/link» без кода — тогда ждём код сообщением."""
    args = getattr(context, "args", None)
    if args:
        await redeem_link_code(update, args[0])
        return ConversationHandler.END
    await update.message.reply_text(
        "🔗 Пришлите код из личного кабинета на сайте qosyu.com\n"
        "(кнопка «Привязать Telegram», код действует 10 минут).",
        reply_markup=cancel_keyboard("Код из личного кабинета"),
    )
    return LINK_CODE


async def link_code_entered(update: Update, context: ContextTypes.DEFAULT_TYPE):
    finished = await redeem_link_code(update, update.message.text)
    return ConversationHandler.END if finished else LINK_CODE


async def redeem_link_code(update: Update, code: str) -> bool:
    """Привязка Telegram к веб-аккаунту по одноразовому коду. True — диалог окончен."""
    from services.link_codes import redeem

    chat_id = update.effective_chat.id
    if not await rate_limiter.hit(f"tg-link-attempt:{chat_id}", LINK_ATTEMPTS, 600):
        await update.message.reply_text(
            "Слишком много попыток. Повторите через 10 минут.", reply_markup=ReplyKeyboardRemove()
        )
        return True
    user_id = await redeem(code)
    if user_id is None:
        await update.message.reply_text(
            "❌ Код неверный или просрочен. Пришлите код ещё раз "
            f"или нажмите «{BTN_CANCEL}»."
        )
        return False
    async with async_session_maker() as db:
        # Отвязываем этот chat_id от любого другого аккаунта
        old = await db.execute(select(User).where(User.telegram_chat_id == chat_id))
        old_user = old.scalar_one_or_none()
        if old_user is not None and old_user.id != user_id:
            old_user.telegram_chat_id = None
        target = await db.get(User, user_id)
        if target is None or not target.is_active:
            await update.message.reply_text("❌ Аккаунт не найден или заблокирован.",
                                            reply_markup=ReplyKeyboardRemove())
            return True
        target.telegram_chat_id = chat_id
        await db.commit()
    await update.message.reply_text(
        f"✅ Готово! Telegram привязан к аккаунту «{target.company_name}».\n\n"
        "Уведомления будут приходить сюда.\n\n" + greeting(target),
        reply_markup=menu_for(target),
    )
    return True


# ---------- Панель администратора ----------

async def get_bot_admin(chat_id: int) -> User | None:
    user = await get_bot_user(chat_id)
    return user if user is not None and user.role == UserRole.ADMIN else None


async def admin_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    admin = await get_bot_admin(update.effective_chat.id)
    if not admin:
        await update.message.reply_text(
            "Команда доступна администратору. Привяжите Telegram в кабинете администратора на сайте."
        )
        return ConversationHandler.END
    await update.message.reply_text(greeting(admin), reply_markup=menu_for(admin))
    return ConversationHandler.END


async def admin_menu_button(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Кнопки администратора внизу чата. Роль проверяется при каждом нажатии."""
    if not await get_bot_admin(update.effective_chat.id):
        await update.message.reply_text(
            "Доступно администратору.", reply_markup=menu_for(await find_chat_user(update.effective_chat.id))
        )
        return ConversationHandler.END
    pressed = update.message.text
    markup = None
    if pressed == BTN_PENDING:
        text, markup = await pending_recyclers_view()
    elif pressed == BTN_STATS:
        text = await pilot_stats_text()
    else:
        text = await pilot_apps_text()
    await update.message.reply_text(text, reply_markup=markup, disable_web_page_preview=True)
    return ConversationHandler.END


async def pending_recyclers_view(note: str = "") -> tuple[str, InlineKeyboardMarkup | None]:
    async with async_session_maker() as db:
        waiting = (await db.execute(
            select(User).where(User.role == UserRole.RECYCLER, User.is_approved.is_(False),
                               User.is_active.is_(True)).order_by(User.id).limit(10)
        )).scalars().all()
    if not waiting:
        return (note + "Нет переработчиков на проверке ✅").strip(), None
    lines = [note + "🧾 Ждут одобрения (✅ — одобрить, 🚫 — заблокировать):", ""]
    rows = []
    for u in waiting:
        name = (u.company_name or "—")[:40]
        lines.append(f"#{u.id} · {name} · {u.email} · {u.created_at:%d.%m}" if u.created_at else f"#{u.id} · {name}")
        rows.append([InlineKeyboardButton(f"✅ #{u.id} {name[:18]}", callback_data=f"adm:ok:{u.id}"),
                     InlineKeyboardButton("🚫", callback_data=f"adm:block:{u.id}")])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


async def pilot_stats_text() -> str:
    from services import pilot_metrics

    async with async_session_maker() as db:
        requests, trips, runs = await pilot_metrics.load(db, 30)
    return pilot_metrics.telegram_text(pilot_metrics.summarize(requests, trips, runs, 30))


async def pilot_apps_text() -> str:
    async with async_session_maker() as db:
        apps = (await db.execute(
            select(PilotApplication).order_by(PilotApplication.id.desc()).limit(5)
        )).scalars().all()
    return "📨 Последние заявки на пилот:\n\n" + ("\n\n".join(
        f"#{a.id} · {a.company_name}\n{a.contact}" + (f"\n{a.comment[:200]}" if a.comment else "")
        for a in apps) if apps else "пока нет")


async def moderate_recycler(user_id: int, approve: bool) -> str:
    async with async_session_maker() as db:
        target = await db.get(User, user_id)
        if target is None or target.role != UserRole.RECYCLER:
            return f"#{user_id}: переработчик не найден.\n\n"
        if approve:
            target.is_approved = True
        else:
            target.is_active = False
        await db.commit()
        name = target.company_name or "—"
    if not approve:
        from services.chat_manager import manager

        await manager.close_user(user_id)
    return f"{'✅ Одобрен' if approve else '🚫 Заблокирован'}: #{user_id} · {name}\n\n"


async def admin_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    # Права проверяются при каждом нажатии: кнопки могли остаться в старом сообщении.
    if not await get_bot_admin(update.effective_chat.id):
        await query.edit_message_text("Недостаточно прав.")
        return
    parts = (query.data or "").split(":")
    action = parts[1] if len(parts) > 1 else "menu"
    markup = None
    if action in ("ok", "block") and len(parts) == 3 and parts[2].isdigit():
        note = await moderate_recycler(int(parts[2]), approve=action == "ok")
        text, markup = await pending_recyclers_view(note)
    elif action == "pending":
        text, markup = await pending_recyclers_view()
    elif action == "stats":
        text = await pilot_stats_text()
    elif action == "pilots":
        text = await pilot_apps_text()
    else:
        text = "🛠 Панель администратора — кнопки внизу чата."
    await query.edit_message_text(text, reply_markup=markup, disable_web_page_preview=True)


# ---------- Сборка ----------

def menu_handlers() -> list:
    """Кнопки и команды, которые завершают текущий диалог и сразу выполняются."""
    return [
        MessageHandler(button(BTN_MY), my_requests),
        MessageHandler(button(BTN_ESG), esg_report),
        MessageHandler(button(BTN_HELP), help_command),
        MessageHandler(button(BTN_PENDING, BTN_STATS, BTN_PILOTS), admin_menu_button),
        MessageHandler(button(BTN_CANCEL), cancel),
        CommandHandler("cancel", cancel),
        CommandHandler("help", help_command),
        CommandHandler("admin", admin_command),
    ]


def setup_bot() -> Application:
    application = Application.builder().token(settings.TELEGRAM_BOT_TOKEN).build()

    # Один диалог на чат: нажатие другой кнопки в середине диалога его прерывает
    # (allow_reentry — для кнопок, начинающих новый диалог; menu_handlers — для остальных).
    dialog = ConversationHandler(
        entry_points=[
            CommandHandler("start", start),
            MessageHandler(button(BTN_START), start),
            CallbackQueryHandler(create_request_start, pattern="^create$"),
            MessageHandler(button(BTN_CREATE), create_request_start),
            CommandHandler("link", link_account),
            MessageHandler(button(BTN_LINK), link_account),
        ],
        states={
            REG_COMPANY: [MessageHandler(FREE_TEXT, register_company)],
            REQ_TYPE: [
                CallbackQueryHandler(
                    select_waste_type, pattern="^(plastic|cardboard|glass|metal|cancel)$"
                )
            ],
            REQ_WEIGHT: [MessageHandler(FREE_TEXT, enter_weight)],
            REQ_LOCATION: [MessageHandler(FREE_TEXT | filters.LOCATION, enter_location)],
            LINK_CODE: [MessageHandler(FREE_TEXT, link_code_entered)],
        },
        fallbacks=menu_handlers(),
        allow_reentry=True,
    )

    application.add_handler(dialog)
    for handler in menu_handlers():
        application.add_handler(handler)
    application.add_handler(CallbackQueryHandler(admin_callback, pattern="^adm:"))
    # Inline-кнопки из старых сообщений продолжают работать.
    application.add_handler(CallbackQueryHandler(my_requests, pattern="^my$"))
    application.add_handler(CallbackQueryHandler(esg_report, pattern="^esg$"))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, unknown_text))
    return application


# Имя бота из Telegram (getMe) — сайт строит по нему ссылку t.me/<бот>?start=<код>.
running_username: str | None = None

BOT_COMMANDS = (
    ("start", "Главное меню"),
    ("help", "Что умеет бот"),
    ("cancel", "Отменить действие"),
)


async def run_bot():
    """Запускается фоновой задачей из lifespan FastAPI."""
    if not settings.TELEGRAM_BOT_TOKEN:
        return
    try:
        application = setup_bot()
        await application.initialize()
        await application.start()
        global running_username
        running_username = application.bot.username
        try:
            await application.bot.set_my_commands([BotCommand(*c) for c in BOT_COMMANDS])
        except TelegramError as exc:
            logger.warning("Меню команд не обновлено: %s", type(exc).__name__)
        # Сообщения, присланные, пока сервис спал, обрабатываются после пробуждения.
        await application.updater.start_polling(drop_pending_updates=False)
        logger.info("Telegram-бот запущен")
        try:
            while True:
                await asyncio.sleep(3600)
        except asyncio.CancelledError:
            logger.info("Останавливаю Telegram-бота...")
            await application.updater.stop()
            await application.stop()
            await application.shutdown()
            raise
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.exception("Ошибка Telegram-бота (бот отключён, API продолжает работать)")


async def send_notification(chat_id: int, text: str):
    """Служебная отправка уведомления пользователю."""
    if not settings.TELEGRAM_BOT_TOKEN:
        return
    url = f"https://api.telegram.org/bot{settings.TELEGRAM_BOT_TOKEN}/sendMessage"
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            await client.post(url, json={"chat_id": chat_id, "text": text})
    except httpx.HTTPError:
        logger.warning("Не удалось отправить Telegram-уведомление chat_id=%s", chat_id)
