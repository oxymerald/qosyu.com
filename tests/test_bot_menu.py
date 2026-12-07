"""Bottom-of-chat buttons in the Telegram bot: menus per role and dialog routing."""
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, patch

from telegram import CallbackQuery, Chat, Message, MessageEntity, ReplyKeyboardMarkup, ReplyKeyboardRemove, Update
from telegram import User as TgUser
from telegram.ext import ConversationHandler, ExtBot

from config import settings
from models import UserRole
from routers import telegram_bot as bot

TG_USER = TgUser(id=42, first_name="Test", is_bot=False)
CHAT = Chat(id=42, type="private")


def message_update(text, update_id=1):
    # Telegram marks "/command" with a bot_command entity; filters.COMMAND relies on it.
    entities = [MessageEntity(MessageEntity.BOT_COMMAND, 0, len(text.split()[0]))] if text.startswith("/") else None
    msg = Message(message_id=update_id, date=datetime.now(timezone.utc), chat=CHAT, from_user=TG_USER,
                  text=text, entities=entities)
    return Update(update_id=update_id, message=msg)


def callback_update(data, update_id=1):
    msg = Message(message_id=update_id, date=datetime.now(timezone.utc), chat=CHAT, from_user=TG_USER, text="x")
    query = CallbackQuery(id=str(update_id), from_user=TG_USER, chat_instance="c", data=data, message=msg)
    return Update(update_id=update_id, callback_query=query)


def labels(markup):
    return [getattr(b, "text", b) for row in markup.keyboard for b in row]


class MenuTests(unittest.TestCase):
    def test_each_role_gets_its_own_buttons(self):
        user = lambda role, active=True: NS(role=role, is_active=active)  # noqa: E731
        self.assertEqual(labels(bot.menu_for(None)), [bot.BTN_START, bot.BTN_LINK, bot.BTN_HELP])
        sme = bot.menu_for(user(UserRole.SME))
        self.assertIsInstance(sme, ReplyKeyboardMarkup)
        self.assertTrue(sme.is_persistent and sme.resize_keyboard)
        self.assertEqual(labels(sme), [bot.BTN_CREATE, bot.BTN_MY, bot.BTN_ESG, bot.BTN_HELP])
        self.assertEqual(labels(bot.menu_for(user(UserRole.ADMIN))),
                         [bot.BTN_PENDING, bot.BTN_STATS, bot.BTN_PILOTS, bot.BTN_HELP])
        self.assertEqual(labels(bot.menu_for(user(UserRole.RECYCLER))), [bot.BTN_HELP])
        self.assertIsInstance(bot.menu_for(user(UserRole.SME, active=False)), ReplyKeyboardRemove)
        self.assertIn(bot.BTN_CANCEL, labels(bot.weight_keyboard()))
        self.assertIn("10", labels(bot.weight_keyboard()))

    def test_menu_buttons_and_commands_are_not_free_text(self):
        self.assertTrue(bot.FREE_TEXT.check_update(message_update("15")))
        self.assertTrue(bot.FREE_TEXT.check_update(message_update("Кафе Ромашка")))
        for text in (*bot.MENU_LABELS, "/cancel"):
            self.assertFalse(bot.FREE_TEXT.check_update(message_update(text)), text)
        self.assertFalse(bot.button(bot.BTN_MY).check_update(message_update(f"{bot.BTN_MY} 2")))


