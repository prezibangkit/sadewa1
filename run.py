import os
from waitress import serve
from sadewa.wsgi import application  # Ganti 'sadewa' dengan nama folder project Anda

if __name__ == '__main__':
    os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'sadewa.settings')
    print("Starting Django production server with Waitress on http://0.0.0.0:8000")
    # host='0.0.0.0' agar bisa diakses dari komputer lain dalam satu jaringan lokal
    serve(application, host='0.0.0.0', port=8000)