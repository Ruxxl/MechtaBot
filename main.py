import asyncio
import os
import types as std_types
import logging
from dotenv import load_dotenv
import aiohttp
from aiohttp import web

from aiogram import Bot, Dispatcher, F, types
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.enums import ParseMode
from aiogram.client.default import DefaultBotProperties


# Твои импорты
from data.hr_topics import HR_TOPICS
from handlers.photo_handler import handle_photo_message
from handlers.personal_photo_handler import handle_personal_photo, handle_personal_text
from handlers.text_handler import process_text_message, THREAD_PREFIXES
from services.calendar_service import check_calendar_events, ICS_URL
from handlers.daily_reminder import handle_jira_release_status, start_reminders
from monitors.release_notifier import jira_release_check
from handlers.jira_fsm import register_jira_handlers, create_jira_issue
from web.webhook_handler import WebhookHandler
from services.translator_service import register_translator_handlers
from monitors.release_notifier import jira_release_check, generate_release_summary, get_latest_released_version
from web.admin_handler import AdminHandler, monitor
from services.ai_service import ai_service
from monitors.code_review_handler import run_code_review_monitor
from monitors.autotest_bugs_monitor import check_autotest_bug_subtasks
from monitors.autotest_runs_monitor import check_autotest_runs
from services.autotest_service import AutotestRunsService
from handlers.vision_handler import handle_vision_message
from monitors.monthly_report import check_monthly_report, register_monthly_report_handlers
from handlers.stress_handler import register_stress_handlers, trigger_smoke_test
from handlers.faq_handler import register_faq_handlers
from handlers.team_tasks_handler import register_team_tasks_handlers
from handlers.help_handler import register_help_handlers, help_data, CATEGORIES
from handlers.bugreport_handler import register_bugreport_handlers
from handlers.market_tests_handler import register_market_tests_handlers
from services.market_tests_service import MarketTestsService
from services.db_service import init_db, close_db, get_latest_builds as get_stand_builds_from_db
from web.miniapp_api import setup_miniapp_routes
from web.aplaut_handler import AplautWebhookHandler, register_aplaut_handlers
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton, WebAppInfo




# =======================
# Настройка окружения
# =======================
load_dotenv()

BOT_TOKEN = os.getenv('BOT_TOKEN')
# Твои конкретные ID
TARGET_GROUP_ID = -1002196628724
TARGET_THREAD_ID = 42896
APPLAUT_THREAD_ID = 50271
VISION_THREAD_ID = 1886
TESTERS_THREAD_ID = 1886  # Топик "Тестировщики" (тот же топик, что и VISION_THREAD_ID)
# Render автоматически прокидывает RENDER_EXTERNAL_URL для web-сервисов —
# используем его, чтобы Mini App раздавался тем же сервером, где крутится бот
# (index.html теперь лежит в корне репозитория). Если переменной нет
# (локальный запуск, другой хостинг) — падаем на GitHub Pages как раньше.
RENDER_EXTERNAL_URL = os.getenv("RENDER_EXTERNAL_URL", "").rstrip("/")
_DEFAULT_MINIAPP_URL = f"{RENDER_EXTERNAL_URL}/app" if RENDER_EXTERNAL_URL else "https://ruxxl.github.io/telegramminiapp/"
MINIAPP_FRONTEND_URL = os.getenv("MINIAPP_FRONTEND_URL", _DEFAULT_MINIAPP_URL)
INDEX_HTML_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "index.html")
TRANSLATION_THREAD_ID = 12741  # Укажи здесь ID темы для перевода
GEMINI_API_KEY = os.getenv('GEMINI_API_KEY')
PERSONAL_CALENDAR_URL = "https://calendar.yandex.kz/export/ics.xml?private_token=11da362d0fa9b6f7260c4d97a3113fbba258a129&tz_id=Asia/Tashkent"
PERSONAL_CHAT_ID = 998292747

# Jira Config
JIRA_CONFIG = {
    'email': os.getenv('JIRA_EMAIL'),
    'token': os.getenv('JIRA_API_TOKEN'),
    'project': os.getenv('JIRA_PROJECT_KEY', 'ITDEV'),
    'parent': os.getenv('JIRA_PARENT_KEY', 'ITDEV-1157'),
    'url': os.getenv('JIRA_URL', 'https://mechtamarket.atlassian.net').rstrip('/')
}

# Родительская задача, чьи подзадачи (баги, заведенные автотестами)
# мониторятся на предмет новых — см. monitors/autotest_bugs_monitor.py
AUTOTEST_BUGS_PARENT_KEY = os.getenv('AUTOTEST_BUGS_PARENT_KEY', 'ITDEV-1155')

# Репозиторий и воркфлоу с автотестами (Cypress), результаты которых
# показываются в Mini App — см. services/autotest_service.py
AUTOTEST_REPO = os.getenv('AUTOTEST_REPO', 'Ruxxl/MechtaATest')
AUTOTEST_WORKFLOW = os.getenv('AUTOTEST_WORKFLOW', 'Cypress Tests')

