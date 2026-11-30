from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework import status
from django.shortcuts import render, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import ProtectedError, Count
from django.utils import timezone
import re
from .models import Building, Room, Bed, RoomHold, RoomHistory
from display.models import ChangeStamp, DashboardColumnConfig
from access.permissions import can_do, get_request_permission_cache


class RoomOccupancySummaryAPIView(APIView):
    """
    Mengembalikan data ringkasan okupansi per gedung untuk Dashboard dan Display (F-DK-1, F-DK-2).
    """
    permission_classes = [AllowAny]

    def get(self, request):
        try:
            from bookings.services import process_auto_checkin_checkout
            process_auto_checkin_checkout(force=True)
        except Exception:
            pass

        is_admin = request.user.is_authenticated and (
            request.user.is_superuser or str(getattr(request.user, 'role', '')).lower() == 'admin'
        )
        include_hidden_param = request.query_params.get('include_hidden', '').strip().lower()
        show_hidden = (include_hidden_param == 'true') and is_admin

        all_asrama_buildings = list(Building.objects.filter(is_asrama=True).order_by('order', 'name'))

        col_config = DashboardColumnConfig.objects.first()
        columns = col_config.columns if col_config else {}

        # Agregasi jumlah kamar per gedung & status dalam 1 query
        room_counts_by_bldg = {}
        for row in Room.objects.filter(building__is_asrama=True).values('building_id', 'status').annotate(cnt=Count('id')):
            b_id = row['building_id']
            st = row['status']
            cnt = row['cnt']
            b_map = room_counts_by_bldg.setdefault(b_id, {'total': 0})
            b_map['total'] += cnt
            b_map[st] = b_map.get(st, 0) + cnt

        # Agregasi jumlah bed per gedung & keterisian dalam 1 query
        bed_counts_by_bldg = {}
        for row in Bed.objects.filter(room__building__is_asrama=True).values('room__building_id', 'is_occupied').annotate(cnt=Count('id')):
            b_id = row['room__building_id']
            occ = row['is_occupied']
            cnt = row['cnt']
            b_map = bed_counts_by_bldg.setdefault(b_id, {'total': 0, 'occupied': 0})
            b_map['total'] += cnt
            if occ:
                b_map['occupied'] += cnt

        summary_rows = []
        total_kamar = 0
        total_terisi = 0
        total_tersedia = 0
        total_hold = 0
        total_rusak = 0
        total_bed = 0
        total_bed_terisi = 0

        for b in all_asrama_buildings:
            r_stats = room_counts_by_bldg.get(b.id, {})
            b_stats = bed_counts_by_bldg.get(b.id, {})

            kamar_count = r_stats.get('total', 0)
            terisi_count = r_stats.get(Room.STATUS_TERISI, 0)
            tersedia_count = r_stats.get(Room.STATUS_TERSEDIA, 0)
            hold_count = r_stats.get(Room.STATUS_HOLD, 0)
            rusak_count = r_stats.get(Room.STATUS_RUSAK, 0)

            bed_count = b_stats.get('total', 0)
            bed_terisi_count = b_stats.get('occupied', 0)

            # Hitung statistik ringkasan kartu HANYA dari gedung asrama yang aktif (visible=True, is_asrama=True)
            if b.visible:
                total_kamar += kamar_count
                total_terisi += terisi_count
                total_tersedia += tersedia_count
                total_hold += hold_count
                total_rusak += rusak_count
                total_bed += bed_count
                total_bed_terisi += bed_terisi_count

            if not show_hidden and not b.visible:
                continue

            occ_pct = round((bed_terisi_count / bed_count * 100), 1) if bed_count > 0 else 0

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
            'is_admin': is_admin,
        })


