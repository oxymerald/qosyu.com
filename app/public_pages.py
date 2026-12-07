"""Server-rendered, crawlable metadata and legal pages for the three locales."""
import html
import re
from pathlib import Path

from config import settings

ROOT = Path(__file__).resolve().parent / "static"
ORIGIN = "https://qosyu.com"
COPY = {
    "ru": {
        "title": "Qosyu — Умный сбор вторсырья в Атырау",
        "description": "Заявки на вывоз вторсырья на карте, маршруты для переработчиков и чат для договорённостей в Атырау. Присоединяйся к локальному проекту.",
        "privacy": "Политика конфиденциальности", "terms": "Условия использования", "home": "На главную",
        "privacy_text": [
            "QOSYU обрабатывает email, название организации и данные учётной записи, а также адреса, координаты, массу, вид сырья и статусы заявок. Пароли хранятся как хэши bcrypt.",
            "Форма пилота доступна без регистрации. Название заведения, контакт и комментарий сохраняются в базе для рассмотрения заявки и обратной связи. Не отправляйте лишние персональные или конфиденциальные сведения.",
            "Платформа взаимодействует со следующими сторонними сервисами и передаёт каждому только данные, нужные для его функции:",
            [
                "2ГИС — поиск адресов и расчёт дорожных маршрутов: передаются адресные запросы и координаты точек сбора и депо.",
                "OpenStreetMap — отображение базовой карты: браузер загружает фрагменты карты с серверов OpenStreetMap, которые видят IP-адрес и просматриваемую область карты.",
                "Google Gemini — ИИ-помощник по доступным заявкам: передаются текст запроса, история диалога и нужные для ответа данные заявок, доступных пользователю, через Gemini API. Пароли и ключи API в диалог не включаются. Не вводите конфиденциальные сведения в чат с ИИ.",
                "Telegram — уведомления оператору о новых заявках на пилот и бизнес-заявках на вывоз: передаются идентификатор заявки, название заведения или компании, язык, тип сырья и масса. Контакты и комментарии не передаются — оператор смотрит их в админ-панели. Если пользователь сам привязал аккаунт к Telegram-боту QOSYU, через Telegram также проходят его сообщения боту и уведомления о его заявках.",
                "OSRM — резервный расчёт маршрута, если 2ГИС недоступен: передаются координаты точек маршрута. Библиотека карт Leaflet загружается в браузер с CDN unpkg.com.",
            ],
            "В браузере сохраняются выбранный язык и токен входа. Отдельный демо-режим использует вымышленные данные в памяти вкладки и не создаёт реальных заявок на вывоз.",
            "При регистрации на сайте или в Telegram-боте и при отправке формы пилота сохраняется дата согласия на обработку персональных данных.",
            "Для запроса об исправлении или удалении данных используйте опубликованный контакт оператора.",
        ],
        "terms_text": [
            "QOSYU предоставляется как исследовательский прототип для проверки организации сбора вторичного сырья. Демонстрационные данные не подтверждают фактический вывоз или измеренное сокращение выбросов.",
            "Бизнес подаёт заявки, переработчик принимает их и отмечает выполнение. Платформа координирует взаимодействие и сама не осуществляет перевозку. Стоимость, время и условия согласуются сторонами отдельно; гарантированные сроки и платные тарифы пока не предлагаются.",
            "Аккаунты переработчиков получают доступ к заявкам после проверки администратором. Бизнес может отменить заявку, пока её не взял переработчик, и подтверждает вывоз после сбора.",
            "Дорожные маршруты строятся через API 2ГИС (до 8 остановок), а при его недоступности — через OSRM или как схема прямых отрезков. Зоны сбора объединяют близкие заявки; модель с учётом массы, грузоподъёмности и окон приёма подключается отдельно и при сбое заменяется группировкой по близости. Расчёт времени является оценкой.",
            "Пользователь отвечает за достоверность отправленных данных и наличие права их передавать. Нельзя использовать платформу для спама, незаконных действий или доступа к чужим данным. Ответы ИИ необходимо проверять перед практическим применением.",
            "Заявка на пилот выражает интерес к участию и не является заказом перевозки или гарантией включения в пилот. В демо-режиме действия изменяют только тестовые данные текущей вкладки.",
        ],
    },
    "en": {
        "title": "Qosyu — Smart recyclables collection in Atyrau",
        "description": "Recyclable pickup requests on a map, routes for recyclers and a chat to agree collections in Atyrau. Join the local project.",
        "privacy": "Privacy policy", "terms": "Terms of use", "home": "Back to home",
        "privacy_text": [
            "QOSYU processes email, organisation and account details, plus collection addresses, coordinates, material type, weight and request statuses. Passwords are stored as bcrypt hashes.",
            "The pilot form requires no account. Establishment name, contact and comment are stored in the database to review your enquiry and respond. Do not submit unnecessary personal or confidential information.",
            "The platform works with the following third-party services and sends each one only the data its function needs:",
            [
                "2GIS — address search and road route calculation: address queries and the coordinates of pickup points and the depot are sent.",
                "OpenStreetMap — base map display: your browser loads map tiles from OpenStreetMap servers, which see your IP address and the map area being viewed.",
                "Google Gemini — the AI assistant for requests you can access: your request text, conversation history and the data from those requests needed for an answer are sent through the Gemini API. Passwords and API keys are excluded from the conversation. Do not enter confidential information in AI chat.",
                "Telegram — operator alerts about new pilot enquiries and business collection requests: the request ID, establishment or company name, language, material type and weight are sent. Contact details and comments are not sent; the operator reads them in the admin panel. If you link your account to the QOSYU Telegram bot yourself, your messages to the bot and notifications about your requests also pass through Telegram.",
                "OSRM — fallback route calculation when 2GIS is unavailable: route point coordinates are sent. The Leaflet map library is loaded into your browser from the unpkg.com CDN.",
            ],
            "Your browser stores your language preference and sign-in token. The separate demo uses fictional data in tab memory and does not create real collection requests.",
            "When you register on the site or in the Telegram bot, or send the pilot form, the date of your consent to personal data processing is stored.",
            "For data correction or deletion, use the published operator contact.",
        ],
        "terms_text": [
            "QOSYU is a research prototype for evaluating secondary-material collection coordination. Demo data do not establish physical collection or measured emissions reductions.",
            "Businesses submit requests; recyclers accept and mark them complete. The platform coordinates the parties and does not transport material itself. Price, time and conditions are agreed separately. Paid plans and guaranteed deadlines are not currently offered.",
            "Recycler accounts get access to requests after an administrator reviews them. A business can cancel a request until a recycler takes it, and confirms the pickup once it is collected.",
            "Road routes are built with the 2GIS API (up to 8 stops) and, if it is unavailable, with OSRM or as a straight-line sketch. Collection zones group nearby requests; a model that accounts for weight, vehicle capacity and pickup windows can be enabled separately and falls back to proximity grouping on failure. Travel times are estimates.",
            "Users are responsible for accurate submissions and the right to share their data. Spam, unlawful use and access to other users' private data are prohibited. Check AI responses before acting on them.",
            "A pilot enquiry expresses interest and is neither a collection order nor a guarantee of participation. Demo actions change only the test data in the current tab.",
        ],
    },
    "kk": {
        "title": "Qosyu — Атыраудағы қайталама шикізатты ақылды жинау",
        "description": "Атыраудағы қайталама шикізатты алып кету өтінімдері картада, өңдеушілерге арналған бағыттар және келісуге арналған чат. Жергілікті жобаға қосыл.",
        "privacy": "Құпиялылық саясаты", "terms": "Пайдалану шарттары", "home": "Басты бетке",
        "privacy_text": [
            "QOSYU email, ұйым атауы мен тіркелгі деректерін, сондай-ақ жинау мекенжайларын, координаттарды, шикізат түрін, салмағын және өтінім мәртебесін өңдейді. Құпиясөздер bcrypt хэші түрінде сақталады.",
            "Пилотқа өтінім беру үшін тіркелу қажет емес. Мекеме атауы, байланыс дерегі және түсініктеме өтінімді қарау және кері байланыс үшін дерекқорда сақталады. Артық жеке немесе құпия мәліметтерді жібермеңіз.",
            "Платформа келесі үшінші тарап сервистерімен жұмыс істейді және әрқайсысына тек оның қызметіне қажетті деректерді береді:",
            [
                "2ГИС — мекенжай іздеу және жол бағыттарын есептеу: мекенжай сұраулары мен жинау нүктелері және депо координаттары беріледі.",
                "OpenStreetMap — негізгі картаны көрсету: браузер карта фрагменттерін OpenStreetMap серверлерінен жүктейді, олар IP-мекенжайды және қаралып жатқан карта аймағын көреді.",
                "Google Gemini — қолжетімді өтінімдер бойынша ЖИ көмекшісі: сұрау мәтіні, диалог тарихы және пайдаланушыға қолжетімді өтінімдердің жауапқа қажетті деректері Gemini API арқылы беріледі. Құпиясөздер мен API кілттері диалогқа қосылмайды. ЖИ чатына құпия мәлімет енгізбеңіз.",
                "Telegram — операторға пилотқа жаңа өтінімдер мен бизнестің алып кету өтінімдері туралы хабарламалар: өтінім идентификаторы, мекеме немесе компания атауы, тіл, шикізат түрі және салмағы беріледі. Байланыс деректері мен түсініктемелер берілмейді — оператор оларды әкімші панелінен көреді. Егер пайдаланушы аккаунтын QOSYU Telegram-ботына өзі байланыстырса, оның ботқа жіберген хабарламалары мен өтінімдері туралы хабарламалар да Telegram арқылы өтеді.",
                "OSRM — 2ГИС қолжетімсіз болғанда бағытты резервтік есептеу: бағыт нүктелерінің координаттары беріледі. Leaflet карта кітапханасы браузерге unpkg.com CDN-інен жүктеледі.",
            ],
            "Браузер таңдалған тілді және кіру токенін сақтайды. Бөлек демо-режим қойынды жадындағы ойдан шығарылған деректерді пайдаланады және нақты тасымалдау өтінімдерін жасамайды.",
            "Сайтта немесе Telegram-ботта тіркелгенде және пилот формасын жібергенде дербес деректерді өңдеуге келісім берілген күн сақталады.",
            "Деректерді түзету немесе жою үшін оператордың жарияланған байланысын пайдаланыңыз.",
        ],
        "terms_text": [
            "QOSYU қайталама шикізат жинауды үйлестіруді тексеруге арналған зерттеу прототипі ретінде ұсынылады. Демо деректер нақты тасымалдауды немесе шығарындылардың өлшенген азаюын растамайды.",
            "Бизнес өтінім береді, өңдеуші оны қабылдап, орындалуын белгілейді. Платформа тараптардың өзара әрекетін үйлестіреді және өзі тасымалдамайды. Баға, уақыт пен шарттар бөлек келісіледі. Ақылы тарифтер мен кепілді мерзімдер әзірге ұсынылмайды.",
            "Өңдеуші аккаунттары өтінімдерге әкімші тексергеннен кейін қол жеткізеді. Бизнес өтінімді өңдеуші алғанға дейін болдырмай алады және жинаудан кейін алып кетуді растайды.",
            "Жол бағыттары 2ГИС API арқылы құрылады (8 аялдамаға дейін), ол қолжетімсіз болса — OSRM арқылы немесе түзу сызықтар сызбасы ретінде. Жинау аймақтары жақын өтінімдерді біріктіреді; салмақты, көліктің жүк көтергіштігін және қабылдау терезелерін ескеретін модель бөлек қосылады және ақау болса жақындық бойынша топтастыруға ауысады. Жол уақыты шамамен есептеледі.",
            "Пайдаланушы деректердің дұрыстығына және оларды беруге құқығы бар екеніне жауапты. Спамға, заңсыз әрекеттерге және бөтен деректерге рұқсатсыз қол жеткізуге тыйым салынады. ЖИ жауаптарын қолданар алдында тексеру қажет.",
            "Пилотқа өтінім қатысуға қызығушылықты білдіреді, тасымалдауға тапсырыс немесе қатысу кепілдігі болып саналмайды. Демо әрекеттер тек ағымдағы қойындының сынақ деректерін өзгертеді.",
        ],
    },
}


