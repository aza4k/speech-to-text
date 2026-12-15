"""AI Protokol — Django sozlamalari.

Barcha muhim qiymatlar muhit o'zgaruvchilari orqali o'zgartiriladi (.env fayli
`deploy/` ichidagi systemd unitlari tomonidan yuklanadi).
"""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent          # backend/
PROJECT_DIR = BASE_DIR.parent                               # ai-protokol/
DATA_DIR = Path(os.environ.get("AIP_DATA_DIR", PROJECT_DIR / "data"))
MODELS_DIR = Path(os.environ.get("AIP_MODELS_DIR", PROJECT_DIR / "models"))
FRONTEND_DIST = Path(os.environ.get("AIP_FRONTEND_DIST", PROJECT_DIR / "frontend" / "dist"))


def _secret_key():
    key = os.environ.get("DJANGO_SECRET_KEY")
    if key:
        return key
    # Kalit berilmagan bo'lsa, bir marta yaratib, data/ ichida saqlaymiz.
    path = DATA_DIR / ".secret_key"
    if path.exists():
        return path.read_text().strip()
    from django.core.management.utils import get_random_secret_key
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    key = get_random_secret_key()
    path.write_text(key)
    path.chmod(0o600)
    return key


SECRET_KEY = _secret_key()
DEBUG = os.environ.get("DJANGO_DEBUG", "0") == "1"
ALLOWED_HOSTS = [h for h in os.environ.get("DJANGO_ALLOWED_HOSTS", "*").split(",") if h]
CSRF_TRUSTED_ORIGINS = [o for o in os.environ.get("DJANGO_CSRF_TRUSTED_ORIGINS", "").split(",") if o]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "rest_framework",
    "protocol",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.sqlite3",
        "NAME": DATA_DIR / "db.sqlite3",
        # Web va worker jarayonlari bir vaqtda yozganda bloklanmasligi uchun WAL.
        "OPTIONS": {
            "init_command": "PRAGMA journal_mode=WAL; PRAGMA synchronous=NORMAL;",
            "transaction_mode": "IMMEDIATE",
            "timeout": 30,
        },
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator"},
]

LANGUAGE_CODE = "uz"
TIME_ZONE = "Asia/Tashkent"
USE_I18N = True
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = DATA_DIR / "static"
MEDIA_ROOT = DATA_DIR / "media"
MEDIA_URL = "/media/"

# React build (frontend/dist) WhiteNoise orqali beriladi; index.html esa SPA view orqali.
WHITENOISE_ROOT = FRONTEND_DIST if FRONTEND_DIST.exists() else None
WHITENOISE_MAX_AGE = 3600

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Yuklanadigan audio hajmi (nginx'da ham client_max_body_size shunga mos).
DATA_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 10 * 1024 * 1024
AIP_MAX_UPLOAD_MB = int(os.environ.get("AIP_MAX_UPLOAD_MB", "500"))

SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_AGE = 60 * 60 * 12

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework.authentication.SessionAuthentication"],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_THROTTLE_RATES": {"login": "10/min"},
    "NUM_PROXIES": 1,  # nginx orqasida: login cheklovi haqiqiy mijoz IP bo'yicha
}

# ---- Nutq va gapiruvchi modellari ----
AIP_STT_ENGINE = os.environ.get("AIP_STT_ENGINE", "local").strip().lower()
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
AIP_GEMINI_TRANSCRIBE_MODEL = os.environ.get("AIP_GEMINI_TRANSCRIBE_MODEL", "gemini-3.5-transcribe")
AIP_GEMINI_LIVE_MODEL = os.environ.get("AIP_GEMINI_LIVE_MODEL", "gemini-3.5-transcribe-live")
AIP_GEMINI_TRANSCRIBE_MODE = os.environ.get("AIP_GEMINI_TRANSCRIBE_MODE", "verbatim").strip().lower()
AIP_GEMINI_LANG = os.environ.get("AIP_GEMINI_LANG", "auto").strip().lower()
AIP_GEMINI_REFINE = os.environ.get("AIP_GEMINI_REFINE", "1") == "1"
AIP_GEMINI_REFINE_MODEL = os.environ.get("AIP_GEMINI_REFINE_MODEL", "gemini-4-hydrogen")

AIP_STT_MODEL = os.environ.get("AIP_STT_MODEL", str(MODELS_DIR / "stt"))
AIP_STT_COMPUTE = os.environ.get("AIP_STT_COMPUTE", "int8")
AIP_STT_THREADS = int(os.environ.get("AIP_STT_THREADS", "4"))
AIP_STT_BEAM = int(os.environ.get("AIP_STT_BEAM", "1"))
# Ruscha nutq uchun kuchli ko'p tilli model (bo'lmasa o'zbek modeli ishlatiladi)
AIP_STT_MODEL_RU = os.environ.get("AIP_STT_MODEL_RU", str(MODELS_DIR / "stt-ru"))
# Neytral til aniqlovchi (kichik ko'p tilli Whisper). Bo'lmasa AIP_STT_MODEL_RU ishlatiladi.
AIP_LID_MODEL = os.environ.get("AIP_LID_MODEL", str(MODELS_DIR / "lid"))
# Qo'shimcha hotwords (ismlar, atamalar), vergul yoki bo'sh joy bilan
AIP_HOTWORDS = os.environ.get("AIP_HOTWORDS", "")
# Jonli rejim: alohida jarayon (manage.py run_live), o'z modeli bilan
AIP_LIVE_THREADS = int(os.environ.get("AIP_LIVE_THREADS", "2"))
# CPU'da jonli kechikishni kamaytirish uchun ruscha nutqqa kichikroq model berish mumkin (bo'sh — AIP_STT_MODEL_RU)
AIP_LIVE_STT_MODEL_RU = os.environ.get("AIP_LIVE_STT_MODEL_RU", "")
AIP_LIVE_MAX_HOURS = float(os.environ.get("AIP_LIVE_MAX_HOURS", "6"))
AIP_DIAR_SEGMENTATION = os.environ.get(
    "AIP_DIAR_SEGMENTATION",
    str(MODELS_DIR / "diar" / "sherpa-onnx-pyannote-segmentation-3-0" / "model.onnx"),
)
AIP_DIAR_EMBEDDING = os.environ.get("AIP_DIAR_EMBEDDING", str(MODELS_DIR / "diar" / "embedding.onnx"))
AIP_DIAR_THRESHOLD = float(os.environ.get("AIP_DIAR_THRESHOLD", "0.72"))

# ---- Samaradorlik (AI vs inson kotib) mezonlari ----
# Tajribali kotibning o'rtacha yozish tezligi: 80 so'z/daqiqa (kamida audio uzunligicha tinglash vaqti bilan).
AIP_HUMAN_WPM = int(os.environ.get("AIP_HUMAN_WPM", "80"))

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"plain": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "plain"}},
    "root": {"handlers": ["console"], "level": "INFO"},
}

# HTTPS sozlanmaguncha COOP sarlavhasi brauzer tomonidan e'tiborsiz qoldiriladi va konsolni to'ldiradi.
# HTTPS yoqilganda AIP_HTTPS=1 qilib qo'ying.
if os.environ.get("AIP_HTTPS", "0") == "1":
    SECURE_CROSS_ORIGIN_OPENER_POLICY = "same-origin"
    SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = True
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")  # nginx TLS'ni tugatadi
else:
    SECURE_CROSS_ORIGIN_OPENER_POLICY = None