class RoutingTests(unittest.IsolatedAsyncioTestCase):
    """The real handler wiring, with every callback replaced by a mock."""

    async def asyncSetUp(self):
        names = ("start", "create_request_start", "select_waste_type", "enter_weight", "enter_location",
                 "my_requests", "esg_report", "help_command", "cancel", "admin_menu_button",
                 "link_account", "link_code_entered", "unknown_text", "admin_callback", "register_company")
        self.mocks = {name: AsyncMock(name=name, return_value=ConversationHandler.END) for name in names}
        self.mocks["create_request_start"].return_value = bot.REQ_TYPE
        self.mocks["select_waste_type"].return_value = bot.REQ_WEIGHT
        self.mocks["enter_weight"].return_value = bot.REQ_LOCATION
        self.mocks["link_account"].return_value = bot.LINK_CODE
        with patch.multiple(bot, **self.mocks), patch.object(settings, "TELEGRAM_BOT_TOKEN", "123:TEST"):
            self.app = bot.setup_bot()
        # initialize() would call getMe over the network.
        for name in ("initialize", "shutdown"):
            patcher = patch.object(ExtBot, name, AsyncMock())
            patcher.start()
            self.addCleanup(patcher.stop)
        await self.app.initialize()
        self.addAsyncCleanup(self.app.shutdown)
        self.update_id = 0

    async def send(self, update):
        await self.app.process_update(update)

    def text(self, value):
        self.update_id += 1
        return message_update(value, self.update_id)

    def called(self):
        hit = [name for name, mock in self.mocks.items() if mock.await_count]
        for mock in self.mocks.values():
            mock.reset_mock()
        return hit

    async def test_buttons_drive_the_request_dialog_and_interrupt_it(self):
        await self.send(self.text(bot.BTN_CREATE))
        self.assertEqual(self.called(), ["create_request_start"])
        await self.send(callback_update("cardboard", 99))
        self.assertEqual(self.called(), ["select_waste_type"])
        await self.send(self.text("10"))
        self.assertEqual(self.called(), ["enter_weight"])
        await self.send(self.text("47.1 51.9"))
        self.assertEqual(self.called(), ["enter_location"])

        # A menu button in the middle of a dialog runs that action and ends the dialog.
        await self.send(self.text(bot.BTN_CREATE))
        await self.send(callback_update("glass", 100))
        self.called()
        await self.send(self.text(bot.BTN_MY))
        self.assertEqual(self.called(), ["my_requests"])
        await self.send(self.text("10"))
        self.assertEqual(self.called(), ["unknown_text"])

    async def test_link_button_waits_for_the_code_and_cancel_leaves(self):
        await self.send(self.text(bot.BTN_LINK))
        self.assertEqual(self.called(), ["link_account"])
        await self.send(self.text("ABCDEFGH23"))
        self.assertEqual(self.called(), ["link_code_entered"])
        await self.send(self.text(bot.BTN_LINK))
        await self.send(self.text(bot.BTN_CANCEL))
        self.assertEqual(sorted(self.called()), ["cancel", "link_account"])
        await self.send(self.text("ABCDEFGH23"))
        self.assertEqual(self.called(), ["unknown_text"])

    async def test_admin_buttons_and_old_inline_buttons_reach_their_handlers(self):
        for label in (bot.BTN_PENDING, bot.BTN_STATS, bot.BTN_PILOTS):
            await self.send(self.text(label))
            self.assertEqual(self.called(), ["admin_menu_button"])
        await self.send(callback_update("adm:ok:5", 101))
        self.assertEqual(self.called(), ["admin_callback"])
        await self.send(callback_update("my", 102))
        self.assertEqual(self.called(), ["my_requests"])
        await self.send(self.text(bot.BTN_START))
        self.assertEqual(self.called(), ["start"])


class AdminButtonTests(unittest.IsolatedAsyncioTestCase):
    async def test_non_admin_is_refused_and_gets_own_menu(self):
        sme = NS(role=UserRole.SME, is_active=True)
        reply = AsyncMock()
        update = NS(effective_chat=NS(id=1), message=NS(text=bot.BTN_STATS, reply_text=reply))
        with patch.object(bot, "get_bot_admin", AsyncMock(return_value=None)), \
                patch.object(bot, "find_chat_user", AsyncMock(return_value=sme)), \
                patch.object(bot, "pilot_stats_text", AsyncMock()) as stats:
            await bot.admin_menu_button(update, None)
        stats.assert_not_awaited()
        self.assertEqual(reply.await_args.args[0], "Доступно администратору.")
        self.assertEqual(labels(reply.await_args.kwargs["reply_markup"])[0], bot.BTN_CREATE)

    async def test_admin_gets_pending_list_with_inline_buttons(self):
        admin = NS(role=UserRole.ADMIN, is_active=True)
        reply = AsyncMock()
        update = NS(effective_chat=NS(id=1), message=NS(text=bot.BTN_PENDING, reply_text=reply))
        with patch.object(bot, "get_bot_admin", AsyncMock(return_value=admin)), \
                patch.object(bot, "pending_recyclers_view", AsyncMock(return_value=("list", "kb"))):
            await bot.admin_menu_button(update, None)
        reply.assert_awaited_once_with("list", reply_markup="kb", disable_web_page_preview=True)

    async def test_start_with_a_site_code_links_at_once(self):
        update = NS(effective_chat=NS(id=1), message=NS(reply_text=AsyncMock()))
        context = NS(args=["ABCDEFGH23"], user_data={})
        with patch.object(bot, "redeem_link_code", AsyncMock(return_value=True)) as redeem, \
                patch.object(bot, "find_chat_user", AsyncMock()) as lookup:
            self.assertEqual(await bot.start(update, context), ConversationHandler.END)
        redeem.assert_awaited_once_with(update, "ABCDEFGH23")
        lookup.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