# E2E-тесты market_site (Playwright), запускаемые командой /autotest через
# workflow_dispatch — см. services/market_tests_service.py
MARKET_TESTS_REPO = os.getenv('MARKET_TESTS_REPO', 'mechta-market/microservices-tests-automation')
MARKET_TESTS_WORKFLOW = os.getenv('MARKET_TESTS_WORKFLOW', 'market_site_tests.yml')
MARKET_TESTS_REF = os.getenv('MARKET_TESTS_REF', 'market_site')
MARKET_TESTS_BASE_URL = os.getenv('MARKET_TESTS_BASE_URL', 'https://pp.yc.mechta.kz')

# Aplaut (отзывы): исходящий вебхук Aplaut шлет события на POST /webhook/aplaut,
# бот публикует новые отзывы в чат — см. web/aplaut_handler.py
APLAUT_WEBHOOK_SECRET = os.getenv('APLAUT_WEBHOOK_SECRET')
# Токен Platform API — только чтобы при самом первом запуске отправить последний отзыв
APLAUT_API_TOKEN = os.getenv('APLAUT_API_TOKEN')
APLAUT_SECRET_HEADER = os.getenv('APLAUT_SECRET_HEADER', 'X-Api-Key')
APLAUT_THREAD_ID = int(os.getenv('APLAUT_THREAD_ID', APPLAUT_THREAD_ID))
APLAUT_EVENTS = {
    e.strip()
    for e in os.getenv('APLAUT_EVENTS', 'create_review').split(',')
    if e.strip()
}

JIRA_URL = JIRA_CONFIG['url'] # Для совместимости с text_handler

# Confluence Config — по умолчанию используем тот же email/token, что и в Jira
# (на Atlassian Cloud это обычно один и тот же аккаунт), но их можно переопределить
# отдельными переменными окружения.
CONFLUENCE_CONFIG = {
    'url': os.getenv('CONFLUENCE_URL') or (JIRA_CONFIG['url'] + '/wiki'),
    'email': os.getenv('CONFLUENCE_EMAIL') or JIRA_CONFIG['email'],
    'token': os.getenv('CONFLUENCE_API_TOKEN') or JIRA_CONFIG['token'],
    'space': os.getenv('CONFLUENCE_SPACE_KEY') or None,
    # Опционально: ограничить поиск конкретной страницей (используется только
    # если parent_page_id ниже не задан).
    'page_id': os.getenv('CONFLUENCE_PAGE_ID') or None,
    # Родительская страница "Чек листы" — /ask будет искать по ВСЕМ её
    # дочерним страницам (включая новые, которые добавят позже), а не по
    # одной закрепленной странице. Имеет приоритет над page_id.
    'parent_page_id': os.getenv('CONFLUENCE_PARENT_PAGE_ID', '806060055'),
}

TRIGGER_TAGS = ['#bug', '#jira']
CHECK_TAG = '#check'

# Список воркфлоу (имена как в GitHub Actions .yml, регистр не важен), после
# успешного деплоя которых автоматически запускается smoke-тест на стенд.
# По умолчанию — только preprod, чтобы не грузить прод/остальные стенды без ведома.
SMOKE_TEST_WORKFLOWS = {
    w.strip().lower()
    for w in os.getenv("SMOKE_TEST_WORKFLOWS", "deploy preprod").split(",")
    if w.strip()
}

# =======================
# Логирование
# =======================
class ConflictFilter(logging.Filter):
    """Фильтр для исключения ошибок конфликта сессий из логов."""
    def filter(self, record):
        return "Conflict: terminated by other getUpdates request" not in record.getMessage()

def setup_logger():
    fmt = "%(asctime)s [%(levelname)s] %(name)s: %(message)s"
    logger = logging.getLogger("bot")
    logger.setLevel(logging.INFO)
    
    # Добавляем фильтр на корневой логгер, чтобы он применялся ко всем обработчикам
    logging.getLogger().addFilter(ConflictFilter())
    
    logging.basicConfig(level=logging.INFO, format=fmt, handlers=[logging.StreamHandler(), monitor])
    return logger

logger = setup_logger()

# =======================
# Инициализация бота
# =======================
bot = Bot(token=BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))

# Initialize aiohttp application globally
app = web.Application()
dp = Dispatcher()

# Коллбэк для WebhookHandler: запускает smoke-тест после успешного деплоя
# нужного стенда (см. SMOKE_TEST_WORKFLOWS выше и handlers/stress_handler.py)
async def _smoke_test_callback(host: str, env_label: str):
    # ВРЕМЕННО ОТКЛЮЧЕНО: нагрузочное тестирование
    # await trigger_smoke_test(bot, TARGET_GROUP_ID, TARGET_THREAD_ID, host, env_label)
    logger.info(f"⏸ Smoke-тест для '{env_label}' пропущен — функция временно отключена.")
    

