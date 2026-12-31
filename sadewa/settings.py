"""
Django settings for sadewa project (Sistem Administrasi dan Sewa Asrama BP3 Curug).
"""

from pathlib import Path
import importlib.util
import os
import environ

# Build paths inside the project like this: BASE_DIR / 'subdir'.
BASE_DIR = Path(__file__).resolve().parent.parent

# Inisialisasi environ
env = environ.Env(
    DEBUG=(bool, True),
    DB_ENGINE=(str, 'django.db.backends.mysql'),
    DB_NAME=(str, 'sadewa_db'),
    DB_USER=(str, 'root'),
    DB_PASSWORD=(str, ''),
    DB_HOST=(str, '127.0.0.1'),
    DB_PORT=(str, '3306'),
    USE_SQLITE=(bool, False),
)

# Baca file .env jika ada
environ.Env.read_env(os.path.join(BASE_DIR, '.env'))

SECRET_KEY = env('SECRET_KEY', default='django-insecure-sadewa-bp3-curug-2026-super-secret-key')

DEBUG = env('DEBUG')

ALLOWED_HOSTS = env.list('ALLOWED_HOSTS', default=['*'])

# Keamanan dan Asal Terpercaya CSRF untuk Akses Publik (Tunnel HTTPS, Hostname & LAN IP)
_default_trusted_origins = [
    'https://*.ngrok-free.app',
    'https://*.ngrok.io',
    'https://*.ngrok.app',
    'https://*.trycloudflare.com',
    'http://localhost:8000',
    'http://127.0.0.1:8000',
]
try:
    import socket
    _hostname = socket.gethostname()
    _default_trusted_origins.append(f"http://{_hostname}:8000")
    for _ip in socket.gethostbyname_ex(_hostname)[2]:
        _default_trusted_origins.append(f"http://{_ip}:8000")
except Exception:
    pass

CSRF_TRUSTED_ORIGINS = env.list('CSRF_TRUSTED_ORIGINS', default=_default_trusted_origins)
SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')
USE_X_FORWARDED_HOST = env.bool('USE_X_FORWARDED_HOST', default=not DEBUG)
SESSION_COOKIE_SECURE = env.bool('SESSION_COOKIE_SECURE', default=not DEBUG)
CSRF_COOKIE_SECURE = env.bool('CSRF_COOKIE_SECURE', default=not DEBUG)
SECURE_SSL_REDIRECT = env.bool('SECURE_SSL_REDIRECT', default=False)


# Definisi Aplikasi
INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',

    # Third-party packages
    'rest_framework',

    # Aplikasi Inti SADEWA (15 Modul sesuai PRD Bab 16)
    'accounts',
    'access',
    'rooms',
    'classrooms',
    'bookings',
    'billing',
    'attendance',
    'maintenance',
    'workorders',
    'facilitycare',
    'food',
    'info',
    'display',
    'analytics',
    'notifications',
    'audit',
]

_HAS_WHITENOISE = importlib.util.find_spec('whitenoise') is not None

MIDDLEWARE = [
    'django.middleware.gzip.GZipMiddleware',
    'django.middleware.security.SecurityMiddleware',
    *(
        ['whitenoise.middleware.WhiteNoiseMiddleware']
        if _HAS_WHITENOISE
        else []
    ),
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'access.middleware.RoleAccessControlMiddleware',
    'accounts.middleware.ActiveUserTrackingMiddleware',
    'accounts.middleware.AutoSyncMigrationMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'sadewa.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'access.context_processors.user_permissions',
            ],
        },
    },
]

WSGI_APPLICATION = 'sadewa.wsgi.application'

# Database Configuration (MySQL / MariaDB dengan fallback opsi)
if env('USE_SQLITE'):
    DATABASES = {
        'default': {
            'ENGINE': 'django.db.backends.sqlite3',
            'NAME': BASE_DIR / 'db.sqlite3',
        }
    }
else:
    DATABASES = {
        'default': {
            'ENGINE': env('DB_ENGINE'),
            'NAME': env('DB_NAME'),
            'USER': env('DB_USER'),
            'PASSWORD': env('DB_PASSWORD'),
            'HOST': env('DB_HOST'),
            'PORT': env('DB_PORT'),
            # Di cPanel/production default 0 agar tidak terkena 'MySQL server has gone away'
            # atau kehabisan slot max_user_connections MariaDB
            'CONN_MAX_AGE': env.int('DB_CONN_MAX_AGE', default=0 if not DEBUG else 60),
            'CONN_HEALTH_CHECKS': True,
            'OPTIONS': {
                'charset': 'utf8mb4',
                'connect_timeout': env.int('DB_CONNECT_TIMEOUT', default=10),
                'init_command': "SET sql_mode='STRICT_TRANS_TABLES'",
            },
        }
    }

