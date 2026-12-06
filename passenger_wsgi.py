"""
WSGI entry point untuk Cloud Hosting cPanel (Phusion Passenger / Setup Python App).

Pengaturan di menu Setup Python App cPanel:
- Application startup file : passenger_wsgi.py
- Application Entry point  : application
"""

import os
import sys

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'sadewa.settings')

from sadewa.wsgi import application  # noqa: E402, F401