# Инициализируем обработчик вебхуков (теперь он доступен глобально для команд)
webhook_handler = WebhookHandler(
    bot=bot, 
    target_group_id=TARGET_GROUP_ID, 
    target_thread_id=TARGET_THREAD_ID,
    github_token=os.getenv('GITHUB_TOKEN'),
    repo_full_name=os.getenv('GITHUB_REPO'), # например "mechta-kz/my-repo"
    smoke_test_callback=_smoke_test_callback,
    smoke_test_workflows=SMOKE_TEST_WORKFLOWS,
)

aplaut_handler = AplautWebhookHandler(
    bot=bot,
    target_group_id=TARGET_GROUP_ID,
    target_thread_id=APLAUT_THREAD_ID,
    secret=APLAUT_WEBHOOK_SECRET,
    secret_header=APLAUT_SECRET_HEADER,
    events=APLAUT_EVENTS,
    api_token=APLAUT_API_TOKEN,
)
register_aplaut_handlers(dp=dp, aplaut_handler=aplaut_handler)

# =======================
# Mini App Services
# =======================
# Создаем "клиенты"-заглушки, которые пробрасывают вызовы к существующим
# функциям и переменным в твоем коде. Это позволяет miniapp_api.py
# работать с ними в едином стиле (services['jira'].create_issue(...)).

class JiraClientMock:
    def __init__(self, config):
        self.config = config
    async def create_issue(self, title, description, priority, component):
        # Используем существующую функцию из FSM-хендлера
        return await create_jira_issue(bot, self.config, title, description, "Mini App", priority=priority, component=component)

    async def get_month_report(self):
        from monitors.monthly_report import build_on_demand_report
        report_data = await build_on_demand_report(
            self.config['email'],
            self.config['token'],
            self.config['project'],
            self.config['url'],
        )
        if report_data is None:
            # Fallback to empty data if API call fails
            return {
                "tasks": 0, "bugs": 0, "releases": 0,
                "days": [], "byDay": [], "task_list": []
            }

        current = report_data["current"]
        now = report_data["now"]

        # Для графика "по дням" (days, byDay) требуется более детальная логика
        # получения данных из Jira (например, ежедневное количество задач/багов).
        # В текущей реализации _fetch_period_report возвращает только общие
        # счетчики за период. Поэтому пока возвращаем заглушки для графика.
        days = [str(d) for d in range(1, now.day + 1)]
        by_day = [0] * len(days) # Заглушка, т.к. нет ежедневной разбивки

        return {
            "tasks": current["tasks"],
            "bugs": current["bugs"],
            "releases": current["releases"],
            "days": days,
            "byDay": by_day,
            "task_list": report_data["task_list"],
        }

    async def get_next_release_status(self):
        from handlers.daily_reminder import get_release_status_data
        data = await get_release_status_data(
            self.config['email'], self.config['token'], self.config['project'], self.config['url']
        )
        if data is None:
            raise RuntimeError("Не удалось получить статус будущего релиза из Jira")
        return {
            "version": data["version"] or "N/A",
            "total": data["total"],
            "done": data["done"],
            "in_progress": data["in_progress"],
            "pending": data["pending"],
            "tasks": data.get("tasks", []),
            "description": data.get("description", ""),
        }

    async def get_recently_completed(self, days: int = 7) -> dict:
        from monitors.monthly_report import fetch_recently_completed_count
        count = await fetch_recently_completed_count(
            self.config['email'], self.config['token'], self.config['project'], self.config['url'], days=days
        )
        return {"count": count, "days": days}

    async def get_recently_created(self, days: int = 7) -> dict:
        from monitors.monthly_report import fetch_recently_created_count
        count = await fetch_recently_created_count(
            self.config['email'], self.config['token'], self.config['project'], self.config['url'], days=days
        )
        return {"count": count, "days": days}

    async def get_due_soon(self, days: int = 7) -> dict:
        from monitors.monthly_report import fetch_due_soon_count
        count = await fetch_due_soon_count(
            self.config['email'], self.config['token'], self.config['project'], self.config['url'], days=days
        )
        return {"count": count, "days": days}

    async def get_active_sprint(self) -> dict | None:
        from monitors.monthly_report import fetch_active_sprint
        return await fetch_active_sprint(
            self.config['email'], self.config['token'], self.config['project'], self.config['url']
        )

class TeamClientMock:
    """Отдает те же данные, что и команда /team (handlers/team_tasks_handler.py),
    но в JSON-формате для Mini App вместо сообщений в Telegram."""
    def __init__(self, config):
        self.config = config

    async def list_users(self):
        from handlers.team_tasks_handler import fetch_assignable_users
        return await fetch_assignable_users(self.config)

    async def get_user_tasks(self, account_id: str) -> dict:
        from handlers.team_tasks_handler import (
            fetch_user_sprint_tasks,
            fetch_subtasks_by_parents,
            _is_excluded,
        )
        issues = await fetch_user_sprint_tasks(self.config, account_id)
        parent_keys = [i["key"] for i in issues if i.get("key")]
        subtasks_by_parent = await fetch_subtasks_by_parents(self.config, parent_keys)

        base_url = self.config["url"].rstrip("/")
        tasks = []
        for issue in issues:
            key = issue.get("key")
            fields = issue.get("fields", {})
            visible_subtasks = [
                sub for sub in subtasks_by_parent.get(key, [])
                if not _is_excluded(sub.get("fields", {}).get("status", {}).get("name", ""))
            ]
            tasks.append({
                "key": key,
                "summary": fields.get("summary", ""),
                "status": fields.get("status", {}).get("name", "?"),
                "url": f"{base_url}/browse/{key}",
                "subtasks": [
                    {
                        "key": sub.get("key"),
                        "summary": sub.get("fields", {}).get("summary", ""),
                        "status": sub.get("fields", {}).get("status", {}).get("name", "?"),
                        "url": f"{base_url}/browse/{sub.get('key')}",
                    }
                    for sub in visible_subtasks
                ],
            })
        return {"tasks": tasks}