def locale(lang: str) -> str:
    return lang if lang in COPY else "ru"


def metadata(lang: str, path: str = "/", title: str | None = None) -> str:
    lang = locale(lang)
    title = title or COPY[lang]["title"]
    desc = html.escape(COPY[lang]["description"], quote=True)
    url = ORIGIN + path + (f"?lang={lang}" if lang != "ru" else "")
    alternates = "".join(f'<link rel="alternate" hreflang="{code}" href="{ORIGIN}{path}?lang={code}" />' for code in COPY)
    return f'''<title>{html.escape(title)}</title>
  <meta name="description" content="{desc}" />
  <meta property="og:title" content="{html.escape(title, quote=True)}" />
  <meta property="og:description" content="{desc}" />
  <meta property="og:type" content="website" />
  <meta property="og:site_name" content="QOSYU" />
  <meta property="og:image" content="https://qosyu.com/static/brand/qosyu-wordmark.png" />
  <meta property="og:image:width" content="2172" />
  <meta property="og:image:height" content="724" />
  <meta property="og:image:alt" content="QOSYU" />
  <meta name="twitter:card" content="summary_large_image" />
  <meta property="og:url" content="{html.escape(url, quote=True)}" />
  <meta property="og:locale" content="{dict(ru='ru_RU', en='en_US', kk='kk_KZ')[lang]}" />
  <link rel="canonical" href="{html.escape(url, quote=True)}" />{alternates}'''