_CACHE_BACKEND = env('CACHE_BACKEND', default='locmem').strip().lower()
if _CACHE_BACKEND == 'db':
    CACHES = {
        'default': {
            'BACKEND': 'django.core.cache.backends.db.DatabaseCache',
            'LOCATION': 'sadewa_cache_table',
        }
    }
else:
    CACHES = {
        'default': {
            'BACKEND': 'django.core.cache.backends.locmem.LocMemCache',
            'LOCATION': 'sadewa-fast-cache',
        }
    }

# Custom User Model (Sesuai PRD Bab 17.1 dan Bab 18)
AUTH_USER_MODEL = 'accounts.User'

# Password validation
AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator',
        'OPTIONS': {'min_length': 6},
    },
]

# Internationalization & Localization (Sesuai PRD Bab 15 & 23)
LANGUAGE_CODE = 'id'
TIME_ZONE = 'Asia/Jakarta'
USE_I18N = True
USE_TZ = True

# Static files (CSS, JavaScript, Images)
STATIC_URL = '/static/'
STATICFILES_DIRS = [BASE_DIR / 'static']
STATIC_ROOT = Path(env('STATIC_ROOT', default=str(BASE_DIR / 'staticfiles')))

if _HAS_WHITENOISE:
    WHITENOISE_MAX_AGE = 31536000
    STORAGES = {
        'default': {
            'BACKEND': 'django.core.files.storage.FileSystemStorage',
        },
        'staticfiles': {
            'BACKEND': 'whitenoise.storage.CompressedStaticFilesStorage',
        },
    }

# Media files (Uploads: Bukti presensi, foto kerusakan, QRIS, foto menu, dll.)
MEDIA_URL = '/media/'
MEDIA_ROOT = Path(env('MEDIA_ROOT', default=str(BASE_DIR / 'media')))

# Batas maksimal field form POST (Mendukung matriks RBAC penuh: 72 item x 9 role x 4 aksi = ~2.600 field)
DATA_UPLOAD_MAX_NUMBER_FIELDS = 10000

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# Django REST Framework
REST_FRAMEWORK = {
    'DEFAULT_PERMISSION_CLASSES': [
        'rest_framework.permissions.IsAuthenticated',
    ],
    'DEFAULT_AUTHENTICATION_CLASSES': [
        'rest_framework.authentication.SessionAuthentication',
        'rest_framework.authentication.BasicAuthentication',
    ],
}

# Login URLs
LOGIN_URL = '/login/'
LOGIN_REDIRECT_URL = '/'
LOGOUT_REDIRECT_URL = '/login/'

# Integrasi WhatsApp (Fonnte)
FONNTE_TOKEN = env('FONNTE_TOKEN', default='')
OPERATOR_WA = env('OPERATOR_WA', default='')

# Auto-backup di dalam proses web (Default: True saat lokal DEBUG=True, False di cPanel/production)
# Di cPanel, jadwalkan backup_database.py melalui menu Cron Jobs agar web worker tetap stabil.
ENABLE_IN_PROCESS_AUTO_BACKUP = env.bool('ENABLE_IN_PROCESS_AUTO_BACKUP', default=DEBUG)

# Logging Error Production agar kendala di cPanel mudah dilacak (logs/django_error.log)
_LOG_DIR = BASE_DIR / 'logs'
try:
    _LOG_DIR.mkdir(parents=True, exist_ok=True)
    LOGGING = {
        'version': 1,
        'disable_existing_loggers': False,
        'formatters': {
            'standard': {
                'format': '[{asctime}] {levelname} {name}: {message}',
                'style': '{',
            },
        },
        'handlers': {
            'error_file': {
                'level': 'ERROR',
                'class': 'logging.handlers.RotatingFileHandler',
                'filename': str(_LOG_DIR / 'django_error.log'),
                'maxBytes': 2 * 1024 * 1024,
                'backupCount': 3,
                'formatter': 'standard',
                'encoding': 'utf-8',
            },
        },
        'loggers': {
            'django.request': {
                'handlers': ['error_file'],
                'level': 'ERROR',
                'propagate': True,
            },
        },
    }
except Exception:
    pass
