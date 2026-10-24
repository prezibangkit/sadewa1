from django.core.management.base import BaseCommand
from accounts.models import User
from rooms.models import Building, Room, Bed
from billing.models import RoomTariff
from analytics.models import AnalyticsSetting
from display.models import DisplayConfig, DashboardColumnConfig, ChangeStamp


class Command(BaseCommand):
    help = 'Menginisialisasi data dasar SADEWA BP3 Curug sesuai spesifikasi PRD'

    def handle(self, *args, **options):
        self.stdout.write("Menginisialisasi data awal SADEWA...")

        # 1. Buat Pengguna Utama
        admin_user, created = User.objects.get_or_create(
            username='admin',
            defaults={
                'full_name': 'Administrator Utama',
                'role': User.ADMIN,
                'status': User.STATUS_ACTIVE,
                'is_staff': True,
                'is_superuser': True,
            }
        )
        if created:
            admin_user.set_password('admin123')
            admin_user.save()
            self.stdout.write(self.style.SUCCESS("Akun Admin berhasil dibuat: admin / admin123"))

        petugas_user, created = User.objects.get_or_create(
            username='petugas',
            defaults={
                'full_name': 'Petugas Jaga Asrama',
                'role': User.PETUGAS,
                'status': User.STATUS_ACTIVE,
            }
        )
        if created:
            petugas_user.set_password('petugas123')
            petugas_user.save()
            self.stdout.write(self.style.SUCCESS("Akun Petugas berhasil dibuat: petugas / petugas123"))

        # 2. Gedung Sesuai PRD F-DK-3 & Aturan B1
        buildings_data = [
            ('Gatotkaca', Building.TYPE_STANDARD, 1),
            ('Arjuna', Building.TYPE_EXECUTIVE, 2),
            ('Kresna', Building.TYPE_EXECUTIVE, 3),
            ('Janoko', Building.TYPE_EXECUTIVE, 4),
            ('Abimanyu', Building.TYPE_EXECUTIVE, 5),
            ('Tetuko', Building.TYPE_STANDARD, 6),
        ]

        building_objs = {}
        for name, rtype, order in buildings_data:
            b, _ = Building.objects.get_or_create(
                name=name,
                defaults={'room_type': rtype, 'order': order, 'visible': True}
            )
            building_objs[name] = b

        self.stdout.write(self.style.SUCCESS(f"{len(building_objs)} Gedung berhasil diinisialisasi."))

        # 3. Kamar & Bed (Termasuk Aturan B2: Arjuna-102 Single Bed Only)
        for b_name, b_obj in building_objs.items():
            for num in ['101', '102', '103', '104', '201', '202']:
                room_key = f"{b_name}-{num}"
                is_single = (room_key == 'Arjuna-102')  # Aturan B2

                room, r_created = Room.objects.get_or_create(
                    key=room_key,
                    defaults={
                        'building': b_obj,
                        'number': num,
                        'bed_count': 1 if is_single else 2,
                        'single_bed_only': is_single,
                        'status': Room.STATUS_TERSEDIA
                    }
                )

                # Bed A
                Bed.objects.get_or_create(room=room, code='A')
                # Bed B (Hanya jika bukan single bed only)
                if not is_single:
                    Bed.objects.get_or_create(room=room, code='B')

        self.stdout.write(self.style.SUCCESS("Daftar Kamar dan Bed berhasil dibuat."))

        # 4. Tarif Sewa Bawaan (Aturan B9)
        RoomTariff.objects.get_or_create(
            is_active=True,
            defaults={
                'executive': 350000,
                'standard': 250000,
                'extra_bed': 100000,
            }
        )

        # 5. Pengaturan Diagram Analytics (Aturan B15)
        AnalyticsSetting.objects.get_or_create(
            id=1,
            defaults={
                'target_occupancy': 80,
                'target_revenue': 25000000,
                'trend_range': 6,
            }
        )

        # 6. Konfigurasi Display & Kolom
        DisplayConfig.objects.get_or_create(scope='global')
        DashboardColumnConfig.objects.get_or_create(id=1)

        # 7. Inisialisasi ChangeStamps
        for comp in ['sync', 'config', 'columns', 'analytics', 'menu', 'today', 'poll', 'paid', 'dok', 'fas']:
            ChangeStamp.objects.get_or_create(component=comp, defaults={'version': 1})

        self.stdout.write(self.style.SUCCESS("Inisialisasi sistem SADEWA SELESAI."))
