import os
from pathlib import Path
from dotenv import load_dotenv
import dj_database_url
BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")
SECRET_KEY = os.environ["SECRET_KEY"]
DEBUG = os.environ.get("DEBUG") == "1"
if not DEBUG and SECRET_KEY in ("", "change-me"):          # never run a live site with the placeholder key (it would make sessions/reset links forgeable)
    from django.core.exceptions import ImproperlyConfigured
    raise ImproperlyConfigured("Set a long random SECRET_KEY in .env before running with DEBUG=0.")
ALLOWED_HOSTS = ["*"] if DEBUG else [h for h in os.environ.get("ALLOWED_HOSTS", "").split(",") if h]
INSTALLED_APPS = ["django.contrib.admin","django.contrib.auth","django.contrib.contenttypes",
    "django.contrib.sessions","django.contrib.messages","django.contrib.staticfiles","booking"]
MIDDLEWARE = ["django.middleware.security.SecurityMiddleware","django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware","django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware","django.contrib.messages.middleware.MessageMiddleware","django.middleware.clickjacking.XFrameOptionsMiddleware"]
ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"
TEMPLATES = [{"BACKEND":"django.template.backends.django.DjangoTemplates","DIRS":[BASE_DIR/"templates"],"APP_DIRS":True,
    "OPTIONS":{"context_processors":["django.template.context_processors.request",
    "django.contrib.auth.context_processors.auth","booking.context.site","django.contrib.messages.context_processors.messages"]}}]

if os.environ.get("DATABASE_URL"):
    DATABASES = {
        "default": dj_database_url.config(
            conn_max_age=600,
            ssl_require=not DEBUG,
        )
    }
else:
    DATABASES = {
        "default": {
            "ENGINE": "django.db.backends.postgresql",
            "NAME": os.environ.get("DB_NAME", "cinebook"),
            "USER": os.environ.get("DB_USER", "postgres"),
            "PASSWORD": os.environ.get("DB_PASSWORD", ""),
            "HOST": os.environ.get("DB_HOST", "localhost"),
            "PORT": os.environ.get("DB_PORT", "5432"),
        }
    }

STATIC_URL = "/static/"; MEDIA_URL = "/media/"; MEDIA_ROOT = BASE_DIR/"media"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
TIME_ZONE = "Asia/Kolkata"; USE_TZ = True
SEAT_HOLD_SECONDS = 120
SEAT_PAYMENT_SECONDS = int(os.environ.get("SEAT_PAYMENT_SECONDS", "420"))   # once the customer clicks Pay the hold is extended to this, so 3-D Secure / UPI approval has time to finish
RAZORPAY_KEY_ID = os.environ.get("RAZORPAY_KEY_ID","")
RAZORPAY_KEY_SECRET = os.environ.get("RAZORPAY_KEY_SECRET","")
RAZORPAY_WEBHOOK_SECRET = os.environ.get("RAZORPAY_WEBHOOK_SECRET","")
CELERY_BROKER_URL = os.environ.get("REDIS_URL","redis://localhost:6379/0")
CELERY_BEAT_SCHEDULE = {"release-expired-holds":{"task":"booking.tasks.release_expired_holds","schedule":15.0},
                        "sync-tmdb-releases":{"task":"booking.tasks.sync_tmdb_releases","schedule":6 * 3600.0}}
_smtp = bool(os.environ.get("EMAIL_HOST_USER") and os.environ.get("EMAIL_HOST_PASSWORD")) or os.environ.get("USE_SMTP") == "1"
EMAIL_BACKEND = ("django.core.mail.backends.smtp.EmailBackend" if (_smtp or not DEBUG)       # credentials in .env => real e-mail, otherwise printed in the terminal
                 else "django.core.mail.backends.console.EmailBackend")    # set USE_SMTP=1 to send real mail while developing
EMAIL_HOST = os.environ.get("EMAIL_HOST", "smtp.gmail.com"); EMAIL_PORT = int(os.environ.get("EMAIL_PORT", "587"))
EMAIL_USE_TLS = os.environ.get("EMAIL_USE_TLS", "1") == "1"
EMAIL_HOST_USER = os.environ.get("EMAIL_HOST_USER", ""); EMAIL_HOST_PASSWORD = os.environ.get("EMAIL_HOST_PASSWORD", "")
LOGIN_EMAIL_ENABLED = os.environ.get("LOGIN_EMAIL_ENABLED", "1") == "1"   # "Welcome back" email after every successful login
LOGIN_EMAIL_ASYNC = True                                                  # sent in a background thread: login is never slowed down or blocked
EMAIL_TIMEOUT = int(os.environ.get("EMAIL_TIMEOUT", "10")); EMAIL_USE_SSL = os.environ.get("EMAIL_USE_SSL", "0") == "1"
DEFAULT_FROM_EMAIL = os.environ.get("DEFAULT_FROM_EMAIL", EMAIL_HOST_USER or "CineBook <noreply@cinebook.local>")
LOGIN_URL = "/accounts/login/"; LOGIN_REDIRECT_URL = "/"; LOGOUT_REDIRECT_URL = "/"
TMDB_API_KEY = os.environ.get("TMDB_API_KEY", ""); TMDB_READ_TOKEN = os.environ.get("TMDB_READ_TOKEN", "")   # free key: themoviedb.org/settings/api
TMDB_SYNC_INTERVAL = int(os.environ.get("TMDB_SYNC_INTERVAL", str(6 * 3600)))       # seconds between automatic Premieres / Coming Soon refreshes
TMDB_SYNC_MAX_PAGES = int(os.environ.get("TMDB_SYNC_MAX_PAGES", "10"))              # pages (20 movies each) fetched per language; TMDB itself never serves more than 500
SITE_URL = os.environ.get("SITE_URL", "http://127.0.0.1:8000")
AUTHENTICATION_BACKENDS = ["booking.auth_backends.EmailOrUsernameBackend"]          # sign in with e-mail OR username
PASSWORD_RESET_TIMEOUT = 3600                                                       # password-reset links work for 1 hour and only once
AUTH_PASSWORD_VALIDATORS = [{"NAME": f"django.contrib.auth.password_validation.{n}"} for n in
    ("UserAttributeSimilarityValidator", "MinimumLengthValidator", "CommonPasswordValidator", "NumericPasswordValidator")]

# ---------- Production hardening / deployment ----------
MIDDLEWARE.insert(1, "whitenoise.middleware.WhiteNoiseMiddleware")
STATIC_ROOT = BASE_DIR / "staticfiles"
WHITENOISE_USE_FINDERS = DEBUG
LOGGING = {"version": 1, "disable_existing_loggers": False,
    "formatters": {"std": {"format": "%(asctime)s %(levelname)s %(name)s: %(message)s"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "std"}},
    "root": {"handlers": ["console"], "level": os.environ.get("LOG_LEVEL", "INFO")}}
if not DEBUG:
    SECURE_SSL_REDIRECT = os.environ.get("SECURE_SSL_REDIRECT", "1") == "1"
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = True
    SECURE_HSTS_SECONDS = 31536000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True
    CSRF_TRUSTED_ORIGINS = [o for o in os.environ.get("CSRF_TRUSTED_ORIGINS", "").split(",") if o]
    # shared cache so login throttling works across all gunicorn workers
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.redis.RedisCache", "LOCATION": CELERY_BROKER_URL}}