class StandsConfigMock:
    async def get_recent_builds(self, key, limit=10):
        # Используем существующую функцию из db_service
        return await get_stand_builds_from_db(key, limit)
    
    async def list_with_status(self):
        # Берём URL'ы из webhook_handler и добавляем статус "ok"
        return [
            {"key": key, "label": key.replace("deploy ", "").upper(), "url": url, "status": "ok"}
            for key, url in webhook_handler.stand_urls.items()
        ]

class GithubStoreMock:
    def __init__(self, handler):
        self.handler = handler

    async def get_last_event(self):
        """Возвращает самое свежее событие среди ВСЕХ стендов (по фактической
        дате сборки), а не первый ключ словаря — раньше после рестарта бота
        всегда отдавался первый по порядку вставки стенд, даже если он
        не деплоился неделями.

        Сначала смотрит in-memory кэш вебхуков (быстро, но пустеет при каждом
        рестарте процесса бота на Render). Если он пуст — идёт в Google Таблицу (MechtaBot DB)
        (services/db_service.py), куда save_build() дублирует каждую успешную
        заливку и что переживает рестарт. Без этого фолбэка карточка в Mini
        App показывала "pending / Событий пока нет" сразу после любого
        редеплоя бота, пока не прилетал следующий вебхук."""
        from datetime import datetime
        best_stand = None
        best_build = None
        best_dt = None

        for stand, builds in self.handler.latest_builds.items():
            if not builds:
                continue
            build = builds[0]
            try:
                dt = datetime.strptime(build['date'], "%d.%m.%Y %H:%M")
            except (ValueError, KeyError):
                continue
            if best_dt is None or dt > best_dt:
                best_dt = dt
                best_stand = stand
                best_build = build

        if best_build is None:
            # In-memory кэш пуст — пробуем БД по каждому известному стенду
            # (ключи те же workflow-имена, что save_build() пишет как stand_key).
            for workflow_key, stand_url in self.handler.stand_urls.items():
                db_builds = await get_stand_builds_from_db(workflow_key, limit=1)
                if not db_builds:
                    continue
                build = db_builds[0]
                try:
                    dt = datetime.strptime(build['date'], "%d.%m.%Y %H:%M")
                except (ValueError, KeyError):
                    continue
                if best_dt is None or dt > best_dt:
                    best_dt = dt
                    best_stand = workflow_key.upper()
                    best_build = build

        if best_build is None:
            return None

        return {
            "actor": best_build['actor'],
            "branch": best_stand,  # реальное имя стенда вместо хардкода "predprod"
            "commit_message": best_build['commit'],
            "timestamp": best_dt,
            "conclusion": "success",
        }

class JiraReleasesClient:
    """Реальный источник данных о последнем релизе для Mini App
    (/api/release/latest, см. web/miniapp_api.py::get_latest_release).

    Заменяет прежний ReleasesMock, который отдавал захардкоженные
    заглушечные данные (версия/описание никогда не менялись и не
    соответствовали Jira)."""
    def __init__(self, config):
        self.config = config

    async def get_latest(self):
        result = await get_latest_released_version(
            self.config['email'], self.config['token'], self.config['project'], self.config['url']
        )
        if result is None:
            from datetime import datetime
            logger.warning("Не удалось получить последний релиз из Jira для Mini App — отдаю заглушку")
            return std_types.SimpleNamespace(
                version="—",
                date=datetime.now(),
                description="Не удалось получить данные о релизе из Jira.",
                url=None,
            )
        return std_types.SimpleNamespace(**result)

    async def search_by_date(self, date_str: str) -> dict | None:
        from monitors.release_notifier import search_releases_by_date
        return await search_releases_by_date(
            self.config['email'], self.config['token'], self.config['project'], self.config['url'], date_str
        )

jira_client = JiraClientMock(JIRA_CONFIG)
team_client = TeamClientMock(JIRA_CONFIG)
stands_config = StandsConfigMock()
github_store = GithubStoreMock(webhook_handler)
releases_service = JiraReleasesClient(JIRA_CONFIG)
autotest_runs_service = AutotestRunsService(
    repo_full_name=AUTOTEST_REPO,
    github_token=os.getenv('GITHUB_TOKEN'),
    workflow_name=AUTOTEST_WORKFLOW,
)

