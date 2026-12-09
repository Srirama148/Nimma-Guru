import os
from pathlib import Path

from dotenv import load_dotenv


BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

SECRET_KEY = os.environ.get("SECRET_KEY")

if not SECRET_KEY:
    raise ValueError("SECRET_KEY is missing from environment variables")

DEBUG = os.getenv("DEBUG", "False").lower() in {"true", "1", "yes"}
AI_PROVIDER = os.getenv("AI_PROVIDER", "gemini").strip().lower()
ALLOWED_HOSTS = [
    host.strip()
    for host in os.getenv("ALLOWED_HOSTS", "127.0.0.1,localhost").split(",")
    if host.strip()
]
CSRF_TRUSTED_ORIGINS = [
    "https://nimma-guru-production.up.railway.app",
]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "accounts.apps.AccountsConfig",
    "dashboard.apps.DashboardConfig",
    "courses.apps.CoursesConfig",
    "materials.apps.MaterialsConfig",
    "ai_assistant.apps.AiAssistantConfig",
    "quizzes.apps.QuizzesConfig",
    "examinations.apps.ExaminationsConfig",
    "certificates.apps.CertificatesConfig",
    "notifications.apps.NotificationsConfig",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "nimma_guru.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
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

WSGI_APPLICATION = "nimma_guru.wsgi.application"


DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.mysql",
        "NAME": os.getenv("DB_NAME", "nimma_guru_db"),
        "USER": os.getenv("DB_USER", "root"),
        "PASSWORD": os.getenv("DB_PASSWORD", ""),
        "HOST": os.getenv("DB_HOST", "localhost"),
        "PORT": os.getenv("DB_PORT", "3306"),
        "OPTIONS": {"charset": "utf8mb4"},
    }
}


AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator",
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator",
    },
]


LANGUAGE_CODE = "en-us"
DEFAULT_CHARSET = "utf-8"
TIME_ZONE = "Asia/Kolkata"
USE_I18N = True
USE_TZ = True

AUTH_USER_MODEL = "accounts.User"
LOGIN_URL = "login_ui"
LOGIN_REDIRECT_URL = "/"
LOGOUT_REDIRECT_URL = "/"

STATIC_URL = "/static/"
STATICFILES_DIRS = [BASE_DIR / "static"]
STATIC_ROOT = BASE_DIR / "staticfiles"

STATICFILES_STORAGE = "whitenoise.storage.CompressedManifestStaticFilesStorage"
MEDIA_URL = "/media/"
MEDIA_ROOT = BASE_DIR / "media"
PRIVATE_MEDIA_ROOT = Path(os.getenv("PRIVATE_MEDIA_ROOT", BASE_DIR / "private_media"))
CERTIFICATE_PUBLIC_BASE_URL = os.getenv(
    "CERTIFICATE_PUBLIC_BASE_URL",
    "http://127.0.0.1:8000" if DEBUG else "",
).strip()
CERTIFICATE_LOGO_PATH = Path(
    os.getenv(
        "CERTIFICATE_LOGO_PATH",
        BASE_DIR / "static" / "certificates" / "nimma_guru_logo.png",
    )
)
CERTIFICATE_SIGNATURE_PATH = Path(
    os.getenv(
        "CERTIFICATE_SIGNATURE_PATH",
        BASE_DIR / "static" / "certificates" / "authorized_signature.jpg",
    )
)
MATERIAL_PDF_MAX_SIZE = int(os.getenv("MATERIAL_PDF_MAX_SIZE", 20 * 1024 * 1024))
QUESTION_PAPER_MAX_SIZE = int(os.getenv("QUESTION_PAPER_MAX_SIZE", 20 * 1024 * 1024))
MATERIAL_VIDEO_MAX_SIZE = int(os.getenv("MATERIAL_VIDEO_MAX_SIZE", 100 * 1024 * 1024))
AI_PDF_CHUNK_SIZE = int(os.getenv("AI_PDF_CHUNK_SIZE", "6000"))
AI_PDF_CHUNK_OVERLAP = int(os.getenv("AI_PDF_CHUNK_OVERLAP", "500"))
AI_PDF_MAX_PAGES = int(os.getenv("AI_PDF_MAX_PAGES", "500"))
AI_RAG_TOP_K = int(os.getenv("AI_RAG_TOP_K", "5"))
AI_RAG_CONTEXT_TOKENS = int(os.getenv("AI_RAG_CONTEXT_TOKENS", "5000"))
AI_CHAT_MAX_QUESTION_LENGTH = int(os.getenv("AI_CHAT_MAX_QUESTION_LENGTH", "2000"))
AI_CHAT_HISTORY_LIMIT = int(os.getenv("AI_CHAT_HISTORY_LIMIT", "8"))
AI_CHAT_REQUESTS_PER_HOUR = int(os.getenv("AI_CHAT_REQUESTS_PER_HOUR", "30"))
MATERIALS_STORAGE = {
    "BACKEND": os.getenv("MATERIALS_STORAGE_BACKEND", "materials.storage.PrivateMaterialStorage"),
    "OPTIONS": {},
}

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

EMAIL_BACKEND = os.getenv(
    "EMAIL_BACKEND",
    "django.core.mail.backends.console.EmailBackend",
)
DEFAULT_FROM_EMAIL = os.getenv("DEFAULT_FROM_EMAIL", "Nimma Guru <noreply@nimmaguru.local>")
EMAIL_HOST = os.getenv("EMAIL_HOST", "")
EMAIL_PORT = int(os.getenv("EMAIL_PORT", "587"))
EMAIL_HOST_USER = os.getenv("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = os.getenv("EMAIL_USE_TLS", "True").lower() in {"true", "1", "yes"}
