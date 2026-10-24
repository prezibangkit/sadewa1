from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework import status
from django.shortcuts import render, get_object_or_404
from django.contrib.auth.decorators import login_required
import re
from .models import Building, Room, Bed, RoomHold, RoomHistory
from display.models import ChangeStamp, DashboardColumnConfig


class RoomOccupancySummaryAPIView(APIView):
    """
    Mengembalikan data ringkasan okupansi per gedung untuk Dashboard dan Display (F-DK-1, F-DK-2).
    """
    permission_classes = [AllowAny]

    def get(self, request):
        include_hidden = request.query_params.get('include_hidden', 'false').lower() == 'true'
        
        buildings_qs = Building.objects.all()
        if not include_hidden:
            buildings_qs = buildings_qs.filter(visible=True)

        col_config = DashboardColumnConfig.objects.first()
        columns = col_config.columns if col_config else {}

        summary_rows = []
        total_kamar = 0
        total_terisi = 0
        total_tersedia = 0
        total_hold = 0
        total_rusak = 0
        total_bed = 0
        total_bed_terisi = 0

        for b in buildings_qs:
            b_rooms = b.rooms.all()
            b_beds = Bed.objects.filter(room__building=b)

            kamar_count = b_rooms.count()
            terisi_count = b_rooms.filter(status=Room.STATUS_TERISI).count()
            tersedia_count = b_rooms.filter(status=Room.STATUS_TERSEDIA).count()
            hold_count = b_rooms.filter(status=Room.STATUS_HOLD).count()
            rusak_count = b_rooms.filter(status=Room.STATUS_RUSAK).count()

            bed_count = b_beds.count()
            bed_terisi_count = b_beds.filter(is_occupied=True).count()

            occ_pct = round((bed_terisi_count / bed_count * 100), 1) if bed_count > 0 else 0

            total_kamar += kamar_count
            total_terisi += terisi_count
            total_tersedia += tersedia_count
            total_hold += hold_count
            total_rusak += rusak_count
            total_bed += bed_count
            total_bed_terisi += bed_terisi_count

            summary_rows.append({
                'id': b.id,
                'gedung': b.name,
                'jenis': b.room_type,
                'kamar': kamar_count,
                'terisi': terisi_count,
                'tersedia': tersedia_count,
                'hold': hold_count,
                'rusak': rusak_count,
                'bed': bed_count,
                'bed_terisi': bed_terisi_count,
                'okupansi': occ_pct,
                'visibilitas': b.visible,
            })

        overall_occ_pct = round((total_bed_terisi / total_bed * 100), 1) if total_bed > 0 else 0

        return Response({
            'totals': {
                'total_kamar': total_kamar,
                'tersedia': total_tersedia,
                'terisi': total_terisi,
                'hold': total_hold,
                'rusak': total_rusak,
                'total_bed': total_bed,
                'total_bed_terisi': total_bed_terisi,
                'okupansi_pct': overall_occ_pct,
            },
            'columns': columns,
            'buildings': summary_rows,
        })