# ask_engine уже является объектом ai_service, который можно передать напрямую
# Добавим ему метод answer для совместимости с Mini App API
async def ai_answer_wrapper(question: str) -> dict:
    from services.confluence_service import search_confluence
    from handlers.faq_handler import _generate_answer as generate_faq_answer

    pages = await search_confluence(CONFLUENCE_CONFIG, question, limit=3)
    if not pages:
        return {
            "answer": "🤷 Не нашел релевантных страниц в документации по этому вопросу.",
            "sources": []
        }

    answer_text = await generate_faq_answer(question, pages)
    sources = [{"title": p['title'], "url": p['url']} for p in pages]
    
    return {
        "answer": answer_text,
        "sources": sources
    }

ai_service.answer = ai_answer_wrapper
ask_engine = ai_service


setup_miniapp_routes(app, services={ # 'app' is now defined
    "jira": jira_client,           # твой существующий Jira-клиент
    "team": team_client,           # список участников и их задачи в спринте (/team)
    "github_events": github_store, # хранилище последних webhook-событий
    "stands": stands_config,       # то, что уже отдаёт /stands
    "ask": ask_engine,             # confluence-поиск из /ask
    "help": help_data,             # категории help из help_handler
    "releases": releases_service,  # Данные о релизах
    "autotests": autotest_runs_service,  # прогоны Cypress-автотестов (MechtaATest)
})

# =======================
# Веб-сервер для Render
# =======================
async def handle_web_root(request):
    return web.Response(text="Bot is alive!")

async def start_web_server(app: web.Application, webhook_h: WebhookHandler, bot_info: types.User):

    admin_h = AdminHandler(bot_username=bot_info.username)

    async def handle_miniapp_page(request):
        if not os.path.exists(INDEX_HTML_PATH):
            return web.Response(text="index.html не найден на сервере", status=404)
        return web.FileResponse(INDEX_HTML_PATH)

    app.router.add_get('/', handle_web_root)
    app.router.add_get('/app', handle_miniapp_page)
    app.router.add_post('/webhook/notify', webhook_h.handle_notification)
    app.router.add_post('/webhook/aplaut', aplaut_handler.handle)
    app.router.add_get('/admin', admin_h.handle_dashboard)

    runner = web.AppRunner(app)
    await runner.setup()
    port = int(os.environ.get("PORT", 8080))
    site = web.TCPSite(runner, "0.0.0.0", port)
    logger.info(f"🌐 Веб-сервер запущен на порту {port}")
    await site.start()

async def keep_alive_ping(interval: int = 600):
    """Free-инстанс Render засыпает после ~15 мин без входящего HTTP-трафика,
    и вместе с ним останавливается polling бота. Пингуем свой публичный URL
    (через прокси Render — локальный запрос не считается), чтобы не засыпать."""
    if not RENDER_EXTERNAL_URL:
        return
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30)) as session:
        while True:
            await asyncio.sleep(interval)
            try:
                async with session.get(f"{RENDER_EXTERNAL_URL}/") as resp:
                    if resp.status != 200:
                        logger.warning(f"Keep-alive ping: HTTP {resp.status}")
            except Exception as e:
                logger.warning(f"Keep-alive ping не удался: {e}")

# Регистрация хендлеров для работы с Jira через FSM
logger.info("📝 Регистрация хендлеров Jira FSM...")
register_jira_handlers(
    dp=dp, 
    bot=bot, 
    jira_config=JIRA_CONFIG, 
    target_group_id=TARGET_GROUP_ID, 
    target_thread_id=TARGET_THREAD_ID
)

# Регистрация хендлеров нагрузочного тестирования (/stress)
logger.info("🚦 Регистрация хендлеров нагрузочного тестирования...")
# ВРЕМЕННО ОТКЛЮЧЕНО: нагрузочное тестирование
# register_stress_handlers(dp=dp, bot=bot)

# Регистрация команды /team — список пользователей Jira и их задачи в спринте
logger.info("👥 Регистрация хендлеров команды /team...")
register_team_tasks_handlers(dp=dp, bot=bot, jira_config=JIRA_CONFIG)

# Регистрация команды /monthreport — отчет с 1-го числа по текущий момент
logger.info("📊 Регистрация команды /monthreport...")
register_monthly_report_handlers(dp=dp, bot=bot, jira_config=JIRA_CONFIG)

# Регистрация команды /miniapp — запуск Telegram Mini App
logger.info("📱 Регистрация команды /miniapp...")
@dp.message(F.text == "/miniapp")
async def launch_miniapp_command(message: Message):
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="Открыть Mini App", web_app=WebAppInfo(url=MINIAPP_FRONTEND_URL))]
    ])
    await message.reply("Нажмите кнопку, чтобы открыть Mini App:", reply_markup=keyboard)

# рядом с register_team_tasks_handlers(...)
logger.info("🐛 Регистрация хендлера /bugreport...")
register_bugreport_handlers(
    dp=dp,
    bot=bot,
    # /bugreport заводит подзадачи под отдельной родительской задачей (ITDEV-1156),
    # общий JIRA_PARENT_KEY остаётся для /jira и хэштегов.
    jira_config={**JIRA_CONFIG, 'parent': os.getenv('BUGREPORT_PARENT_KEY', 'ITDEV-1156')},
    create_jira_issue_func=create_jira_issue,
)

