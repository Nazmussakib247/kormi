import os
import secrets


def load_env_file(path=".env"):
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip('"'))


load_env_file()


def env(name, default=""):
    return os.environ.get(name, "").strip() or default


APP_NAME = env("APP_NAME", "Kormi")
COMPANY_NAME = env("COMPANY_NAME", "NeXora Technologies")
OWNER_PASSWORD = env("OWNER_PASSWORD")


def own_secret(path="kormi.key"):
    """Without SECRET_KEY, make one and keep it in a file, so a restart does not lose saved API keys."""
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return f.read().strip()
    value = secrets.token_hex(32)
    with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as f:
        f.write(value)
    return value


SECRET_KEY = env("SECRET_KEY") or own_secret()
COOKIE_SECURE = env("COOKIE_SECURE", "false").lower() == "true"

DATABASE_URL = env("DATABASE_URL", "sqlite:///kormi.db")
if DATABASE_URL.startswith("postgres://"):
    DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql+psycopg://", 1)
elif DATABASE_URL.startswith("postgresql://"):
    DATABASE_URL = DATABASE_URL.replace("postgresql://", "postgresql+psycopg://", 1)

GEMINI_API_KEY = env("GEMINI_API_KEY")
GEMINI_MODEL = env("GEMINI_MODEL", "gemini-2.5-flash")
GROQ_API_KEY = env("GROQ_API_KEY")
GROQ_MODEL = env("GROQ_MODEL", "openai/gpt-oss-120b")
# Any other service that copies the OpenAI format.
AI_URL = env("AI_URL")
AI_KEY = env("AI_KEY")
AI_MODEL = env("AI_MODEL")
LLM_TIMEOUT = float(env("LLM_TIMEOUT", "90"))
# Pause between model calls, so a free API key does not hit its rate limit.
LLM_PAUSE = float(env("LLM_PAUSE", "4"))

# Times of routines are in this time zone.
TIMEZONE = env("TIMEZONE", "Asia/Dhaka")
MAX_ROUTINES_PER_DAY = int(env("MAX_ROUTINES_PER_DAY", "12"))

MAX_TASKS = int(env("MAX_TASKS", "8"))
MAX_REVISIONS = int(env("MAX_REVISIONS", "2"))
MAX_CALLS_PER_RUN = int(env("MAX_CALLS_PER_RUN", "120"))
MAX_STEPS = int(env("MAX_STEPS", "12"))
# Stops everything for the rest of the day, so a mistake cannot empty an AI account.
MAX_CALLS_PER_DAY = int(env("MAX_CALLS_PER_DAY", "1000"))
PASS_SCORE = int(env("PASS_SCORE", "7"))
MAX_EMAILS_PER_DAY = int(env("MAX_EMAILS_PER_DAY", "20"))
EMAIL_GAP_DAYS = int(env("EMAIL_GAP_DAYS", "3"))

# Public map servers whose rules allow any project. The first one that answers is used.
MAP_SERVERS = env(
    "MAP_SERVERS",
    "https://overpass.private.coffee/api/interpreter https://maps.vk.com/osm/tools/overpass/api/interpreter",
).split()
# The map servers like to know whom to write to when something goes wrong.
MAP_CONTACT = env("MAP_CONTACT")
# How often the automatic search asks a map server. The public ones are shared by everyone, so keep it low.
MAP_SEARCHES_PER_DAY = int(env("MAP_SEARCHES_PER_DAY", "48"))
# Streets on the lead map when you zoom in. The word none leaves only the shapes of the countries.
MAP_TILES = env("MAP_TILES", "https://tile.openstreetmap.org/{z}/{x}/{y}.png")
if MAP_TILES.lower() == "none":
    MAP_TILES = ""
# Phone numbers without a country code are read as numbers of this country.
HOME_COUNTRY = env("HOME_COUNTRY", "BD").upper()

# A web address that receives finished posts, for example an n8n or Make webhook.
PUBLISH_WEBHOOK = env("PUBLISH_WEBHOOK")

# When on, the sign in page has a button for visitors. Each visitor gets a separate company with sample data.
DEMO_FOR_VISITORS = env("DEMO_FOR_VISITORS", "false").lower() == "true"
MAX_GUESTS = int(env("MAX_GUESTS", "15"))
GUEST_MINUTES = int(env("GUEST_MINUTES", "45"))

MAX_WEB_CALLS_PER_DAY = int(env("MAX_WEB_CALLS_PER_DAY", "40"))
GITHUB_URL = env("GITHUB_URL", "https://api.github.com").rstrip("/")
TELEGRAM_URL = env("TELEGRAM_URL", "https://api.telegram.org").rstrip("/")

SMTP_HOST = env("SMTP_HOST")
SMTP_PORT = int(env("SMTP_PORT", "587"))
SMTP_USER = env("SMTP_USER")
SMTP_PASSWORD = env("SMTP_PASSWORD")
MAIL_FROM = env("MAIL_FROM", SMTP_USER)