class BuildingVisibilityAPIView(APIView):
    """
    Mengubah status visibilitas gedung (F-DK-2, B8). Hanya Admin yang diizinkan.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        if not (request.user.is_superuser or request.user.role == 'Admin'):
            return Response({'error': 'Hanya Admin yang dapat mengatur visibilitas gedung.'}, status=status.HTTP_403_FORBIDDEN)

        building = get_object_or_404(Building, pk=pk)
        new_val = request.data.get('visible')
        if new_val is not None:
            building.visible = bool(new_val)
        else:
            building.visible = not building.visible
        building.save()

        # Menaikkan versi sinkronisasi
        ChangeStamp.bump('sync')
        ChangeStamp.bump('analytics')

        return Response({
            'message': f"Visibilitas gedung '{building.name}' diperbarui.",
            'building': building.name,
            'visible': building.visible,
        })


class RoomStatusFastUpdateAPIView(APIView):
    """
    Perubahan cepat status kamar (tersedia, terisi, rusak, hold) (F-DK-4).
    """
    permission_classes = [IsAuthenticated]

    def patch(self, request, pk):
        room = get_object_or_404(Room, pk=pk)
        new_status = request.data.get('status')
        occupant_name = request.data.get('occupant_name', '')

        if new_status and new_status in dict(Room.STATUS_CHOICES):
            old_status = room.status
            room.status = new_status
            if occupant_name:
                room.occupant_summary = occupant_name
            room.save()

            # Catat ke Riwayat Kamar
            RoomHistory.objects.create(
                room=room,
                occupant_name=occupant_name or room.occupant_summary or 'Sistem',
                action=f"Ubah Status Cepat: {old_status} -> {new_status}",
                by_user=request.user
            )

            ChangeStamp.bump('sync')
            return Response({'message': f"Status kamar {room.key} diubah menjadi {new_status}."})

        return Response({'error': 'Status kamar tidak valid.'}, status=status.HTTP_400_BAD_REQUEST)


class RoomCreateAPIView(APIView):
    """
    Menambahkan kamar baru ke gedung dari menu Mapping Room.
    Mendukung input satu nomor kamar (misal "101") atau banyak sekaligus (misal "101, 102, 103").
    Hanya Admin yang diizinkan.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request):
        if not (request.user.is_superuser or request.user.role == 'Admin'):
            return Response({'error': 'Akses ditolak: Hanya Admin yang dapat menambah kamar.'}, status=status.HTTP_403_FORBIDDEN)

        building_id = request.data.get('building_id')
        raw_number = str(request.data.get('number', '')).strip()
        single_bed_only = bool(request.data.get('single_bed_only', False))
        try:
            bed_count = int(request.data.get('bed_count', 1 if single_bed_only else 2))
        except (ValueError, TypeError):
            bed_count = 1 if single_bed_only else 2

        if not building_id or not raw_number:
            return Response({'error': 'Gedung dan nomor kamar wajib diisi.'}, status=status.HTTP_400_BAD_REQUEST)

        building = get_object_or_404(Building, pk=building_id)

        # Pisahkan nomor kamar berdasarkan koma, titik koma, spasi, atau baris baru
        number_list = [n.strip() for n in re.split(r'[,;\n]+', raw_number) if n.strip()]
        if not number_list:
            return Response({'error': 'Format nomor kamar tidak valid.'}, status=status.HTTP_400_BAD_REQUEST)

        created_rooms = []
        skipped_rooms = []

        for num in number_list:
            room_key = f"{building.name}-{num}"
            if Room.objects.filter(key=room_key).exists():
                skipped_rooms.append(room_key)
                continue

            is_single = single_bed_only or (room_key == 'Arjuna-102')
            current_bed_count = 1 if is_single else max(1, bed_count)

            room = Room.objects.create(
                building=building,
                number=num,
                key=room_key,
                single_bed_only=is_single,
                bed_count=current_bed_count,
                status=Room.STATUS_TERSEDIA
            )

            # Buat bed awal secara otomatis
            if is_single:
                Bed.objects.create(room=room, code='A')
            else:
                for i in range(current_bed_count):
                    code = chr(ord('A') + i) if i < 26 else f"Bed-{i+1}"
                    Bed.objects.create(room=room, code=code)

            room.bed_count = room.beds.count()
            room.save()

            # Catat Riwayat Kamar
            RoomHistory.objects.create(
                room=room,
                occupant_name='Sistem',
                action=f"Kamar Baru Dibuat ({room.bed_count} Bed)",
                by_user=request.user
            )
            created_rooms.append(room.key)

        if not created_rooms:
            return Response({
                'error': f"Semua nomor kamar yang dimasukkan sudah ada: {', '.join(skipped_rooms)}."
            }, status=status.HTTP_400_BAD_REQUEST)

        ChangeStamp.bump('sync')
        ChangeStamp.bump('analytics')

        msg = f"Berhasil menambahkan {len(created_rooms)} kamar: {', '.join(created_rooms)}."
        if skipped_rooms:
            msg += f" (Dilewati karena sudah ada: {', '.join(skipped_rooms)})"

        return Response({
            'message': msg,
            'created_count': len(created_rooms),
            'created_rooms': created_rooms,
            'skipped_rooms': skipped_rooms,
        })