def contact_links(lang: str) -> str:
    links = []
    locations = {
        "ru": settings.CONTACT_LOCATION.strip(),
        "en": settings.CONTACT_LOCATION_EN.strip(),
        "kk": settings.CONTACT_LOCATION_KK.strip(),
    }
    fallback = next((value for value in locations.values() if value), "")
    if fallback:
        locations = {code: value or fallback for code, value in locations.items()}
        variants = " ".join(
            f'data-contact-location-{code}="{html.escape(value, quote=True)}"'
            for code, value in locations.items()
        )
        links.append(f'<span {variants}>{html.escape(locations[lang])}</span>')

    def add_link(label: str, url: str, external: bool = False) -> None:
        attrs = ' target="_blank" rel="noopener noreferrer"' if external else ""
        links.append(f'<a href="{html.escape(url, quote=True)}"{attrs}>{html.escape(label)}</a>')

    if settings.CONTACT_PHONE:
        number = re.sub(r"[^+0-9]", "", settings.CONTACT_PHONE)
        add_link(settings.CONTACT_PHONE, f"tel:{number}")
    if settings.CONTACT_EMAIL:
        add_link(settings.CONTACT_EMAIL, f"mailto:{settings.CONTACT_EMAIL}")
    for setting, service, base in (
        (settings.CONTACT_INSTAGRAM, "Instagram", "https://www.instagram.com/{}/"),
        (settings.CONTACT_TIKTOK, "TikTok", "https://www.tiktok.com/@{}"),
        (settings.CONTACT_TELEGRAM, "Telegram", "https://t.me/{}"),
    ):
        if setting:
            handle = setting.lstrip("@")
            add_link(f"{service}: @{handle}", base.format(handle), external=True)
    if settings.CONTACT_WHATSAPP:
        add_link("WhatsApp", f"https://wa.me/{settings.CONTACT_WHATSAPP.lstrip('+')}", external=True)
    if not links:
        return ""
    title = {"ru": "Контакты", "en": "Contacts", "kk": "Байланыс"}[lang]
    return (f'<div class="public-contacts"><p><strong data-i18n="contacts.title">{title}</strong></p>'
            f'<div class="footer-contacts">{"".join(links)}</div></div>')


