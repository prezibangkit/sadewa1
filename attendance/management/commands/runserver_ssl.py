"""
Command Django runserver_ssl: Menjalankan development server SADEWA dengan HTTPS (SSL).
Sangat berguna untuk pengujian fitur kamera (WebRTC) dan Geolocation GPS di PC/Laptop
pada jaringan lokal (LAN) agar browser (Chrome/Edge/Safari) langsung mengenali konteks Secure Context (HTTPS).
"""

import os
import ssl
import sys
import datetime
import ipaddress
import socket
from django.core.management.commands.runserver import Command as RunserverCommand
from django.core.servers.basehttp import WSGIServer
from django.conf import settings


def get_or_create_dev_ssl_cert(cert_dir=None):
    """
    Menghasilkan self-signed certificate SSL untuk pengembangan lokal jika belum ada.
    """
    if cert_dir is None:
        cert_dir = os.path.join(settings.BASE_DIR, 'ssl')
    os.makedirs(cert_dir, exist_ok=True)

    cert_path = os.path.join(cert_dir, 'dev_cert.pem')
    key_path = os.path.join(cert_dir, 'dev_key.pem')

    if os.path.exists(cert_path) and os.path.exists(key_path):
        return cert_path, key_path

    try:
        from cryptography import x509
        from cryptography.x509.oid import NameOID
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa

        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        subject = issuer = x509.Name([
            x509.NameAttribute(NameOID.COMMON_NAME, u'SADEWA Dev HTTPS Server'),
        ])

        san_entries = [
            x509.DNSName(u'localhost'),
            x509.IPAddress(ipaddress.IPv4Address('127.0.0.1')),
        ]
        try:
            hostname = socket.gethostname()
            local_ip = socket.gethostbyname(hostname)
            if local_ip and local_ip != '127.0.0.1':
                san_entries.append(x509.IPAddress(ipaddress.IPv4Address(local_ip)))
        except Exception:
            pass

        cert = x509.CertificateBuilder().subject_name(
            subject
        ).issuer_name(
            issuer
        ).public_key(
            key.public_key()
        ).serial_number(
            x509.random_serial_number()
        ).not_valid_before(
            datetime.datetime.now(datetime.timezone.utc)
        ).not_valid_after(
            datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=730)
        ).add_extension(
            x509.SubjectAlternativeName(san_entries),
            critical=False,
        ).sign(key, hashes.SHA256())

        with open(cert_path, 'wb') as f:
            f.write(cert.public_bytes(serialization.Encoding.PEM))
        with open(key_path, 'wb') as f:
            f.write(key.private_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PrivateFormat.TraditionalOpenSSL,
                encryption_algorithm=serialization.NoEncryption()
            ))
        return cert_path, key_path
    except Exception as e:
        sys.stderr.write(f"Gagal generate SSL certificate otomatis: {e}\n")
        raise


class SSLWSGIServer(WSGIServer):
    ssl_context = None

    def server_bind(self):
        super().server_bind()
        if self.ssl_context:
            self.socket = self.ssl_context.wrap_socket(self.socket, server_side=True)


class Command(RunserverCommand):
    help = "Menjalankan Django development server dengan HTTPS (SSL) untuk mengaktifkan akses kamera/GPS di browser."
    protocol = "https"
    default_port = "8000"

    def inner_run(self, *args, **options):
        cert_path, key_path = get_or_create_dev_ssl_cert()
        ssl_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ssl_ctx.load_cert_chain(certfile=cert_path, keyfile=key_path)

        class CustomSSLWSGIServer(SSLWSGIServer):
            ssl_context = ssl_ctx

        self.server_cls = CustomSSLWSGIServer
        self.stdout.write(self.style.SUCCESS(
            f"\n=== SADEWA SSL (HTTPS) DEVELOPMENT SERVER ===\n"
            f"Sertifikat SSL: {cert_path}\n"
            f"Kamera (WebRTC) & GPS otomatis diizinkan oleh browser pada HTTPS.\n"
            f"Buka: https://{self.addr}:{self.port}/\n"
        ))
        super().inner_run(*args, **options)
