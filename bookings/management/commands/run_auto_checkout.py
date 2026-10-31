from django.core.management.base import BaseCommand
from bookings.services import process_auto_checkin_checkout


class Command(BaseCommand):
    help = "Menjalankan evaluasi dan sinkronisasi otomatis Check-In dan Check-Out kamar asrama berdasarkan jam operasional"

    def handle(self, *args, **options):
        self.stdout.write("Memulai sinkronisasi otomatis Check-In dan Check-Out...")
        result = process_auto_checkin_checkout()
        self.stdout.write(
            self.style.SUCCESS(
                f"Selesai: {result['checkout_count']} tamu otomatis di-checkout, "
                f"{result['checkin_count']} tamu otomatis di-checkin."
            )
        )