def frontend(lang: str) -> str:
    lang = locale(lang)
    markup = (ROOT / "index.html").read_text(encoding="utf-8")
    markup = markup.replace('<html lang="ru">', f'<html lang="{lang}">')
    markup = re.sub(r'<meta name="description"[^>]+>\s*<title>.*?</title>', metadata(lang), markup, count=1, flags=re.S)
    return markup.replace("<!-- PUBLIC_CONTACTS -->", contact_links(lang))


def legal(kind: str, lang: str) -> str:
    lang = locale(lang)
    content = COPY[lang]
    title = content[kind]
    paragraphs = "".join(
        "<ul>" + "".join(f"<li>{html.escape(item)}</li>" for item in p) + "</ul>"
        if isinstance(p, list) else f"<p>{html.escape(p)}</p>"
        for p in content[f"{kind}_text"]
    )
    languages = " · ".join(f'<a href="/{kind}?lang={code}" lang="{code}">{code.upper()}</a>' for code in COPY)
    email = html.escape(str(settings.CONTACT_EMAIL), quote=True)
    contact = f'<p>Email: <a href="mailto:{email}">{email}</a></p>' if email else ""
    return f'''<!doctype html><html lang="{lang}"><head><meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
{metadata(lang, '/' + kind, title + ' — QOSYU')}
<link rel="icon" type="image/png" href="/static/brand/qosyu-symbol.png" />
<link rel="stylesheet" href="/static/css/app.css?v=20261209-botmenu" /></head><body class="legal-page">
<main class="section"><p><a href="/?lang={lang}">{content['home']}</a> · {languages}</p>
<article class="card policy-text"><h1>{title}</h1>{paragraphs}
{contact}</article>
<p><a href="/privacy?lang={lang}">{content['privacy']}</a> · <a href="/terms?lang={lang}">{content['terms']}</a></p>
</main></body></html>'''