# Регистрация /autotest — запуск E2E-тестов market_site в GitHub Actions
logger.info("🧪 Регистрация команды /autotest...")
register_market_tests_handlers(
    dp=dp,
    bot=bot,
    service=MarketTestsService(
        repo_full_name=MARKET_TESTS_REPO,
        github_token=os.getenv('MARKET_TESTS_GITHUB_TOKEN') or os.getenv('GITHUB_TOKEN'),
        workflow_file=MARKET_TESTS_WORKFLOW,
        ref=MARKET_TESTS_REF,
        base_url=MARKET_TESTS_BASE_URL,
    ),
)

# Регистрация /help и /start — интерактивное меню возможностей бота
logger.info("ℹ️ Регистрация хендлеров /help...")
register_help_handlers(dp=dp, bot=bot)

# Регистрация FAQ-бота (/ask, #faq) — поиск по Confluence + ответ через Gemini.
# Регистрируется до общих текстовых хендлеров ниже по файлу, чтобы тег #faq
# перехватывался раньше общей Jira-логики (см. handle_text ниже).
logger.info("📚 Регистрация FAQ-бота (Confluence)...")
register_faq_handlers(dp=dp, bot=bot, confluence_config=CONFLUENCE_CONFIG)

# Инициализация AI сервисов
ai_service.init_gemini(GEMINI_API_KEY)


# Регистрация переводчика для конкретной темы
if TRANSLATION_THREAD_ID:
    logger.info(f"🌐 Регистрация переводчика для темы {TRANSLATION_THREAD_ID}")
    register_translator_handlers(dp, TRANSLATION_THREAD_ID)

# =======================
# Обработчики (Handlers)
# =======================

@dp.message(F.text.func(lambda t: bool(t) and "#hr" in t.lower()))
async def hr_menu(message: Message):
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=HR_TOPICS["attendance"]["title"], callback_data="hr_attendance")],
        [InlineKeyboardButton(text=HR_TOPICS["bs_order"]["title"], callback_data="hr_bs_order")],
        [InlineKeyboardButton(text=HR_TOPICS["business_trip"]["title"], callback_data="hr_business_trip")],
        [InlineKeyboardButton(text=HR_TOPICS["uvolnenie"]["title"], callback_data="hr_uvolnenie")]
    ])
    await message.reply("📋 Выберите интересующую тему:", reply_markup=kb)

@dp.callback_query(F.data.startswith("hr_"))
async def hr_topic_detail(callback: CallbackQuery):
    topic_key = callback.data.split("_", 1)[1]
    text = HR_TOPICS.get(topic_key, {}).get("text", "❌ Неизвестная тема.")
    await callback.message.answer(text)
    await callback.answer()

def get_stands_keyboard():
    """Формирует клавиатуру со списком всех стендов"""
    buttons = []
    for name in webhook_handler.stand_urls.keys():
        btn_label = name.replace("deploy ", "").upper()
        if "EXTERNAL" in btn_label: btn_label = "INTEGRATIONS"
        if "SSR PROD" in btn_label: btn_label = "PRODUCTION"
        
        buttons.append(InlineKeyboardButton(text=f"🖥 {btn_label}", callback_data=f"stand_info:{name}"))
    
    kb_rows = [buttons[i:i + 2] for i in range(0, len(buttons), 2)]
    return InlineKeyboardMarkup(inline_keyboard=kb_rows)

@dp.message(F.text == "/stands")
async def show_stands_status(message: Message):
    await message.answer(
        "Выберите стенд, чтобы узнать детали последней сборки:",
        reply_markup=get_stands_keyboard()
    )

@dp.callback_query(F.data == "back_to_stands")
async def handle_back_to_stands(callback: CallbackQuery):
    """Возврат к основному списку стендов"""
    await callback.message.edit_text(
        "Выберите стенд, чтобы узнать детали последней сборки:",
        reply_markup=get_stands_keyboard()
    )
    await callback.answer()