class BuildingVisibilityAPIView(APIView):
    """
    Mengubah status visibilitas gedung (F-DK-2, B8). Hanya Admin yang diizinkan.
    Gedung yang di-hide otomatis tidak muncul di menu/submenu lain.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        is_admin = request.user.is_superuser or str(getattr(request.user, 'role', '')).lower() == 'admin'
        if not is_admin:
            return Response({'error': 'Akses ditolak: Hanya Admin yang dapat mengatur visibilitas gedung.'}, status=status.HTTP_403_FORBIDDEN)

        building = get_object_or_404(Building, pk=pk)
        new_val = request.data.get('visible')
        if new_val is not None:
            building.visible = bool(new_val)
        else:
            building.visible = not building.visible
        building.save()

        # Menaikkan versi sinkronisasi agar Display TV dan klien lain langsung update
        ChangeStamp.bump('sync')
        ChangeStamp.bump('analytics')

        action_label = "DITAMPILKAN" if building.visible else "DISEMBUNYIKAN dari semua menu"
        return Response({
            'message': f"Gedung '{building.name}' sekarang {action_label}.",
            'building': building.name,
            'visible': building.visible,
        })


class RoomStatusFastUpdateAPIView(APIView):
    """
    Perubahan cepat status kamar (tersedia, terisi, rusak, hold) (F-DK-4).
    Otomatis menyinkronkan status bed di dalamnya.
    """
    permission_classes = [IsAuthenticated]

    def patch(self, request, pk):
        room = get_object_or_404(Room, pk=pk)
        new_status = request.data.get('status')
        occupant_name = request.data.get('occupant_name', '')

        if new_status and new_status in dict(Room.STATUS_CHOICES):
            old_status = room.status
            room.status = new_status

            if new_status == Room.STATUS_TERISI:
                occ = occupant_name.strip() if occupant_name else f"Tamu {room.number}"
                room.occupant_summary = occ
                empty_bed = room.beds.filter(is_occupied=False).first() or room.beds.first()
                if empty_bed and not room.beds.filter(is_occupied=True).exists():
                    empty_bed.is_occupied = True
                    empty_bed.current_occupant = occ
                    empty_bed.save()
            elif new_status == Room.STATUS_TERSEDIA:
                room.occupant_summary = ''
                room.beds.update(is_occupied=False, current_occupant='')
                try:
                    from bookings.models import Reservation, BedNight, ActualCheckout
                    for rsv in Reservation.objects.filter(room=room, status='Sudah Dikonfirmasi').select_related('bed'):
                        if rsv.bed:
                            ActualCheckout.objects.create(
                                reservation=rsv,
                                room=room,
                                bed=rsv.bed,
                                guest_name=rsv.guest_name,
                                check_in=rsv.check_in,
                                scheduled_checkout=rsv.check_out,
                                source='Mapping_Room',
                                checked_out_by=request.user if request.user.is_authenticated else None,
                                note='Kamar diubah menjadi Tersedia dari Mapping Room',
                            )
                        rsv.status = 'Selesai'
                        rsv.save()
                        BedNight.objects.filter(reservation=rsv).delete()
                except Exception:
                    pass
            elif occupant_name:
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
            ChangeStamp.bump('analytics')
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
        if not (request.user.is_superuser or str(request.user.role).lower() in ['admin', 'petugas'] or can_do(request.user, 'room_management', 'add')):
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

        building = get_object_or_404(Building, pk=building_id, is_asrama=True)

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

            if is_single:
                Bed.objects.create(room=room, code='A')
            else:
                for i in range(current_bed_count):
                    code = chr(ord('A') + i) if i < 26 else f"Bed-{i+1}"
                    Bed.objects.create(room=room, code=code)

            room.bed_count = room.beds.count()
            room.save()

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


class BuildingDeleteAPIView(APIView):
    """
    Menghapus gedung dari menu Mapping Room.
    Hanya Admin yang diizinkan. Memeriksa ketiadaan tamu aktif dan reservasi aktif sebelum menghapus.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        return self.delete(request, pk)

    def delete(self, request, pk):
        if not (request.user.is_superuser or str(getattr(request.user, 'role', '')).lower() in ['admin', 'petugas'] or can_do(request.user, 'room_management', 'delete')):
            return Response({'error': 'Akses ditolak: Hanya Admin yang dapat menghapus gedung.'}, status=status.HTTP_403_FORBIDDEN)

        building = get_object_or_404(Building.objects.prefetch_related('rooms', 'rooms__beds'), pk=pk)
        building_name = building.name

        # Cek apakah ada kamar atau bed yang sedang terisi penghuni
        has_occupied_rooms = building.rooms.filter(status=Room.STATUS_TERISI).exists()
        has_occupied_beds = Bed.objects.filter(room__building=building, is_occupied=True).exists()

        if has_occupied_rooms or has_occupied_beds:
            return Response({
                'error': f"Gedung '{building_name}' tidak dapat dihapus karena masih ada kamar/bed yang terisi penghuni. Lakukan checkout terlebih dahulu."
            }, status=status.HTTP_400_BAD_REQUEST)

        from bookings.models import Reservation
        has_active_rsv = Reservation.objects.filter(
            room__building=building,
            status__in=['Menunggu', 'Sudah Dikonfirmasi']
        ).exists()
        if has_active_rsv:
            return Response({
                'error': f"Gedung '{building_name}' memiliki kamar/bed dengan jadwal reservasi aktif. Batalkan atau selesaikan reservasi terlebih dahulu."
            }, status=status.HTTP_400_BAD_REQUEST)

        try:
            with transaction.atomic():
                building.delete()
        except ProtectedError:
            return Response({
                'error': f"Gedung '{building_name}' tidak dapat dihapus karena kamar/bed di dalamnya terikat dengan riwayat data checkout/reservasi berelasi perlindungan."
            }, status=status.HTTP_400_BAD_REQUEST)

        ChangeStamp.bump('sync')
        ChangeStamp.bump('analytics')

        return Response({
            'message': f"Gedung '{building_name}' berhasil dihapus dari sistem."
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
        if not (request.user.is_superuser or str(getattr(request.user, 'role', '')).lower() in ['admin', 'petugas'] or can_do(request.user, 'room_management', 'delete')):
            return Response({'error': 'Akses ditolak: Hanya Admin yang dapat menghapus kamar.'}, status=status.HTTP_403_FORBIDDEN)

        room = get_object_or_404(Room, pk=pk)
        room_key = room.key

        if room.status == Room.STATUS_TERISI or room.beds.filter(is_occupied=True).exists():
            return Response({
                'error': f"Kamar {room_key} sedang terisi penghuni. Lakukan checkout terlebih dahulu sebelum menghapus."
            }, status=status.HTTP_400_BAD_REQUEST)

        from bookings.models import Reservation
        has_active_rsv = Reservation.objects.filter(
            room=room,
            status__in=['Menunggu', 'Sudah Dikonfirmasi']
        ).exists()
        if has_active_rsv:
            return Response({
                'error': f"Kamar {room_key} memiliki jadwal reservasi aktif. Batalkan atau selesaikan reservasi terlebih dahulu."
            }, status=status.HTTP_400_BAD_REQUEST)

        try:
            with transaction.atomic():
                room.delete()
        except ProtectedError:
            return Response({
                'error': f"Kamar {room_key} tidak dapat dihapus karena terikat dengan riwayat data checkout/reservasi berelasi perlindungan."
            }, status=status.HTTP_400_BAD_REQUEST)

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
        if not (request.user.is_superuser or str(request.user.role).lower() in ['admin', 'petugas'] or can_do(request.user, 'room_management', 'add')):
            return Response({'error': 'Akses ditolak: Hanya Admin yang dapat menambah bed.'}, status=status.HTTP_403_FORBIDDEN)

        room = get_object_or_404(Room, pk=room_id)

        if room.single_bed_only:
            return Response({'error': f"Kamar {room.key} disetel sebagai Single Bed Only. Tidak dapat menambah bed lagi."}, status=status.HTTP_400_BAD_REQUEST)

        custom_code = str(request.data.get('code', '')).strip().upper()
        if custom_code:
            code = custom_code
        else:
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

        room.bed_count = room.beds.count()
        room.save()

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


def refresh_room_occupancy(room):
    """
    Sinkronisasi status dan ringkasan penghuni kamar berdasarkan status bed di dalamnya.
    """
    occupied_beds = room.beds.filter(is_occupied=True)
    names = [b.current_occupant for b in occupied_beds if b.current_occupant]
    room.occupant_summary = ", ".join(names)
    if occupied_beds.exists():
        room.status = Room.STATUS_TERISI
    else:
        if room.status != Room.STATUS_RUSAK:
            active_hold = room.holds.filter(is_active=True).exists()
            room.status = Room.STATUS_HOLD if active_hold else Room.STATUS_TERSEDIA
    room.save()


class BedDeleteAPIView(APIView):
    """
    Menghapus bed dari kamar di menu Mapping Room.
    Hanya Admin yang diizinkan. Memeriksa ketiadaan tamu aktif dan reservasi aktif sebelum menghapus.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        return self.delete(request, pk)

    def delete(self, request, pk):
        if not (request.user.is_superuser or str(getattr(request.user, 'role', '')).lower() in ['admin', 'petugas'] or can_do(request.user, 'room_management', 'delete')):
            return Response({'error': 'Akses ditolak: Hanya Admin yang dapat menghapus bed.'}, status=status.HTTP_403_FORBIDDEN)

        bed = get_object_or_404(Bed.objects.select_related('room'), pk=pk)
        room = bed.room
        bed_code = bed.code
        room_key = room.key

        if bed.is_occupied or bed.current_occupant:
            return Response({
                'error': f"Bed {bed_code} pada kamar {room_key} sedang terisi penghuni ({bed.current_occupant}). Kosongkan penghuni terlebih dahulu sebelum menghapus bed."
            }, status=status.HTTP_400_BAD_REQUEST)

        from bookings.models import Reservation
        has_active_rsv = Reservation.objects.filter(
            bed=bed,
            status__in=['Menunggu', 'Sudah Dikonfirmasi']
        ).exists()
        if has_active_rsv:
            return Response({
                'error': f"Bed {bed_code} pada kamar {room_key} memiliki jadwal reservasi aktif. Batalkan atau ubah reservasi terlebih dahulu."
            }, status=status.HTTP_400_BAD_REQUEST)

        try:
            with transaction.atomic():
                bed.delete()
                room.bed_count = room.beds.count()
                room.save()
                refresh_room_occupancy(room)

                RoomHistory.objects.create(
                    room=room,
                    bed=None,
                    occupant_name='Sistem',
                    action=f"Penghapusan Bed {bed_code}",
                    by_user=request.user
                )
        except ProtectedError:
            return Response({
                'error': f"Bed {bed_code} pada kamar {room_key} tidak dapat dihapus karena terikat dengan data riwayat checkout/reservasi berelasi perlindungan."
            }, status=status.HTTP_400_BAD_REQUEST)

        ChangeStamp.bump('sync')
        ChangeStamp.bump('analytics')

        return Response({
            'message': f"Bed {bed_code} pada kamar {room_key} berhasil dihapus dari sistem.",
            'total_beds': room.bed_count
        })


class BedOccupantUpdateAPIView(APIView):
    """
    Mengisi tamu atau mengosongkan (checkout) bed secara langsung dari kartu kamar.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        if not (request.user.is_superuser or str(request.user.role).lower() in ['admin', 'petugas'] or can_do(request.user, 'tbl_mapping_room', 'edit')):
            return Response({'error': 'Akses ditolak: Hanya Admin atau Petugas yang dapat mengelola penghuni bed.'}, status=status.HTTP_403_FORBIDDEN)

        bed = get_object_or_404(Bed.objects.select_related('room'), pk=pk)
        action = request.data.get('action', 'set')
        occupant_name = str(request.data.get('occupant_name', '')).strip()

        if action == 'clear' or not occupant_name:
            old_name = bed.current_occupant
            bed.current_occupant = ''
            bed.is_occupied = False
            bed.save()
            refresh_room_occupancy(bed.room)

            try:
                from bookings.models import Reservation, BedNight, ActualCheckout
                active_rsvs = list(Reservation.objects.filter(bed=bed, status='Sudah Dikonfirmasi'))
                if old_name:
                    matched_rsvs = [r for r in active_rsvs if r.guest_name.strip().lower() == old_name.strip().lower()] or active_rsvs
                else:
                    matched_rsvs = active_rsvs
                for rsv in matched_rsvs:
                    ActualCheckout.objects.create(
                        reservation=rsv,
                        room=bed.room,
                        bed=bed,
                        guest_name=rsv.guest_name,
                        check_in=rsv.check_in,
                        scheduled_checkout=rsv.check_out,
                        source='Mapping_Room',
                        checked_out_by=request.user if request.user.is_authenticated else None,
                        note='Bed dikosongkan langsung dari Mapping Room',
                    )
                    rsv.status = 'Selesai'
                    rsv.save()
                    BedNight.objects.filter(reservation=rsv).delete()
            except Exception:
                pass

            RoomHistory.objects.create(
                room=bed.room,
                bed=bed,
                occupant_name=old_name or 'Tamu',
                action=f"Kosongkan Bed: Bed {bed.code} dikosongkan",
                by_user=request.user
            )

            ChangeStamp.bump('sync')
            ChangeStamp.bump('analytics')

            return Response({
                'message': f"Bed {bed.code} kamar {bed.room.key} berhasil dikosongkan.",
                'is_occupied': False,
            })
        else:
            old_name = bed.current_occupant
            is_rename = bool(bed.is_occupied and old_name and old_name.strip() != occupant_name)
            bed.current_occupant = occupant_name
            bed.is_occupied = True
            bed.save()
            refresh_room_occupancy(bed.room)

            # Jika terjadi koreksi nama dan ada reservasi aktif dengan nama lama, update nama tamunya
            if is_rename and old_name:
                try:
                    from bookings.models import Reservation
                    Reservation.objects.filter(
                        bed=bed,
                        guest_name__iexact=old_name,
                        status='Sudah Dikonfirmasi',
                    ).update(guest_name=occupant_name)
                except Exception:
                    pass

            if is_rename:
                action_text = f"Koreksi Nama Penghuni: Bed {bed.code} diubah dari '{old_name}' menjadi '{occupant_name}'"
                resp_msg = f"Nama penghuni Bed {bed.code} kamar {bed.room.key} berhasil diperbarui dari '{old_name}' menjadi '{occupant_name}'."
            else:
                action_text = f"Penetapan Penghuni: Bed {bed.code} ditempati oleh {occupant_name}"
                resp_msg = f"Penghuni '{occupant_name}' berhasil ditempatkan pada {bed.room.key} Bed {bed.code}."

            RoomHistory.objects.create(
                room=bed.room,
                bed=bed,
                occupant_name=occupant_name,
                action=action_text,
                by_user=request.user
            )

            ChangeStamp.bump('sync')
            ChangeStamp.bump('analytics')

            return Response({
                'message': resp_msg,
                'is_occupied': True,
                'occupant_name': occupant_name,
                'is_rename': is_rename,
            })


class OccupantTransferAPIView(APIView):
    """
    Memindahkan penghuni (Move) atau menukar kamar (Swap) antar-bed/kamar melalui Drag and Drop.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request):
        if not (request.user.is_superuser or str(request.user.role).lower() in ['admin', 'petugas'] or can_do(request.user, 'tbl_mapping_room', 'edit')):
            return Response(
                {'error': 'Akses ditolak: Hanya Admin atau Petugas yang dapat memindahkan atau menukar kamar penghuni.'},
                status=status.HTTP_403_FORBIDDEN
            )

        source_bed_id = request.data.get('source_bed_id')
        target_bed_id = request.data.get('target_bed_id')
        target_room_id = request.data.get('target_room_id')

        if not source_bed_id:
            return Response({'error': 'Bed asal (source_bed_id) wajib ditentukan.'}, status=status.HTTP_400_BAD_REQUEST)

        source_bed = get_object_or_404(Bed.objects.select_related('room', 'room__building'), pk=source_bed_id)

        # Jika bed belum punya nama tapi room terisi, gunakan occupant summary room
        if not source_bed.current_occupant and source_bed.room.occupant_summary:
            source_bed.current_occupant = source_bed.room.occupant_summary
            source_bed.is_occupied = True
            source_bed.save()

        if not source_bed.is_occupied or not source_bed.current_occupant:
            return Response(
                {'error': f"Bed asal ({source_bed.room.key} Bed {source_bed.code}) tidak memiliki penghuni yang aktif."},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Sanitasi input target
        target_bed = None
        has_valid_target_bed = target_bed_id and str(target_bed_id).lower() not in ('', 'null', 'none')
        has_valid_target_room = target_room_id and str(target_room_id).lower() not in ('', 'null', 'none')

        if has_valid_target_bed:
            target_bed = get_object_or_404(Bed.objects.select_related('room', 'room__building'), pk=target_bed_id)
        elif has_valid_target_room:
            target_room = get_object_or_404(Room.objects.prefetch_related('beds', 'building'), pk=target_room_id)
            if target_room.status == Room.STATUS_RUSAK:
                return Response({'error': f"Kamar tujuan ({target_room.key}) sedang dalam status Rusak."}, status=status.HTTP_400_BAD_REQUEST)
            
            # Cari bed kosong pertama
            empty_bed = target_room.beds.filter(is_occupied=False).first()
            if empty_bed:
                target_bed = empty_bed
            else:
                if target_room.beds.count() == 1:
                    target_bed = target_room.beds.first()
                else:
                    return Response(
                        {'error': f"Kamar tujuan ({target_room.key}) penuh. Silakan drop langsung ke bed tertentu yang ingin ditukar."},
                        status=status.HTTP_400_BAD_REQUEST
                    )
        else:
            return Response({'error': 'Bed atau kamar tujuan wajib ditentukan.'}, status=status.HTTP_400_BAD_REQUEST)

        if source_bed.id == target_bed.id:
            return Response({'error': 'Bed asal dan bed tujuan tidak boleh sama.'}, status=status.HTTP_400_BAD_REQUEST)

        target_room = target_bed.room
        if target_room.status == Room.STATUS_RUSAK:
            return Response(
                {'error': f"Kamar tujuan ({target_room.key}) sedang dalam status Rusak. Tidak dapat memindahkan penghuni."},
                status=status.HTTP_400_BAD_REQUEST
            )

        is_swap = target_bed.is_occupied and bool(target_bed.current_occupant)
        from bookings.models import Reservation, BedNight, InternalOrder

        source_occupant = source_bed.current_occupant
        source_room = source_bed.room

        if not is_swap:
            # ==========================================
            # KASUS 1: MOVE (Pindah ke Bed Kosong)
            # ==========================================
            source_rsv = Reservation.objects.filter(
                bed=source_bed,
                status__in=['Sudah Dikonfirmasi', 'Menunggu']
            ).order_by('-created_at').first()

            if source_rsv:
                dates = list(source_rsv.bed_nights.values_list('date', flat=True))
                if dates:
                    has_conflict = BedNight.objects.filter(
                        bed=target_bed,
                        date__in=dates
                    ).exclude(reservation=source_rsv).exists()
                    if has_conflict:
                        return Response({
                            'error': f"Tidak dapat memindahkan: Bed tujuan ({target_room.key} Bed {target_bed.code}) sudah memiliki reservasi pada jadwal yang sama."
                        }, status=status.HTTP_400_BAD_REQUEST)

            with transaction.atomic():
                if source_rsv:
                    BedNight.objects.filter(bed=source_bed, reservation=source_rsv).update(bed=target_bed)
                    source_rsv.bed = target_bed
                    source_rsv.room = target_room
                    source_rsv.room_type = target_room.building.room_type
                    source_rsv.save()
                    InternalOrder.objects.filter(bed=source_bed, reservation=source_rsv).update(
                        bed=target_bed, room=target_room
                    )

                source_bed.current_occupant = ''
                source_bed.is_occupied = False
                source_bed.save()

                target_bed.current_occupant = source_occupant
                target_bed.is_occupied = True
                target_bed.save()

                refresh_room_occupancy(source_room)
                refresh_room_occupancy(target_room)

                RoomHistory.objects.create(
                    room=source_room,
                    bed=source_bed,
                    occupant_name=source_occupant,
                    action=f"Pindah Kamar: Dipindahkan ke {target_room.key} Bed {target_bed.code}",
                    by_user=request.user
                )
                RoomHistory.objects.create(
                    room=target_room,
                    bed=target_bed,
                    occupant_name=source_occupant,
                    action=f"Pindah Kamar: Dipindahkan dari {source_room.key} Bed {source_bed.code}",
                    by_user=request.user
                )

                ChangeStamp.bump('sync')
                ChangeStamp.bump('analytics')

                return Response({
                    'status': 'success',
                    'action': 'move',
                    'message': f"Penghuni '{source_occupant}' berhasil dipindahkan dari {source_room.key} (Bed {source_bed.code}) ke {target_room.key} (Bed {target_bed.code}).",
                    'source_room': source_room.key,
                    'source_bed': source_bed.code,
                    'target_room': target_room.key,
                    'target_bed': target_bed.code,
                    'occupant': source_occupant,
                })

        else:
            # ==========================================
            # KASUS 2: SWAP (Tukar Kamar Antar-Penghuni)
            # ==========================================
            target_occupant = target_bed.current_occupant

            source_rsv = Reservation.objects.filter(
                bed=source_bed,
                status__in=['Sudah Dikonfirmasi', 'Menunggu']
            ).order_by('-created_at').first()

            target_rsv = Reservation.objects.filter(
                bed=target_bed,
                status__in=['Sudah Dikonfirmasi', 'Menunggu']
            ).order_by('-created_at').first()

            if source_rsv:
                dates_s = list(source_rsv.bed_nights.values_list('date', flat=True))
                if dates_s:
                    excluded = [source_rsv.id]
                    if target_rsv:
                        excluded.append(target_rsv.id)
                    conflict_target = BedNight.objects.filter(
                        bed=target_bed, date__in=dates_s
                    ).exclude(reservation_id__in=excluded).exists()
                    if conflict_target:
                        return Response({
                            'error': f"Tidak dapat menukar: Bed tujuan ({target_room.key} Bed {target_bed.code}) memiliki reservasi lain yang bentrok dengan jadwal {source_occupant}."
                        }, status=status.HTTP_400_BAD_REQUEST)

            if target_rsv:
                dates_t = list(target_rsv.bed_nights.values_list('date', flat=True))
                if dates_t:
                    excluded = [target_rsv.id]
                    if source_rsv:
                        excluded.append(source_rsv.id)
                    conflict_source = BedNight.objects.filter(
                        bed=source_bed, date__in=dates_t
                    ).exclude(reservation_id__in=excluded).exists()
                    if conflict_source:
                        return Response({
                            'error': f"Tidak dapat menukar: Bed asal ({source_room.key} Bed {source_bed.code}) memiliki reservasi lain yang bentrok dengan jadwal {target_occupant}."
                        }, status=status.HTTP_400_BAD_REQUEST)

            with transaction.atomic():
                bns_s = list(BedNight.objects.filter(reservation=source_rsv)) if source_rsv else []
                bns_t = list(BedNight.objects.filter(reservation=target_rsv)) if target_rsv else []

                if bns_s:
                    BedNight.objects.filter(reservation=source_rsv).delete()
                if bns_t:
                    BedNight.objects.filter(reservation=target_rsv).delete()

                for bn in bns_s:
                    BedNight.objects.create(bed=target_bed, date=bn.date, reservation=source_rsv)
                for bn in bns_t:
                    BedNight.objects.create(bed=source_bed, date=bn.date, reservation=target_rsv)

                if source_rsv:
                    source_rsv.bed = target_bed
                    source_rsv.room = target_room
                    source_rsv.room_type = target_room.building.room_type
                    source_rsv.save()
                    InternalOrder.objects.filter(bed=source_bed, reservation=source_rsv).update(
                        bed=target_bed, room=target_room
                    )

                if target_rsv:
                    target_rsv.bed = source_bed
                    target_rsv.room = source_room
                    target_rsv.room_type = source_room.building.room_type
                    target_rsv.save()
                    InternalOrder.objects.filter(bed=target_bed, reservation=target_rsv).update(
                        bed=source_bed, room=source_room
                    )

                source_bed.current_occupant = target_occupant
                source_bed.is_occupied = True
                source_bed.save()

                target_bed.current_occupant = source_occupant
                target_bed.is_occupied = True
                target_bed.save()

                refresh_room_occupancy(source_room)
                refresh_room_occupancy(target_room)

                RoomHistory.objects.create(
                    room=source_room,
                    bed=source_bed,
                    occupant_name=target_occupant,
                    action=f"Tukar Kamar: Bertukar dengan {source_occupant} ({target_room.key} Bed {target_bed.code})",
                    by_user=request.user
                )
                RoomHistory.objects.create(
                    room=target_room,
                    bed=target_bed,
                    occupant_name=source_occupant,
                    action=f"Tukar Kamar: Bertukar dengan {target_occupant} ({source_room.key} Bed {source_bed.code})",
                    by_user=request.user
                )

                ChangeStamp.bump('sync')
                ChangeStamp.bump('analytics')

                return Response({
                    'status': 'success',
                    'action': 'swap',
                    'message': f"Berhasil menukar kamar antara '{source_occupant}' ({source_room.key} Bed {source_bed.code}) dan '{target_occupant}' ({target_room.key} Bed {target_bed.code}).",
                    'source_room': source_room.key,
                    'source_bed': source_bed.code,
                    'source_occupant': source_occupant,
                    'target_room': target_room.key,
                    'target_bed': target_bed.code,
                    'target_occupant': target_occupant,
                })


@login_required
def dashboard_view(request):
    """
    Halaman Dashboard Utama (Okupansi per Gedung, Kartu Status).
    Admin memiliki kontrol untuk hide/unhide gedung secara langsung.
    """
    is_admin = bool(request.user.is_superuser or str(getattr(request.user, 'role', '')).lower() == 'admin')
    return render(request, 'rooms/dashboard.html', {
        'is_admin': is_admin,
    })


def get_mapping_buildings_data():
    """
    Menyiapkan daftar gedung dan pemetaan kamar (termasuk pembagian lantai/sayap Gatotkaca & Tetuko).
    Digunakan bersama oleh room_mapping_view dan display_fullscreen_view.
    Hanya gedung asrama hunian aktif (visible=True, is_asrama=True) yang dimuat di mapping room.
    """
    try:
        from bookings.services import process_auto_checkin_checkout
        process_auto_checkin_checkout(force=True)
    except Exception:
        pass

    buildings_qs = Building.objects.filter(visible=True, is_asrama=True).prefetch_related('rooms', 'rooms__beds').order_by('order', 'name')

    now = timezone.localtime()
    today = now.date()
    from bookings.models import Reservation, BookingSetting
    from bookings.services import evaluate_reservation_schedule
    setting = BookingSetting.get_settings()

    active_rsv_by_bed = {}
    inactive_rsv_pairs = set()
    try:
        active_reservations = (
            Reservation.objects.filter(
                status='Sudah Dikonfirmasi',
                check_in__lte=today,
                check_out__gte=today,
            )
            .select_related('room', 'bed')
            .order_by('check_in', 'id')
        )
        for rsv in active_reservations:
            if not rsv.bed_id:
                continue
            is_active_now, _, _ = evaluate_reservation_schedule(rsv, setting=setting, now=now)
            if not is_active_now:
                continue
            if rsv.bed_id not in active_rsv_by_bed:
                active_rsv_by_bed[rsv.bed_id] = rsv

        active_rsv_ids = [rsv.id for rsv in active_rsv_by_bed.values()]
        for b_id, g_name in Reservation.objects.exclude(id__in=active_rsv_ids).values_list('bed_id', 'guest_name'):
            if b_id and g_name:
                inactive_rsv_pairs.add((b_id, g_name.strip().lower()))
    except Exception:
        pass

    def extract_room_number(room):
        m = re.search(r'\d+', str(room.number))
        return int(m.group()) if m else None

    buildings = []
    for b in buildings_qs:
        rooms = list(b.rooms.all())
        for r in rooms:
            room_active_beds = 0
            for bed in r.beds.all():
                active_rsv = active_rsv_by_bed.get(bed.id)
                if active_rsv:
                    if setting.auto_checkin_enabled:
                        bed.is_occupied = True
                        bed.current_occupant = active_rsv.guest_name
                        room_active_beds += 1
                    elif bed.is_occupied:
                        room_active_beds += 1
                    else:
                        bed.current_occupant = ''
                else:
                    # Jika tidak ada reservasi aktif untuk bed ini pada tanggal & jam saat ini:
                    # Bed hanya boleh occupied jika walk-in manual yang bukan dari reservasi mendatang/lampau/belum jam masuk.
                    if bed.is_occupied:
                        occ_name = (bed.current_occupant or '').strip()
                        if (not occ_name) or ((bed.id, occ_name.lower()) in inactive_rsv_pairs):
                            bed.is_occupied = False
                            bed.current_occupant = ''
                            Bed.objects.filter(pk=bed.pk).update(is_occupied=False, current_occupant='')
                        else:
                            room_active_beds += 1
                    else:
                        bed.current_occupant = ''

            # Selaraskan status kamar agar tidak 'terisi' jika tidak ada penghuni aktif hari ini
            if room_active_beds > 0:
                r.status = Room.STATUS_TERISI
            elif r.status == Room.STATUS_TERISI:
                active_hold = r.holds.filter(is_active=True).exists()
                new_status = Room.STATUS_HOLD if active_hold else Room.STATUS_TERSEDIA
                r.status = new_status
                Room.objects.filter(pk=r.pk).update(status=new_status, occupant_summary='')

        rooms.sort(key=lambda r: (extract_room_number(r) or 99999, str(r.number)))

        if b.name in ['Gatotkaca', 'Tetuko']:
            b.is_divided = True
            l1_kiri = []   # 112 <= num <= 122 (Sayap Kiri)
            l1_kanan = []  # 101 <= num <= 111 (Sayap Kanan)
            l2_kiri = []   # 213 <= num <= 224 (Sayap Kiri)
            l2_kanan = []  # 201 <= num <= 212 (Sayap Kanan)
            other_rooms = []

            for r in rooms:
                num = extract_room_number(r)
                if num is not None:
                    if 112 <= num <= 122:
                        l1_kiri.append(r)
                    elif 101 <= num <= 111:
                        l1_kanan.append(r)
                    elif 213 <= num <= 224:
                        l2_kiri.append(r)
                    elif 201 <= num <= 212:
                        l2_kanan.append(r)
                    else:
                        other_rooms.append(r)
                else:
                    other_rooms.append(r)

            b.floors = [
                {
                    'id': 1,
                    'name': 'Lantai 1',
                    'total_rooms': len(l1_kiri) + len(l1_kanan),
                    'wings': [
                        {
                            'id': 'sayap_kiri_l1',
                            'name': 'Sayap Kiri',
                            'range_label': '112 - 122',
                            'rooms': l1_kiri,
                            'side': 'kiri',
                        },
                        {
                            'id': 'sayap_kanan_l1',
                            'name': 'Sayap Kanan',
                            'range_label': '101 - 111',
                            'rooms': l1_kanan,
                            'side': 'kanan',
                        },
                    ],
                },
                {
                    'id': 2,
                    'name': 'Lantai 2',
                    'total_rooms': len(l2_kiri) + len(l2_kanan),
                    'wings': [
                        {
                            'id': 'sayap_kiri_l2',
                            'name': 'Sayap Kiri',
                            'range_label': '213 - 224',
                            'rooms': l2_kiri,
                            'side': 'kiri',
                        },
                        {
                            'id': 'sayap_kanan_l2',
                            'name': 'Sayap Kanan',
                            'range_label': '201 - 212',
                            'rooms': l2_kanan,
                            'side': 'kanan',
                        },
                    ],
                },
            ]
            b.other_rooms = other_rooms
        else:
            b.is_divided = False
            b.sorted_rooms = rooms
            b.floors = []
            b.other_rooms = []

        buildings.append(b)

    return buildings


@login_required
def room_mapping_view(request):
    """
    Halaman Mapping Kamar & Detail Penghuni.
    Gedung non-asrama atau yang di-hide dari dashboard tidak dimunculkan di halaman ini.
    Secara otomatis memperbarui okupansi melalui auto check-in & auto check-out.
    Gedung Gatotkaca dan Tetuko dibagi menjadi Lantai 1 & Lantai 2 dengan Sayap Kiri & Sayap Kanan.
    """
    perm_cache = get_request_permission_cache(request, request.user)
    is_admin = bool(
        request.user.is_superuser
        or str(getattr(request.user, 'role', '')).lower() in ['admin', 'petugas']
        or can_do(request.user, 'tbl_mapping_room', 'edit', cache=perm_cache)
        or can_do(request.user, 'room_management', 'add', cache=perm_cache)
    )
    buildings = get_mapping_buildings_data()
    from bookings.models import BookingSetting
    booking_setting = BookingSetting.get_settings()

    return render(request, 'rooms/mapping.html', {
        'buildings': buildings,
        'all_buildings': buildings,
        'is_admin': is_admin,
        'booking_setting': booking_setting,
    })


@login_required
def room_history_view(request):
    """
    Halaman Riwayat Kamar (Log Check-In/Check-Out).
    Hanya menampilkan riwayat kamar dari gedung yang aktif (visible).
    """
    histories = RoomHistory.objects.select_related('room', 'bed', 'by_user').filter(
        room__building__visible=True
    )[:100]
    return render(request, 'rooms/history.html', {'histories': histories})
