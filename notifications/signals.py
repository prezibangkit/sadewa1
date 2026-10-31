from django.db.models.signals import post_save
from django.dispatch import receiver

from bookings.models import BookingRequest, TOAssignment
from food.models import PaidFoodOrder
from maintenance.models import DamageReport

from .services import (
    create_booking_notification,
    create_to_quota_notification,
    create_food_order_notification,
    create_damage_report_notification,
)


@receiver(post_save, sender=BookingRequest)
def on_booking_created(sender, instance, created, **kwargs):
    """
    Otomatis membuat notifikasi lonceng dan mengirim WhatsApp saat ada pemesanan kamar baru masuk.
    """
    if created:
        try:
            create_booking_notification(instance)
        except Exception:
            # Cegah kegagalan transaksi utama jika terjadi masalah pengiriman
            pass


@receiver(post_save, sender=PaidFoodOrder)
def on_food_order_created(sender, instance, created, **kwargs):
    """
    Otomatis membuat notifikasi lonceng dan mengirim WhatsApp saat ada pesanan makanan baru masuk.
    """
    if created:
        try:
            create_food_order_notification(instance)
        except Exception:
            pass


@receiver(post_save, sender=DamageReport)
def on_damage_report_created(sender, instance, created, **kwargs):
    """
    Otomatis membuat notifikasi lonceng dan mengirim WhatsApp saat ada laporan kerusakan fasilitas masuk.
    """
    if created:
        try:
            create_damage_report_notification(instance)
        except Exception:
            pass


@receiver(post_save, sender=TOAssignment)
def on_to_quota_created(sender, instance, created, **kwargs):
    """
    Otomatis membuat notifikasi lonceng dan mengirim WhatsApp saat ada Request Kuota Kamar
    atau Penambahan Kuota (Tambah Kuota) dari Training Officer (TO).
    """
    if created:
        try:
            # Periksa apakah ini penambahan kuota untuk diklat & periode yang sama
            is_same_period_exists = TOAssignment.objects.filter(
                training_name__iexact=instance.training_name,
                check_in=instance.check_in,
                check_out=instance.check_out,
            ).exclude(pk=instance.pk).exists()

            is_note_additional = any(
                kw in (instance.note or '').lower()
                for kw in ['tambah kuota', 'penambahan kuota', 'tambahan kuota']
            )

            is_additional = is_same_period_exists or is_note_additional
            create_to_quota_notification(instance, is_additional=is_additional)
        except Exception:
            pass