@dp.callback_query(F.data.startswith("stand_info:"))
async def handle_stand_info_callback(callback: CallbackQuery):
    stand_key = callback.data.split(":", 1)[1]
    url = webhook_handler.stand_urls.get(stand_key)
    # 1. Пробуем получить свежие данные напрямую из API (возвращает список)
    builds = await webhook_handler.fetch_latest_build_from_api(stand_key)

    # 2. Если API недоступно, берем из локального кэша (от вебхуков)
    if not builds:
        builds = webhook_handler.latest_builds.get(stand_key.upper())

    # 3. Если и кэш пуст (например, бот только что перезапустился) — БД
    if not builds:
        builds = await get_stand_builds_from_db(stand_key)
    
    # Формируем красивое имя для заголовка
    stand_name_display = stand_key.replace("deploy ", "").upper()
    if "EXTERNAL" in stand_name_display: stand_name_display = "INTEGRATIONS"
    if "SSR PROD" in stand_name_display: stand_name_display = "PRODUCTION"
    
    # 1. Пробуем получить свежие данные напрямую из API (возвращает список)
    builds = await webhook_handler.fetch_latest_build_from_api(stand_key)
    
    # 2. Если API недоступно, берем из локального кэша (от вебхуков)
    if not builds:
        builds = webhook_handler.latest_builds.get(stand_key.upper())
    
    if not builds:
        text = f"📍 <b>Стенд:</b> {stand_name_display}\n\n📭 Данных о последних сборках пока нет."
        latest = None
    else:
        latest = builds[0]
        lines = [f"📍 <b>Стенд:</b> {stand_name_display}\n"]
        for i, build in enumerate(builds):
            prefix = "🟢 <b>Последний</b>" if i == 0 else f"🔹 #{i + 1}"
            lines.append(
                f"{prefix}\n"
                f"   📝 <i>{build['commit']}</i>\n"
                f"   👤 @{build['actor']}   📅 {build['date']}"
            )
        text = "\n\n".join(lines)
    
    # Формируем кнопки
    kb_list = [[InlineKeyboardButton(text="🌐 Открыть стенд", url=url)]] if url else []
    if latest and latest.get("url"):
        kb_list.append([InlineKeyboardButton(text="🛠 Последний билд в GitHub", url=latest["url"])])
    kb_list.append([InlineKeyboardButton(text="⬅️ Назад к списку", callback_data="back_to_stands")])
    
    kb = InlineKeyboardMarkup(inline_keyboard=kb_list)
    
    await callback.message.edit_text(text, reply_markup=kb, disable_web_page_preview=True)
    await callback.answer()

# Фото, присланное боту в ЛИЧНЫЕ сообщения -> пересылаем в основной чат.
# Зарегистрирован ВЫШЕ общего @dp.message(F.photo), чтобы перехватывать
# личные фото раньше Jira-логики (которая рассчитана на группу).
@dp.message(F.photo, F.chat.type == "private")
async def handle_private_photo(message: types.Message):
    await handle_personal_photo(
        bot=bot,
        message=message,
        target_group_id=TARGET_GROUP_ID,
        target_thread_id=TARGET_THREAD_ID,
    )

@dp.message(F.photo)
async def handle_photo(message: types.Message):
    caption = message.caption or ""
    caption_lower = caption.lower()
 
    # Есть Jira-тег → создаём задачу (старое поведение, работает во всех топиках)
    if any(tag in caption_lower for tag in TRIGGER_TAGS):
        async def jira_wrapper(text, author, file_bytes, filename, thread_prefix):
            key = await create_jira_issue(
                bot=bot, jira_config=JIRA_CONFIG,
                title=text[:50], description=text, author=author,
                files=[message.photo[-1].file_id], thread_prefix=thread_prefix
            )
            return bool(key), key
 
        await handle_photo_message(
            bot=bot, message=message, trigger_tags=TRIGGER_TAGS,
            create_jira_ticket=jira_wrapper, jira_url=JIRA_URL
        )
        return
 
    # Нет тега → анализ скриншота ТОЛЬКО в топике VISION_THREAD_ID (1886)
    #if message.message_thread_id == VISION_THREAD_ID:
     #   await handle_vision_message(bot=bot, message=message)

@dp.message(F.text & ~F.text.startswith("/"), F.chat.type == "private")
async def handle_private_text(message: Message):
    await handle_personal_text(
        bot=bot,
        message=message,
        target_group_id=TARGET_GROUP_ID,
        target_thread_id=TARGET_THREAD_ID,
    )

@dp.message(F.text & ~F.text.startswith("/"))
async def handle_text(message: Message):
    async def jira_wrapper(text, author, file_bytes, filename, thread_prefix):
        key = await create_jira_issue(
            bot=bot, jira_config=JIRA_CONFIG, 
            title=text[:50], description=text, author=author,
            thread_prefix=thread_prefix
        )
    await process_text_message(
        message=message, TRIGGER_TAGS=TRIGGER_TAGS, CHECK_TAG=CHECK_TAG, 
        THREAD_PREFIXES=THREAD_PREFIXES, create_jira_ticket=jira_wrapper, bot=bot, JIRA_URL=JIRA_URL
    )

@dp.callback_query(F.data == "jira_release_status")
async def callback_jira_release_status(callback: CallbackQuery):
    await handle_jira_release_status(
        callback, 
        JIRA_CONFIG['email'], 
        JIRA_CONFIG['token'], 
        JIRA_CONFIG['project'], 
        JIRA_CONFIG['url']
    )

# =======================
# Фоновая обертка
# =======================
async def run_background_task(coro_func, *args, interval: int = 60, **kwargs):
    while True:
        try:
            await coro_func(*args, **kwargs)
        except asyncio.CancelledError:
            break
        except Exception as e:
            logger.exception(f"Ошибка в задаче {coro_func.__name__}: {e}")
        await asyncio.sleep(interval)