class RoomDeleteAPIView(APIView):
    """
    Menghapus kamar dari menu Mapping Room.
    Hanya Admin yang diizinkan. Memeriksa ketiadaan tamu aktif dan reservasi aktif sebelum menghapus.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        return self.delete(request, pk)

    def delete(self, request, pk):
        if not (request.user.is_superuser or request.user.role == 'Admin'):
            return Response({'error': 'Akses ditolak: Hanya Admin yang dapat menghapus kamar.'}, status=status.HTTP_403_FORBIDDEN)

        room = get_object_or_404(Room, pk=pk)
        room_key = room.key

        # 1. Cek apakah kamar sedang terisi penghuni
        if room.status == Room.STATUS_TERISI or room.beds.filter(is_occupied=True).exists():
            return Response({
                'error': f"Kamar {room_key} sedang terisi penghuni. Lakukan checkout terlebih dahulu sebelum menghapus."
            }, status=status.HTTP_400_BAD_REQUEST)

        # 2. Cek reservasi aktif
        from bookings.models import Reservation
        has_active_rsv = Reservation.objects.filter(
            room=room,
            status__in=['Menunggu', 'Sudah Dikonfirmasi']
        ).exists()
        if has_active_rsv:
            return Response({
                'error': f"Kamar {room_key} memiliki jadwal reservasi aktif. Batalkan atau selesaikan reservasi terlebih dahulu."
            }, status=status.HTTP_400_BAD_REQUEST)

        # Hapus kamar beserta beds & data relasi cascade
        room.delete()

        ChangeStamp.bump('sync')
        ChangeStamp.bump('analytics')

        return Response({
            'message': f"Kamar {room_key} berhasil dihapus dari sistem."
        })


class BedCreateAPIView(APIView):
    """
    Menambahkan bed ke kamar yang sudah ada dari menu Mapping Room.
    Hanya Admin yang diizinkan.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request, room_id):
        if not (request.user.is_superuser or request.user.role == 'Admin'):
            return Response({'error': 'Akses ditolak: Hanya Admin yang dapat menambah bed.'}, status=status.HTTP_403_FORBIDDEN)

        room = get_object_or_404(Room, pk=room_id)

        # Aturan B2: Kamar single bed only tidak boleh ditambah bed
        if room.single_bed_only:
            return Response({'error': f"Kamar {room.key} disetel sebagai Single Bed Only. Tidak dapat menambah bed lagi."}, status=status.HTTP_400_BAD_REQUEST)

        custom_code = str(request.data.get('code', '')).strip().upper()
        if custom_code:
            code = custom_code
        else:
            # Generate next letter: A, B, C, ...
            existing_codes = set(room.beds.values_list('code', flat=True))
            code = 'A'
            for char_code in range(ord('A'), ord('Z') + 1):
                candidate = chr(char_code)
                if candidate not in existing_codes:
                    code = candidate
                    break

        if Bed.objects.filter(room=room, code=code).exists():
            return Response({'error': f"Bed {code} sudah ada di kamar {room.key}."}, status=status.HTTP_400_BAD_REQUEST)

        if room.single_bed_only and code == 'B':
            return Response({'error': "Bed B tidak diizinkan pada kamar Single Bed Only."}, status=status.HTTP_400_BAD_REQUEST)

        bed = Bed.objects.create(room=room, code=code)

        # Update bed_count di Room
        room.bed_count = room.beds.count()
        room.save()

        # Catat Riwayat Kamar
        RoomHistory.objects.create(
            room=room,
            bed=bed,
            occupant_name='Sistem',
            action=f"Penambahan Bed {bed.code}",
            by_user=request.user
        )

        ChangeStamp.bump('sync')
        ChangeStamp.bump('analytics')

        return Response({
            'message': f"Bed {bed.code} berhasil ditambahkan ke kamar {room.key}.",
            'bed_id': bed.id,
            'bed_code': bed.code,
            'total_beds': room.bed_count,
        })


@login_required
def dashboard_view(request):
    """
    Halaman Dashboard Utama (Okupansi per Gedung, Kartu Status).
    """
    return render(request, 'rooms/dashboard.html')


@login_required
def room_mapping_view(request):
    """
    Halaman Mapping Kamar & Detail Penghuni.
    """
    buildings = Building.objects.prefetch_related('rooms', 'rooms__beds').all()
    all_buildings = Building.objects.all().order_by('order', 'name')
    is_admin = request.user.is_superuser or request.user.role == 'Admin'
    return render(request, 'rooms/mapping.html', {
        'buildings': buildings,
        'all_buildings': all_buildings,
        'is_admin': is_admin,
    })


@login_required
def room_history_view(request):
    """
    Halaman Riwayat Kamar (Log Check-In/Check-Out).
    """
    histories = RoomHistory.objects.select_related('room', 'bed', 'by_user').all()[:100]
    return render(request, 'rooms/history.html', {'histories': histories})