def robots_txt() -> str:
    return (
        "User-agent: *\n"
        "Allow: /\n"
        "Disallow: /admin\n"
        "Disallow: /auth\n"
        "Disallow: /chat\n"
        f"Sitemap: {ORIGIN}/sitemap.xml\n"
    )


def sitemap_xml() -> str:
    urls = [
        f"{ORIGIN}/",
        f"{ORIGIN}/?lang=en",
        f"{ORIGIN}/?lang=kk",
        f"{ORIGIN}/privacy",
        f"{ORIGIN}/terms",
    ]
    entries = "".join(f"<url><loc>{u}</loc></url>" for u in urls)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        f"{entries}</urlset>"
    )


def not_found_page(lang: str = "ru") -> str:
    lang = locale(lang)
    titles = {"ru": "Страница не найдена — QOSYU", "en": "Page not found — QOSYU", "kk": "Бет табылмады — QOSYU"}
    headings = {"ru": "Страница не найдена", "en": "Page not found", "kk": "Бет табылмады"}
    bodies = {
        "ru": "Такого адреса на сайте QOSYU нет. Вернитесь на главную страницу.",
        "en": "This address does not exist on QOSYU. Return to the home page.",
        "kk": "QOSYU сайтында мұндай мекенжай жоқ. Басты бетке оралыңыз.",
    }
    content = COPY[lang]
    return f'''<!doctype html><html lang="{lang}"><head><meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>{html.escape(titles[lang])}</title>
<link rel="icon" type="image/png" href="/static/brand/qosyu-symbol.png" />
<link rel="stylesheet" href="/static/css/app.css?v=20261209-botmenu" /></head><body class="legal-page">
<main class="section"><article class="card policy-text">
<h1>404 · {html.escape(headings[lang])}</h1>
<p>{html.escape(bodies[lang])}</p>
<p><a class="btn btn-wine btn-sm" href="/?lang={lang}">{html.escape(content['home'])}</a></p>
</article></main></body></html>'''