# =======================
# Главная функция
# =======================
async def main():
    logger.info("🚀 Бот стартует")

    bot_user = await bot.get_me()

    # Инициализация AI сервиса (Gemini)
    logger.info("⚙️ Инициализация Gemini AI сервиса...")
    ai_service.init_gemini(GEMINI_API_KEY)

    logger.info("🗄 Подключение к базе данных...")
    await init_db()

    # Запуск Health Check сервера
    logger.info("🌐 Запуск веб-сервера (Health Check & Webhooks)...") # Pass the globally defined 'app'
    asyncio.create_task(start_web_server(app, webhook_handler, bot_user))
    asyncio.create_task(keep_alive_ping())

    # Обновляем начальные статусы в админке
    monitor.update_status("Core", "OK")
    monitor.update_status("GitHub Webhooks", "OK")
    monitor.update_status("Calendar Service", "OK")
    monitor.update_status("Daily Reminders", "OK")
    monitor.update_status("Jira Release Monitor", "OK")
    monitor.update_status("Translator Service", "OK")
    monitor.update_status("Jira FSM", "OK")
    monitor.update_status("Monthly Report", "OK")
    monitor.update_status("Stress Test", "OK")
    monitor.update_status("FAQ Bot", "OK")
    monitor.update_status("Autotest Bugs Monitor", "OK")
    monitor.update_status("Autotest Runs Monitor", "OK")
    monitor.update_status("Aplaut Reviews", "OK")

    # 1. Сервисы календаря и напоминаний
    logger.info("📅 Запуск мониторинга календаря...")
    # Мониторинг общего календаря группы
    asyncio.create_task(check_calendar_events(bot, TARGET_GROUP_ID, ICS_URL))
    # Мониторинг твоего личного календаря
    asyncio.create_task(check_calendar_events(bot, PERSONAL_CHAT_ID, PERSONAL_CALENDAR_URL))

    logger.info("⏰ Запуск ежедневных напоминаний...")
    asyncio.create_task(start_reminders(bot, TARGET_GROUP_ID, TARGET_THREAD_ID))

    # 2. Мониторинг релизов Jira
    logger.info("📦 Запуск фонового мониторинга релизов Jira...")
    asyncio.create_task(run_background_task(
        jira_release_check, 
        bot, 
        TARGET_GROUP_ID, 
        JIRA_CONFIG['email'], 
        JIRA_CONFIG['token'], 
        JIRA_CONFIG['project'], 
        JIRA_CONFIG['url'], 
        logger, 
        100, 
        thread_id=TARGET_THREAD_ID
    ))

    # 3. Мониторинг Code Review
    logger.info("🔍 Запуск мониторинга Code Review...")
    asyncio.create_task(run_code_review_monitor(
        bot, 
        TARGET_GROUP_ID, 
        TARGET_THREAD_ID, 
        JIRA_CONFIG['email'], 
        JIRA_CONFIG['token'], 
        JIRA_CONFIG['url'], 
        JIRA_CONFIG['project']
    ))

    # 3.1 Ежемесячный отчет по релизам/задачам/багам (1-30 число, отправка 30-го)
    logger.info("📊 Запуск мониторинга ежемесячного отчета...")
    asyncio.create_task(run_background_task(
        check_monthly_report,
        bot,
        TARGET_GROUP_ID,
        TARGET_THREAD_ID,
        JIRA_CONFIG['email'],
        JIRA_CONFIG['token'],
        JIRA_CONFIG['project'],
        JIRA_CONFIG['url'],
        interval=3600  # проверяем раз в час, отправит отчет только в отчетный день
    ))

    # 3.2 Мониторинг новых багов автотестов (подзадачи AUTOTEST_BUGS_PARENT_KEY)
    logger.info("🐞 Запуск мониторинга багов автотестов...")
    asyncio.create_task(run_background_task(
        check_autotest_bug_subtasks,
        bot,
        TARGET_GROUP_ID,
        TESTERS_THREAD_ID,
        JIRA_CONFIG['email'],
        JIRA_CONFIG['token'],
        JIRA_CONFIG['url'],
        AUTOTEST_BUGS_PARENT_KEY,
        interval=180  # раз в 3 минуты
    ))

    # 3.3 Мониторинг прогонов автотестов MechtaATest (Cypress, GitHub Actions)
    logger.info("🧪 Запуск мониторинга прогонов автотестов...")
    asyncio.create_task(run_background_task(
        check_autotest_runs,
        autotest_runs_service,
        interval=300  # раз в 5 минут
    ))

    # 3.4 Отзывы Aplaut приходят вебхуком (POST /webhook/aplaut); при самом
    # первом запуске один раз отправляем последний отзыв
    logger.info("📝 Проверка первого запуска уведомлений об отзывах Aplaut...")
    asyncio.create_task(aplaut_handler.send_latest_on_first_run())

    # 4. Очистка вебхуков
    logger.info("🧹 Очистка старых вебхуков...")
    await bot.delete_webhook(drop_pending_updates=True)

    # Запуск Polling
    logger.info(f"Запуск polling для группы {TARGET_GROUP_ID}, топик {TARGET_THREAD_ID}")
    await dp.start_polling(bot)

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        logger.info("Бот остановлен")
