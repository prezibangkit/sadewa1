import requests
from django.conf import settings
from .models import NotificationLog


def send_whatsapp_notification(phone_number, message, booking_code=''):
    """
    Mengirim pesan notifikasi WhatsApp via Fonnte API (Aturan B5).
    """
    token = getattr(settings, 'FONNTE_TOKEN', '')
    if not token or not phone_number:
        # Catat log simulasi jika token belum diisi di environment
        NotificationLog.objects.create(
            target_wa=phone_number or 'KOSONG',
            message=message,
            status='Skipped (Token Empty)',
            response_payload='FONNTE_TOKEN is not configured.',
            booking_code=booking_code
        )
        return False

    url = 'https://api.fonnte.com/send'
    headers = {'Authorization': token}
    payload = {
        'target': phone_number,
        'message': message,
    }

    try:
        response = requests.post(url, headers=headers, data=payload, timeout=10)
        status = 'Sent' if response.status_code == 200 else f'Failed ({response.status_code})'
        NotificationLog.objects.create(
            target_wa=phone_number,
            message=message,
            status=status,
            response_payload=response.text[:1000],
            booking_code=booking_code
        )
        return response.status_code == 200
    except Exception as e:
        NotificationLog.objects.create(
            target_wa=phone_number,
            message=message,
            status='Error',
            response_payload=str(e),
            booking_code=booking_code
        )
        return False
