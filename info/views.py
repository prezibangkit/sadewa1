import io
import json
from datetime import datetime, time as dt_time
from urllib.parse import urlparse, parse_qsl, urlencode
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.http import JsonResponse, HttpResponse
from django.db import transaction
from django.db.models import Sum, Q, Max
from django.utils import timezone
from access.models import MenuPermission, ActionPermission
from access.permissions import (
    can_do,
    can_view,
    get_role_view_permission,
    get_role_action_permission,
    build_permission_cache,
)
from accounts.models import User
from .models import (
    Facility, Documentation, Document,
    InventoryItem, RoomItemType, HouseholdItem, HouseholdStockIn, HouseholdStockOut,
    OvertimeReport, NeedReport
)
from rooms.models import Room, Building, Bed, EXECUTIVE_BUILDINGS
from display.models import ChangeStamp


@login_required
def facilities_view(request):
    """
    Katalog Fasilitas Asrama (F-IN-1).
    Mendukung Tambah, Ubah, Hapus Fasilitas, Pengaturan Dimensi Foto (Lebar & Tinggi),
    Drag and Drop Upload Foto, serta Drag and Drop Penyusunan Urutan Fasilitas.
    """
    can_manage_facility = (
        request.user.is_superuser
        or getattr(request.user, 'role', '') in ['Admin', 'Petugas']
        or can_do(request.user, 'facilities', 'add')
    )
    can_edit_facility = (
        request.user.is_superuser
        or getattr(request.user, 'role', '') in ['Admin', 'Petugas']
        or can_do(request.user, 'facilities', 'edit')
    )
    can_delete_facility = (
        request.user.is_superuser
        or getattr(request.user, 'role', '') in ['Admin', 'Petugas']
        or can_do(request.user, 'facilities', 'delete')
    )

    if request.method == 'POST':
        action = request.POST.get('action')

        # -------------------------------------------------------------
        # 1. DRAG AND DROP REORDER (URUTAN FASILITAS)
        # -------------------------------------------------------------
        if action == 'reorder':
            if not can_edit_facility:
                return JsonResponse({'status': 'error', 'message': 'Tidak memiliki hak akses.'}, status=403)

            order_data = request.POST.getlist('order[]') or request.POST.getlist('order')
            if not order_data:
                import json
                try:
                    payload = json.loads(request.body.decode('utf-8'))
                    order_data = payload.get('order', [])
                except Exception:
                    pass

            for idx, item_id in enumerate(order_data, start=1):
                try:
                    Facility.objects.filter(pk=int(item_id)).update(order=idx)
                except (ValueError, TypeError):
                    continue

            try:
                ChangeStamp.bump('facility')
            except Exception:
                pass

            if request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.content_type == 'application/json':
                return JsonResponse({'status': 'success', 'message': 'Urutan fasilitas berhasil disimpan.'})
            messages.success(request, 'Urutan susunan fasilitas asrama berhasil diperbarui!')
            return redirect('facilities')

        # -------------------------------------------------------------
        # 2. QUICK RESIZE PHOTO DARI KARTU (TARIK UKURAN MANUAL)
        # -------------------------------------------------------------
        elif action == 'resize':
            if not can_edit_facility:
                return JsonResponse({'status': 'error', 'message': 'Tidak memiliki hak akses.'}, status=403)

            facility_id = request.POST.get('facility_id')
            facility = get_object_or_404(Facility, pk=facility_id)

            try:
                facility.photo_width = int(request.POST.get('photo_width', facility.photo_width) or 0)
            except (ValueError, TypeError):
                pass

            try:
                facility.photo_height = int(request.POST.get('photo_height', facility.photo_height) or 220)
            except (ValueError, TypeError):
                pass

            facility.save()

            try:
                ChangeStamp.bump('facility')
            except Exception:
                pass

            return JsonResponse({
                'status': 'success',
                'message': f"Ukuran foto fasilitas '{facility.name}' berhasil disesuaikan ({facility.photo_width or 'Auto'} × {facility.photo_height}px)."
            })

        # -------------------------------------------------------------
        # 3. TAMBAH FASILITAS BARU (ADD)
        # -------------------------------------------------------------
        elif action == 'add':
            if not can_manage_facility:
                messages.error(request, 'Anda tidak memiliki hak akses untuk menambah fasilitas.')
                return redirect('facilities')

            name = request.POST.get('name', '').strip()
            if not name:
                messages.error(request, 'Nama fasilitas wajib diisi.')
                return redirect('facilities')

            description = request.POST.get('description', '').strip()

            try:
                photo_width = int(request.POST.get('photo_width', 0) or 0)
            except (ValueError, TypeError):
                photo_width = 0

            try:
                photo_height = int(request.POST.get('photo_height', 220) or 220)
            except (ValueError, TypeError):
                photo_height = 220

            photo_fit = request.POST.get('photo_fit', 'cover')
            if photo_fit not in ['cover', 'contain']:
                photo_fit = 'cover'

            try:
                order = int(request.POST.get('order', 0) or 0)
            except (ValueError, TypeError):
                order = Facility.objects.count() + 1

            photo_file = request.FILES.get('photo')
            if photo_file:
                ext = photo_file.name.split('.')[-1].lower() if '.' in photo_file.name else ''
                if ext not in ['jpg', 'jpeg', 'png', 'webp', 'gif']:
                    messages.error(request, 'Format foto tidak didukung. Gunakan JPG, PNG, atau WEBP.')
                    return redirect('facilities')
                if photo_file.size > 25 * 1024 * 1024:
                    messages.error(request, 'Ukuran foto maksimal 25 MB.')
                    return redirect('facilities')

            facility = Facility.objects.create(
                name=name,
                description=description,
                photo=photo_file,
                photo_width=photo_width,
                photo_height=photo_height,
                photo_fit=photo_fit,
                order=order,
            )

            try:
                ChangeStamp.bump('facility')
            except Exception:
                pass

            messages.success(request, f"Fasilitas '{name}' berhasil ditambahkan ke katalog!")
            return redirect('facilities')

        # -------------------------------------------------------------
        # 4. UBAH FASILITAS (EDIT)
        # -------------------------------------------------------------
        elif action == 'edit':
            if not can_edit_facility:
                messages.error(request, 'Anda tidak memiliki hak akses untuk mengubah fasilitas.')
                return redirect('facilities')

            facility_id = request.POST.get('facility_id')
            facility = get_object_or_404(Facility, pk=facility_id)

            name = request.POST.get('name', '').strip()
            if not name:
                messages.error(request, 'Nama fasilitas tidak boleh kosong.')
                return redirect('facilities')

            facility.name = name
            facility.description = request.POST.get('description', '').strip()

            try:
                facility.photo_width = int(request.POST.get('photo_width', 0) or 0)
            except (ValueError, TypeError):
                facility.photo_width = 0

            try:
                facility.photo_height = int(request.POST.get('photo_height', 220) or 220)
            except (ValueError, TypeError):
                facility.photo_height = 220

            photo_fit = request.POST.get('photo_fit', 'cover')
            if photo_fit in ['cover', 'contain']:
                facility.photo_fit = photo_fit

            try:
                facility.order = int(request.POST.get('order', facility.order) or facility.order)
            except (ValueError, TypeError):
                pass

            # Hapus foto jika diminta
            if request.POST.get('clear_photo') == '1':
                if facility.photo:
                    try:
                        facility.photo.delete(save=False)
                    except Exception:
                        pass
                facility.photo = None

            # Foto baru
            photo_file = request.FILES.get('photo')
            if photo_file:
                ext = photo_file.name.split('.')[-1].lower() if '.' in photo_file.name else ''
                if ext not in ['jpg', 'jpeg', 'png', 'webp', 'gif']:
                    messages.error(request, 'Format foto tidak didukung. Gunakan JPG, PNG, atau WEBP.')
                    return redirect('facilities')
                if photo_file.size > 25 * 1024 * 1024:
                    messages.error(request, 'Ukuran foto maksimal 25 MB.')
                    return redirect('facilities')
                facility.photo = photo_file

            facility.save()

            try:
                ChangeStamp.bump('facility')
            except Exception:
                pass

            messages.success(request, f"Fasilitas '{name}' berhasil diperbarui!")
            return redirect('facilities')

        # -------------------------------------------------------------
        # 5. HAPUS FASILITAS (DELETE)
        # -------------------------------------------------------------
        elif action == 'delete':
            if not can_delete_facility:
                messages.error(request, 'Anda tidak memiliki hak akses untuk menghapus fasilitas.')
                return redirect('facilities')

            facility_id = request.POST.get('facility_id')
            facility = get_object_or_404(Facility, pk=facility_id)
            f_name = facility.name

            if facility.photo:
                try:
                    facility.photo.delete(save=False)
                except Exception:
                    pass

            facility.delete()

            try:
                ChangeStamp.bump('facility')
            except Exception:
                pass

            messages.success(request, f"Fasilitas '{f_name}' berhasil dihapus.")
            return redirect('facilities')

    facilities = Facility.objects.all().order_by('order', 'id')
    return render(request, 'info/facilities.html', {
        'facilities': facilities,
        'can_manage_facility': can_manage_facility,
        'can_edit_facility': can_edit_facility,
        'can_delete_facility': can_delete_facility,
    })


@login_required
def documentation_view(request):
    """
    Katalog Galeri & Dokumentasi Kegiatan Asrama BP3 Curug (F-IN-1).
    Mendukung Tambah, Ubah, Hapus Dokumentasi, Pengaturan Ukuran Foto (Tarik Manual Samping & Atas-Bawah),
    Drag & Drop Upload Foto, serta Drag & Drop Reorder Urutan Tampilan.
    """
    can_manage_doc = (
        request.user.is_superuser
        or getattr(request.user, 'role', '') in ['Admin', 'Petugas']
        or can_do(request.user, 'documentation', 'add')
    )
    can_edit_doc = (
        request.user.is_superuser
        or getattr(request.user, 'role', '') in ['Admin', 'Petugas']
        or can_do(request.user, 'documentation', 'edit')
    )
    can_delete_doc = (
        request.user.is_superuser
        or getattr(request.user, 'role', '') in ['Admin', 'Petugas']
        or can_do(request.user, 'documentation', 'delete')
    )

    if request.method == 'POST':
        action = request.POST.get('action')

        # -------------------------------------------------------------
        # 1. DRAG AND DROP REORDER (URUTAN DOKUMENTASI)
        # -------------------------------------------------------------
        if action == 'reorder':
            if not can_edit_doc:
                return JsonResponse({'status': 'error', 'message': 'Tidak memiliki hak akses.'}, status=403)

            order_data = request.POST.getlist('order[]') or request.POST.getlist('order')
            if not order_data:
                import json
                try:
                    payload = json.loads(request.body.decode('utf-8'))
                    order_data = payload.get('order', [])
                except Exception:
                    pass

            for idx, item_id in enumerate(order_data, start=1):
                try:
                    Documentation.objects.filter(pk=int(item_id)).update(order=idx)
                except (ValueError, TypeError):
                    continue

            try:
                ChangeStamp.bump('documentation')
            except Exception:
                pass

            if request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.content_type == 'application/json':
                return JsonResponse({'status': 'success', 'message': 'Urutan dokumentasi berhasil disimpan.'})
            messages.success(request, 'Urutan dokumentasi kegiatan berhasil diperbarui!')
            return redirect('documentation')

        # -------------------------------------------------------------
        # 2. QUICK RESIZE PHOTO DARI KARTU (TARIK UKURAN MANUAL)
        # -------------------------------------------------------------
        elif action == 'resize':
            if not can_edit_doc:
                return JsonResponse({'status': 'error', 'message': 'Tidak memiliki hak akses.'}, status=403)

            doc_id = request.POST.get('doc_id')
            doc = get_object_or_404(Documentation, pk=doc_id)

            try:
                doc.photo_width = int(request.POST.get('photo_width', doc.photo_width) or 0)
            except (ValueError, TypeError):
                pass

            try:
                doc.photo_height = int(request.POST.get('photo_height', doc.photo_height) or 240)
            except (ValueError, TypeError):
                pass

            doc.save()

            try:
                ChangeStamp.bump('documentation')
            except Exception:
                pass

            return JsonResponse({
                'status': 'success',
                'message': f"Ukuran foto '{doc.title}' berhasil disesuaikan ({doc.photo_width or 'Auto'} × {doc.photo_height}px)."
            })

        # -------------------------------------------------------------
        # 3. TAMBAH DOKUMENTASI BARU (ADD)
        # -------------------------------------------------------------
        elif action == 'add':
            if not can_manage_doc:
                messages.error(request, 'Anda tidak memiliki hak akses untuk menambah dokumentasi.')
                return redirect('documentation')

            title = request.POST.get('title', '').strip()
            if not title:
                title = "Dokumentasi Kegiatan Asrama"

            description = request.POST.get('description', '').strip()

            try:
                photo_width = int(request.POST.get('photo_width', 0) or 0)
            except (ValueError, TypeError):
                photo_width = 0

            try:
                photo_height = int(request.POST.get('photo_height', 240) or 240)
            except (ValueError, TypeError):
                photo_height = 240

            photo_fit = request.POST.get('photo_fit', 'cover')
            if photo_fit not in ['cover', 'contain']:
                photo_fit = 'cover'

            try:
                order = int(request.POST.get('order', 0) or 0)
            except (ValueError, TypeError):
                order = Documentation.objects.count() + 1

            photo_file = request.FILES.get('photo')
            if photo_file:
                ext = photo_file.name.split('.')[-1].lower() if '.' in photo_file.name else ''
                if ext not in ['jpg', 'jpeg', 'png', 'webp', 'gif']:
                    messages.error(request, 'Format foto tidak didukung. Gunakan JPG, PNG, atau WEBP.')
                    return redirect('documentation')
                if photo_file.size > 25 * 1024 * 1024:
                    messages.error(request, 'Ukuran foto maksimal 25 MB.')
                    return redirect('documentation')

            doc = Documentation.objects.create(
                title=title,
                description=description,
                photo=photo_file,
                photo_width=photo_width,
                photo_height=photo_height,
                photo_fit=photo_fit,
                order=order,
            )

            try:
                ChangeStamp.bump('documentation')
            except Exception:
                pass

            messages.success(request, f"Dokumentasi '{title}' berhasil ditambahkan ke galeri!")
            return redirect('documentation')

        # -------------------------------------------------------------
        # 4. UBAH DOKUMENTASI (EDIT)
        # -------------------------------------------------------------
        elif action == 'edit':
            if not can_edit_doc:
                messages.error(request, 'Anda tidak memiliki hak akses untuk mengubah dokumentasi.')
                return redirect('documentation')

            doc_id = request.POST.get('doc_id')
            doc = get_object_or_404(Documentation, pk=doc_id)

            title = request.POST.get('title', '').strip()
            if not title:
                title = "Dokumentasi Kegiatan"

            doc.title = title
            doc.description = request.POST.get('description', '').strip()

            try:
                doc.photo_width = int(request.POST.get('photo_width', 0) or 0)
            except (ValueError, TypeError):
                doc.photo_width = 0

            try:
                doc.photo_height = int(request.POST.get('photo_height', 240) or 240)
            except (ValueError, TypeError):
                doc.photo_height = 240

            photo_fit = request.POST.get('photo_fit', 'cover')
            if photo_fit in ['cover', 'contain']:
                doc.photo_fit = photo_fit

            try:
                doc.order = int(request.POST.get('order', doc.order) or doc.order)
            except (ValueError, TypeError):
                pass

            # Hapus foto jika diminta
            if request.POST.get('clear_photo') == '1':
                if doc.photo:
                    try:
                        doc.photo.delete(save=False)
                    except Exception:
                        pass
                doc.photo = None

            # Foto baru
            photo_file = request.FILES.get('photo')
            if photo_file:
                ext = photo_file.name.split('.')[-1].lower() if '.' in photo_file.name else ''
                if ext not in ['jpg', 'jpeg', 'png', 'webp', 'gif']:
                    messages.error(request, 'Format foto tidak didukung. Gunakan JPG, PNG, atau WEBP.')
                    return redirect('documentation')
                if photo_file.size > 25 * 1024 * 1024:
                    messages.error(request, 'Ukuran foto maksimal 25 MB.')
                    return redirect('documentation')
                doc.photo = photo_file

            doc.save()

            try:
                ChangeStamp.bump('documentation')
            except Exception:
                pass

            messages.success(request, f"Dokumentasi '{title}' berhasil diperbarui!")
            return redirect('documentation')

        # -------------------------------------------------------------
        # 5. HAPUS DOKUMENTASI (DELETE)
        # -------------------------------------------------------------
        elif action == 'delete':
            if not can_delete_doc:
                messages.error(request, 'Anda tidak memiliki hak akses untuk menghapus dokumentasi.')
                return redirect('documentation')

            doc_id = request.POST.get('doc_id')
            doc = get_object_or_404(Documentation, pk=doc_id)
            title = doc.title

            if doc.photo:
                try:
                    doc.photo.delete(save=False)
                except Exception:
                    pass

            doc.delete()

            try:
                ChangeStamp.bump('documentation')
            except Exception:
                pass

            messages.success(request, f"Dokumentasi '{title}' berhasil dihapus.")
            return redirect('documentation')

    docs = Documentation.objects.all().order_by('order', '-id')
    return render(request, 'info/documentation.html', {
        'docs': docs,
        'total_count': docs.count(),
        'can_manage_doc': can_manage_doc,
        'can_edit_doc': can_edit_doc,
        'can_delete_doc': can_delete_doc,
    })


@login_required
def documents_view(request):
    """
    Arsip Dokumen Resmi, SK, dan SOP Asrama (F-IN-1).
    Mendukung Unggah File Berkas, Tautan/Link Dokumen Eksternal, Ubah, dan Hapus.
    """
    can_manage_doc = (
        request.user.is_superuser
        or getattr(request.user, 'role', '') in ['Admin', 'Petugas']
        or can_do(request.user, 'documents', 'add')
    )
    can_edit_doc = (
        request.user.is_superuser
        or getattr(request.user, 'role', '') in ['Admin', 'Petugas']
        or can_do(request.user, 'documents', 'edit')
    )
    can_delete_doc = (
        request.user.is_superuser
        or getattr(request.user, 'role', '') in ['Admin', 'Petugas']
        or can_do(request.user, 'documents', 'delete')
    )

    if request.method == 'POST':
        action = request.POST.get('action')

        # -------------------------------------------------------------
        # 1. TAMBAH DOKUMEN (ADD)
        # -------------------------------------------------------------
        if action == 'add':
            if not can_manage_doc:
                messages.error(request, 'Anda tidak memiliki hak akses untuk menambah dokumen.')
                return redirect('documents')

            title = request.POST.get('title', '').strip()
            if not title:
                messages.error(request, 'Judul dokumen wajib diisi.')
                return redirect('documents')

            category = request.POST.get('category', 'SOP & Regulasi').strip()
            description = request.POST.get('description', '').strip()
            link_url = request.POST.get('link_url', '').strip()
            if link_url and not link_url.startswith(('http://', 'https://')):
                link_url = 'https://' + link_url

            doc_file = request.FILES.get('file')

            if not doc_file and not link_url:
                messages.error(request, 'Mohon sertakan berkas file atau tautan (link) dokumen.')
                return redirect('documents')

            file_size_str = ''
            if doc_file:
                if doc_file.size > 50 * 1024 * 1024:
                    messages.error(request, 'Ukuran berkas melebihi batas 50 MB.')
                    return redirect('documents')

                size_bytes = doc_file.size
                if size_bytes >= 1024 * 1024:
                    file_size_str = f"{size_bytes / (1024 * 1024):.1f} MB"
                elif size_bytes >= 1024:
                    file_size_str = f"{size_bytes / 1024:.0f} KB"
                else:
                    file_size_str = f"{size_bytes} B"

            Document.objects.create(
                title=title,
                category=category,
                description=description,
                file=doc_file,
                link_url=link_url,
                file_size=file_size_str
            )

            try:
                ChangeStamp.bump('document')
            except Exception:
                pass

            messages.success(request, f"Dokumen '{title}' berhasil ditambahkan ke arsip!")
            return redirect('documents')

        # -------------------------------------------------------------
        # 2. UBAH DOKUMEN (EDIT)
        # -------------------------------------------------------------
        elif action == 'edit':
            if not can_edit_doc:
                messages.error(request, 'Anda tidak memiliki hak akses untuk mengubah dokumen.')
                return redirect('documents')

            doc_id = request.POST.get('doc_id')
            doc = get_object_or_404(Document, pk=doc_id)

            title = request.POST.get('title', '').strip()
            if not title:
                messages.error(request, 'Judul dokumen tidak boleh kosong.')
                return redirect('documents')

            category = request.POST.get('category', doc.category).strip()
            description = request.POST.get('description', '').strip()
            link_url = request.POST.get('link_url', '').strip()
            if link_url and not link_url.startswith(('http://', 'https://')):
                link_url = 'https://' + link_url

            doc.title = title
            doc.category = category
            doc.description = description
            doc.link_url = link_url

            # Hapus berkas jika diminta
            if request.POST.get('clear_file') == '1':
                if doc.file:
                    try:
                        doc.file.delete(save=False)
                    except Exception:
                        pass
                doc.file = None
                doc.file_size = ''

            # File baru diunggah
            doc_file = request.FILES.get('file')
            if doc_file:
                if doc_file.size > 50 * 1024 * 1024:
                    messages.error(request, 'Ukuran berkas melebihi batas 50 MB.')
                    return redirect('documents')

                size_bytes = doc_file.size
                if size_bytes >= 1024 * 1024:
                    doc.file_size = f"{size_bytes / (1024 * 1024):.1f} MB"
                elif size_bytes >= 1024:
                    doc.file_size = f"{size_bytes / 1024:.0f} KB"
                else:
                    doc.file_size = f"{size_bytes} B"

                doc.file = doc_file

            if not doc.file and not doc.link_url:
                messages.error(request, 'Dokumen harus memiliki berkas file atau tautan link.')
                return redirect('documents')

            doc.save()

            try:
                ChangeStamp.bump('document')
            except Exception:
                pass

            messages.success(request, f"Dokumen '{title}' berhasil diperbarui!")
            return redirect('documents')

        # -------------------------------------------------------------
        # 3. HAPUS DOKUMEN (DELETE)
        # -------------------------------------------------------------
        elif action == 'delete':
            if not can_delete_doc:
                messages.error(request, 'Anda tidak memiliki hak akses untuk menghapus dokumen.')
                return redirect('documents')

            doc_id = request.POST.get('doc_id')
            doc = get_object_or_404(Document, pk=doc_id)
            title = doc.title

            if doc.file:
                try:
                    doc.file.delete(save=False)
                except Exception:
                    pass

            doc.delete()

            try:
                ChangeStamp.bump('document')
            except Exception:
                pass

            messages.success(request, f"Dokumen '{title}' berhasil dihapus dari arsip.")
            return redirect('documents')

    documents = Document.objects.all().order_by('-uploaded_at')

    categories = ['Semua', 'SOP & Regulasi', 'Surat Keputusan (SK)', 'Panduan & Tata Tertib', 'Formulir & Template', 'Umum']
    total_count = documents.count()

    return render(request, 'info/documents.html', {
        'documents': documents,
        'categories': categories,
        'total_count': total_count,
        'can_manage_doc': can_manage_doc,
        'can_edit_doc': can_edit_doc,
        'can_delete_doc': can_delete_doc,
    })


def _apply_inventory_room_filters(qs, q='', building_id='', room_id='', condition=''):
    if q:
        qs = qs.filter(Q(item_name__icontains=q) | Q(notes__icontains=q))
    if building_id and str(building_id).isdigit():
        qs = qs.filter(room__building_id=int(building_id))
    if room_id and str(room_id).isdigit():
        qs = qs.filter(room_id=int(room_id))
    if condition:
        if condition in ('Kondisi Prima / Sangat Baik', 'Prima'):
            qs = qs.filter(condition_percentage__gte=91)
        elif condition in ('Kondisi Baik / Layak Pakai', 'Layak Pakai'):
            qs = qs.filter(condition_percentage__gte=81, condition_percentage__lte=90)
        elif condition in ('Rusak', 'Rusak Berat', 'Rusak / Prioritas Perbaikan & Ganti'):
            qs = qs.filter(Q(condition__in=['Rusak', 'Rusak Berat']) | Q(condition_percentage__lte=70))
        elif condition in ('Rusak Ringan', 'Rusak Ringan / Perlu Perawatan'):
            qs = qs.filter(Q(condition='Rusak Ringan') | Q(condition_percentage__gte=71, condition_percentage__lte=80))
        elif condition == 'Baik':
            qs = qs.filter(Q(condition='Baik') | Q(condition_percentage__gte=81))
        else:
            qs = qs.filter(condition=condition)
    return qs


def _compute_inventory_room_kpis(qs):
    total_items = qs.count()
    total_qty = qs.aggregate(total=Sum('quantity'))['total'] or 0
    total_good = qs.filter(Q(condition='Baik') | Q(condition_percentage__gte=81)).aggregate(total=Sum('quantity'))['total'] or 0
    total_damaged = max(0, total_qty - total_good)
    total_rooms = qs.filter(room__isnull=False).values('room').distinct().count()
    return {
        'total_items': total_items,
        'total_qty': total_qty,
        'total_good': total_good,
        'total_damaged': total_damaged,
        'total_rooms': total_rooms,
    }


def _redirect_inventory_rooms_preserving_filters(request):
    """
    Mengembalikan redirect ke halaman Daftar Inventaris Ruangan sambil mempertahankan
    parameter filter aktif (`q`, `building`, `room`, `condition`) agar pengguna tidak
    keluar dari halaman yang sudah difilter setelah melakukan aksi hapus.
    """
    allowed_params = ('q', 'building', 'room', 'condition')
    base_url = reverse('inventory_rooms')

    raw_query = (request.POST.get('return_query') or '').strip().lstrip('?')
    if not raw_query and request.GET:
        raw_query = request.GET.urlencode()
    if not raw_query:
        referer = (request.META.get('HTTP_REFERER') or '').strip()
        if referer:
            parsed_ref = urlparse(referer)
            if parsed_ref.path in ('/informasi/inventaris/ruangan/', '/informasi/inventaris/'):
                raw_query = parsed_ref.query

    if raw_query:
        filtered_pairs = [
            (k, v) for k, v in parse_qsl(raw_query, keep_blank_values=False)
            if k in allowed_params and str(v).strip() != ''
        ]
        if filtered_pairs:
            return redirect(f"{base_url}?{urlencode(filtered_pairs)}")

    return redirect(base_url)


@login_required
def inventory_rooms_view(request):
    """
    Submenu: Daftar Inventaris Ruangan.
    Menampilkan dan mengelola data inventaris barang per kamar/gedung asrama.
    Mendukung multi input daftar barang dalam 1 kamar, hapus massal (checklist baris),
    pilihan nama barang dari dropdown, keterangan kondisi dengan dropdown, dan pengaturan jenis barang oleh admin.
    """
    is_admin = bool(request.user.is_superuser or str(getattr(request.user, 'role', '')).lower() == 'admin' or getattr(request.user, 'is_admin', False))
    can_delete_inventory = bool(is_admin or can_do(request.user, 'tbl_inventory_rooms', 'delete'))

    if request.method == 'POST':
        action = request.POST.get('action')
        if not action and request.content_type == 'application/json' and request.body:
            try:
                _json_body = json.loads(request.body.decode('utf-8'))
                if isinstance(_json_body, dict):
                    action = _json_body.get('action')
            except Exception:
                pass

        # 1. Multi Input Daftar Barang ke Satu atau Beberapa Kamar/Ruangan Sekaligus
        if action == 'multi_add':
            raw_room_ids = request.POST.getlist('room_ids[]') or request.POST.getlist('room_ids')
            if not raw_room_ids and 'room_id' in request.POST:
                single_rid = request.POST.get('room_id', '').strip()
                raw_room_ids = [single_rid if single_rid else 'gudang']

            clean_tokens = [str(v).strip() for v in raw_room_ids if str(v).strip()]
            if not clean_tokens:
                messages.error(request, 'Gagal: Minimal satu kamar/ruangan penempatan wajib diceklist.')
                return _redirect_inventory_rooms_preserving_filters(request)

            numeric_room_ids = [int(t) for t in clean_tokens if t.isdigit()]
            rooms_by_id = {
                r.id: r
                for r in Room.objects.filter(pk__in=numeric_room_ids).select_related('building')
            }

            target_locations = []
            seen_targets = set()
            for tok in clean_tokens:
                if tok.lower() == 'gudang':
                    if 'gudang' not in seen_targets:
                        seen_targets.add('gudang')
                        target_locations.append((None, 'Gudang Umum / Belum Ditempatkan'))
                elif tok.isdigit():
                    rid = int(tok)
                    room_obj = rooms_by_id.get(rid)
                    if room_obj and rid not in seen_targets:
                        seen_targets.add(rid)
                        target_locations.append((room_obj, f"Kamar {room_obj.key} ({room_obj.building.name})"))

            if not target_locations:
                messages.error(request, 'Gagal: Kamar/ruangan yang dipilih tidak ditemukan.')
                return _redirect_inventory_rooms_preserving_filters(request)

            item_names = request.POST.getlist('item_names[]')
            quantities = request.POST.getlist('quantities[]')
            conditions = request.POST.getlist('conditions[]')
            condition_percentages = request.POST.getlist('condition_percentages[]')
            notes_list = request.POST.getlist('notes[]')

            # Fallback jika dikirim tanpa kurung siku
            if not item_names:
                item_names = request.POST.getlist('item_names')
                quantities = request.POST.getlist('quantities')
                conditions = request.POST.getlist('conditions')
                notes_list = request.POST.getlist('notes')
            if not condition_percentages:
                condition_percentages = request.POST.getlist('condition_percentages')

            parsed_items = []
            for idx, name in enumerate(item_names):
                name_str = (name or '').strip()
                if not name_str:
                    continue
                try:
                    qty = int(quantities[idx]) if idx < len(quantities) else 1
                    qty = max(1, qty)
                except (ValueError, TypeError):
                    qty = 1

                raw_pct = str(condition_percentages[idx]).strip() if idx < len(condition_percentages) and condition_percentages[idx] is not None else ''
                raw_cond = conditions[idx].strip() if idx < len(conditions) and conditions[idx] else 'Baik'

                if raw_pct != '':
                    try:
                        pct = max(0, min(100, int(float(raw_pct))))
                    except (ValueError, TypeError):
                        pct = InventoryItem.default_percentage_from_condition(raw_cond)
                else:
                    pct = InventoryItem.default_percentage_from_condition(raw_cond)

                cond = InventoryItem.condition_from_percentage(pct)
                note = notes_list[idx].strip() if idx < len(notes_list) and notes_list[idx] else ''
                parsed_items.append({
                    'item_name': name_str,
                    'quantity': qty,
                    'condition_percentage': pct,
                    'condition': cond,
                    'notes': note,
                })

            saved_count = 0
            if parsed_items:
                with transaction.atomic():
                    for target_room, _ in target_locations:
                        for spec in parsed_items:
                            InventoryItem.objects.create(
                                item_name=spec['item_name'],
                                room=target_room,
                                quantity=spec['quantity'],
                                condition_percentage=spec['condition_percentage'],
                                condition=spec['condition'],
                                notes=spec['notes'],
                            )
                            saved_count += 1
                try:
                    ChangeStamp.bump('inventory')
                except Exception:
                    pass

            if saved_count:
                if len(target_locations) == 1:
                    messages.success(
                        request,
                        f'Berhasil menambahkan {len(parsed_items)} item inventaris ke {target_locations[0][1]}.'
                    )
                else:
                    messages.success(
                        request,
                        f'Berhasil menambahkan {len(parsed_items)} jenis barang ke {len(target_locations)} kamar/ruangan ({saved_count} total entri inventaris).'
                    )
            else:
                messages.error(request, 'Gagal: Minimal satu baris nama barang wajib dipilih atau diisi.')
            return _redirect_inventory_rooms_preserving_filters(request)

        # 2. Tambah Single Item (Backward Compatible)
        elif action == 'add':
            item_name = request.POST.get('item_name', '').strip()
            room_id = request.POST.get('room_id', '').strip()
            try:
                quantity = int(request.POST.get('quantity', 1) or 1)
            except (ValueError, TypeError):
                quantity = 1
            raw_pct = request.POST.get('condition_percentage', '').strip()
            raw_cond = request.POST.get('condition', 'Baik').strip()
            if raw_pct != '':
                try:
                    pct = max(0, min(100, int(float(raw_pct))))
                except (ValueError, TypeError):
                    pct = InventoryItem.default_percentage_from_condition(raw_cond)
            else:
                pct = InventoryItem.default_percentage_from_condition(raw_cond)
            condition = InventoryItem.condition_from_percentage(pct)
            notes = request.POST.get('notes', '').strip()

            room = Room.objects.filter(pk=room_id).first() if (room_id and room_id.isdigit()) else None
            if item_name:
                InventoryItem.objects.create(
                    item_name=item_name,
                    room=room,
                    quantity=max(1, quantity),
                    condition_percentage=pct,
                    condition=condition,
                    notes=notes
                )
                messages.success(request, f'Inventaris ruangan "{item_name}" berhasil ditambahkan.')
            else:
                messages.error(request, 'Gagal: Nama barang inventaris wajib diisi.')
            return redirect('inventory_rooms')

        # 3. Edit Item
        elif action == 'edit':
            item_id = request.POST.get('item_id')
            item = get_object_or_404(InventoryItem, pk=item_id)
            item.item_name = request.POST.get('item_name', item.item_name).strip()
            room_id = request.POST.get('room_id', '').strip()
            item.room = Room.objects.filter(pk=room_id).first() if (room_id and room_id.isdigit()) else None
            try:
                item.quantity = max(1, int(request.POST.get('quantity', item.quantity) or 1))
            except (ValueError, TypeError):
                pass
            raw_pct = request.POST.get('condition_percentage', '').strip()
            raw_cond = request.POST.get('condition', '').strip()
            if raw_pct != '':
                try:
                    pct = max(0, min(100, int(float(raw_pct))))
                except (ValueError, TypeError):
                    pct = item.condition_percentage
                item.condition_percentage = pct
                item.condition = InventoryItem.condition_from_percentage(pct)
            elif raw_cond != '':
                pct = InventoryItem.default_percentage_from_condition(raw_cond)
                item.condition_percentage = pct
                item.condition = InventoryItem.condition_from_percentage(pct)
            item.notes = request.POST.get('notes', '').strip()
            item.save()
            messages.success(request, f'Inventaris "{item.item_name}" berhasil diperbarui.')
            return redirect('inventory_rooms')

        # 3b. Update Persentase Kondisi Langsung via Drag Slider (Titik Sumbu 0 - 100%)
        elif action == 'update_condition_percentage':
            is_ajax = request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.POST.get('is_ajax') == '1'
            item_id = request.POST.get('item_id')
            if not item_id or not str(item_id).isdigit():
                if is_ajax:
                    return JsonResponse({'status': 'error', 'message': 'ID barang inventaris tidak valid.'}, status=400)
                messages.error(request, 'ID barang inventaris tidak valid.')
                return redirect('inventory_rooms')

            item = get_object_or_404(InventoryItem, pk=item_id)
            raw_pct = request.POST.get('condition_percentage', '100').strip()
            try:
                pct = max(0, min(100, int(float(raw_pct))))
            except (ValueError, TypeError):
                if is_ajax:
                    return JsonResponse({'status': 'error', 'message': 'Nilai persentase kondisi harus berupa angka 0-100.'}, status=400)
                messages.error(request, 'Nilai persentase kondisi harus berupa angka 0-100.')
                return redirect('inventory_rooms')

            item.condition_percentage = pct
            item.condition = InventoryItem.condition_from_percentage(pct)
            item.save(update_fields=['condition_percentage', 'condition', 'updated_at'])

            valid_room_building_q = Q(room__building__is_asrama=False) | Q(room__building__visible=True)
            base_qs = InventoryItem.objects.filter(
                Q(room__isnull=True) | valid_room_building_q
            )
            filter_q = request.POST.get('filter_q', request.GET.get('q', '')).strip()
            filter_building = request.POST.get('filter_building', request.GET.get('building', '')).strip()
            filter_room = request.POST.get('filter_room', request.GET.get('room', '')).strip()
            filter_condition = request.POST.get('filter_condition', request.GET.get('condition', '')).strip()
            filtered_qs = _apply_inventory_room_filters(
                base_qs,
                q=filter_q,
                building_id=filter_building,
                room_id=filter_room,
                condition=filter_condition,
            )
            kpis = _compute_inventory_room_kpis(filtered_qs)

            msg = f'Kondisi "{item.item_name}" diperbarui menjadi {item.condition_percentage}% ({item.condition_indicator}).'
            if is_ajax:
                return JsonResponse({
                    'status': 'ok',
                    'message': msg,
                    'item_id': item.id,
                    'item_name': item.item_name,
                    'condition_percentage': item.condition_percentage,
                    'condition': item.condition,
                    'condition_indicator': item.condition_indicator,
                    'total_items': kpis['total_items'],
                    'total_qty': kpis['total_qty'],
                    'total_good': kpis['total_good'],
                    'total_damaged': kpis['total_damaged'],
                    'total_rooms': kpis['total_rooms'],
                })
            messages.success(request, msg)
            return redirect('inventory_rooms')

        # 4. Pengaturan Dropdown Jenis Barang oleh Admin (Tambah)
        elif action == 'manage_type_add':
            if not is_admin:
                messages.error(request, 'Akses ditolak: Hanya Admin yang berwenang mengatur jenis barang.')
                return redirect('inventory_rooms')

            type_name = request.POST.get('type_name', '').strip()
            default_cond = request.POST.get('default_condition', 'Baik').strip()
            if type_name:
                obj, created = RoomItemType.objects.get_or_create(
                    name=type_name,
                    defaults={'default_condition': default_cond, 'is_active': True}
                )
                if not created and not obj.is_active:
                    obj.is_active = True
                    obj.default_condition = default_cond
                    obj.save()
                    messages.success(request, f'Jenis barang "{type_name}" berhasil diaktifkan kembali.')
                elif not created:
                    messages.warning(request, f'Jenis barang "{type_name}" sudah terdaftar sebelumnya.')
                else:
                    messages.success(request, f'Jenis barang "{type_name}" berhasil ditambahkan ke pilihan dropdown.')
            else:
                messages.error(request, 'Gagal: Nama jenis barang tidak boleh kosong.')
            return redirect('inventory_rooms')

        # 5. Pengaturan Dropdown Jenis Barang oleh Admin (Edit)
        elif action == 'manage_type_edit':
            if not is_admin:
                messages.error(request, 'Akses ditolak: Hanya Admin yang berwenang mengatur jenis barang.')
                return redirect('inventory_rooms')

            type_id = request.POST.get('type_id')
            item_type = get_object_or_404(RoomItemType, pk=type_id)
            new_name = request.POST.get('type_name', '').strip()
            default_cond = request.POST.get('default_condition', item_type.default_condition).strip()
            if new_name:
                item_type.name = new_name
                item_type.default_condition = default_cond
                item_type.save()
                messages.success(request, f'Jenis barang berhasil diperbarui menjadi "{new_name}".')
            else:
                messages.error(request, 'Gagal: Nama jenis barang tidak boleh kosong.')
            return redirect('inventory_rooms')

        # 6. Pengaturan Dropdown Jenis Barang oleh Admin (Hapus)
        elif action == 'manage_type_delete':
            if not is_admin:
                messages.error(request, 'Akses ditolak: Hanya Admin yang berwenang mengatur jenis barang.')
                return redirect('inventory_rooms')

            type_id = request.POST.get('type_id')
            item_type = get_object_or_404(RoomItemType, pk=type_id)
            name_deleted = item_type.name
            item_type.delete()
            messages.success(request, f'Jenis barang "{name_deleted}" berhasil dihapus dari pilihan dropdown.')
            return redirect('inventory_rooms')

        # 7. Tambah Nama Gedung/Ruangan oleh Admin pada Penempatan Kamar / Ruangan
        elif action == 'add_room_location':
            is_ajax = request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.POST.get('is_ajax') == '1'
            if not is_admin:
                if is_ajax:
                    return JsonResponse({'status': 'error', 'message': 'Akses ditolak: Hanya Admin yang dapat menambahkan gedung/ruangan.'}, status=403)
                messages.error(request, 'Akses ditolak: Hanya Admin yang dapat menambahkan gedung/ruangan.')
                return redirect('inventory_rooms')

            building_choice = request.POST.get('building_choice', 'existing').strip()
            sel_building_id = request.POST.get('new_room_building_id', '').strip()
            new_building_name = request.POST.get('new_building_name', '').strip()
            new_building_type = request.POST.get('new_building_type', '').strip()
            room_name = request.POST.get('new_room_number', '').strip()
            floor_input = request.POST.get('new_room_floor', '').strip()
            bed_count_str = request.POST.get('new_room_bed_count', '2').strip()

            try:
                # Tentukan Gedung (Building)
                building = None
                if building_choice == 'new' or not sel_building_id:
                    if not new_building_name:
                        err_msg = 'Nama gedung baru tidak boleh kosong.'
                        if is_ajax:
                            return JsonResponse({'status': 'error', 'message': err_msg}, status=400)
                        messages.error(request, err_msg)
                        return redirect('inventory_rooms')

                    # Cek jika gedung sudah ada sebelumnya
                    building = Building.objects.filter(name__iexact=new_building_name).first()
                    if not building:
                        # Tipe Gedung diinput manual (opsional: default ke Standard jika kosong)
                        if not new_building_type:
                            b_type = Building.TYPE_STANDARD
                        elif new_building_type.strip().lower() == 'executive':
                            if new_building_name in EXECUTIVE_BUILDINGS:
                                b_type = Building.TYPE_EXECUTIVE
                            else:
                                b_type = Building.TYPE_STANDARD
                        else:
                            # Tipe kustom dari input manual (maks. 20 karakter)
                            b_type = new_building_type[:20]

                        max_order = Building.objects.aggregate(m=Max('order'))['m'] or 0
                        building = Building.objects.create(
                            name=new_building_name,
                            room_type=b_type,
                            is_asrama=False,  # BUKAN gedung asrama hunian: tidak akan ditambahkan ke Mapping Room
                            visible=False,    # Tidak muncul sebagai gedung asrama di Dashboard/Display
                            order=max_order + 1
                        )
                    else:
                        CORE_BUILDINGS = {'Gatotkaca', 'Arjuna', 'Kresna', 'Janoko', 'Abimanyu', 'Tetuko'}
                        if building.name not in CORE_BUILDINGS and building.is_asrama:
                            building.is_asrama = False
                            building.visible = False
                            building.save(update_fields=['is_asrama', 'visible'])
                else:
                    building = Building.objects.filter(pk=sel_building_id).first()
                    if not building:
                        err_msg = 'Gedung terpilih tidak ditemukan.'
                        if is_ajax:
                            return JsonResponse({'status': 'error', 'message': err_msg}, status=404)
                        messages.error(request, err_msg)
                        return redirect('inventory_rooms')

                import re
                if not room_name:
                    # Pengguna hanya mengisi Nama Gedung tanpa mengisi Nomor/Nama Ruangan:
                    # Otomatis buat Room representasi area/lantai gedung tersebut agar langsung muncul di dropdown penempatan
                    floor_val = floor_input or '1'
                    formatted_number = f"Lantai {floor_val}"[:20]
                    room_key = f"{building.name}"[:50]
                    conflict_other = Room.objects.filter(key=room_key).exclude(building=building).exists()
                    conflict_same_diff = Room.objects.filter(building=building, key=room_key).exclude(number=formatted_number).exists()
                    if conflict_other or conflict_same_diff:
                        room_key = f"{building.name} (Lt {floor_val})"[:50]
                    bed_count_str = '0'
                else:
                    # Format nomor kamar jika bukan murni angka dan diberi lantai
                    formatted_number = room_name
                    has_num = bool(re.search(r'\d+', room_name))
                    if not has_num and floor_input:
                        formatted_number = f"{room_name} (Lt {floor_input})"

                    # Jaga agar panjang teks tidak melebihi batas field model Room
                    if len(formatted_number) > 20:
                        formatted_number = formatted_number[:20]

                    room_key = f"{building.name}-{formatted_number}"
                    if len(room_key) > 50:
                        room_key = room_key[:50]

                # Cek apakah ruangan sudah ada
                existing_room = Room.objects.filter(building=building, number=formatted_number).first()
                if not existing_room:
                    existing_room = Room.objects.filter(key=room_key).first()

                if existing_room:
                    warn_msg = f'Kamar/Ruangan "{existing_room.key}" sudah terdaftar di sistem dan siap dipilih.'
                    if is_ajax:
                        return JsonResponse({
                            'status': 'ok',
                            'message': warn_msg,
                            'room': {
                                'id': existing_room.id,
                                'key': existing_room.key,
                                'building_id': existing_room.building_id,
                                'building_name': existing_room.building.name,
                                'floor': existing_room.floor,
                                'label': f"{existing_room.key} • Gedung {existing_room.building.name} (Lantai {existing_room.floor})"
                            },
                            'building': {
                                'id': building.id,
                                'name': building.name,
                                'room_type': building.room_type,
                                'is_asrama': building.is_asrama,
                            }
                        })
                    messages.warning(request, warn_msg)
                    return redirect('inventory_rooms')

                try:
                    bed_count = int(bed_count_str) if bed_count_str else 0
                    bed_count = max(0, bed_count)
                except (ValueError, TypeError):
                    bed_count = 0

                is_single = (bed_count == 1) or (room_key == 'Arjuna-102')

                # Bed hanya dibuat jika gedung ini adalah gedung asrama hunian (bukan gedung inventaris fasilitas)
                create_beds = building.is_asrama and (bed_count > 0)

                with transaction.atomic():
                    new_room = Room.objects.create(
                        building=building,
                        number=formatted_number,
                        key=room_key,
                        status=Room.STATUS_TERSEDIA,
                        bed_count=bed_count if create_beds else 0,
                        single_bed_only=is_single if create_beds else False
                    )
                    if create_beds:
                        if is_single:
                            Bed.objects.create(room=new_room, code='A')
                        elif bed_count > 1:
                            codes = ['A', 'B']
                            for c in codes[:min(bed_count, 2)]:
                                Bed.objects.create(room=new_room, code=c)

                success_msg = f'Berhasil menambahkan ruangan "{new_room.key}" di Gedung {building.name} (Lantai {new_room.floor}).'
                if is_ajax:
                    return JsonResponse({
                        'status': 'ok',
                        'message': success_msg,
                        'room': {
                            'id': new_room.id,
                            'key': new_room.key,
                            'building_id': building.id,
                            'building_name': building.name,
                            'floor': new_room.floor,
                            'label': f"{new_room.key} • Gedung {building.name} (Lantai {new_room.floor})"
                        },
                        'building': {
                            'id': building.id,
                            'name': building.name,
                            'room_type': building.room_type,
                            'is_asrama': building.is_asrama,
                        }
                    })

                messages.success(request, success_msg)
                return redirect('inventory_rooms')

            except Exception as e:
                err_msg = f'Gagal menambahkan gedung/ruangan: {str(e)}'
                if is_ajax:
                    return JsonResponse({'status': 'error', 'message': err_msg}, status=400)
                messages.error(request, err_msg)
                return redirect('inventory_rooms')

        # 8. Hapus Pilihan Penempatan Kamar / Ruangan oleh Admin
        elif action == 'delete_room_location':
            is_ajax = request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.POST.get('is_ajax') == '1'
            if not is_admin:
                if is_ajax:
                    return JsonResponse({'status': 'error', 'message': 'Akses ditolak: Hanya Admin yang dapat menghapus pilihan ruangan.'}, status=403)
                messages.error(request, 'Akses ditolak: Hanya Admin yang dapat menghapus pilihan ruangan.')
                return redirect('inventory_rooms')

            del_room_id = request.POST.get('room_id', '').strip()
            if not del_room_id or not del_room_id.isdigit():
                err_msg = 'Pilih kamar/ruangan yang valid untuk dihapus.'
                if is_ajax:
                    return JsonResponse({'status': 'error', 'message': err_msg}, status=400)
                messages.error(request, err_msg)
                return redirect('inventory_rooms')

            room = Room.objects.filter(pk=del_room_id).select_related('building').first()
            if not room:
                err_msg = 'Kamar/ruangan yang dipilih tidak ditemukan.'
                if is_ajax:
                    return JsonResponse({'status': 'error', 'message': err_msg}, status=404)
                messages.error(request, err_msg)
                return redirect('inventory_rooms')

            # PROTEKSI: Kamar Asrama tidak boleh dihapus dari menu Inventaris!
            CORE_BUILDINGS = {'Gatotkaca', 'Arjuna', 'Kresna', 'Janoko', 'Abimanyu', 'Tetuko'}
            if room.building.is_asrama or room.building.name in CORE_BUILDINGS:
                err_msg = f"Kamar '{room.key}' adalah kamar asrama yang terdaftar pada sistem Mapping Room. Kamar asrama tidak dapat dihapus melalui menu Inventaris."
                if is_ajax:
                    return JsonResponse({'status': 'error', 'message': err_msg}, status=400)
                messages.error(request, err_msg)
                return redirect('inventory_rooms')

            # Cek status okupansi penghuni aktif
            if room.status == Room.STATUS_TERISI or room.beds.filter(is_occupied=True).exists():
                err_msg = f"Kamar/Ruangan '{room.key}' sedang terisi penghuni. Lakukan checkout terlebih dahulu sebelum menghapus."
                if is_ajax:
                    return JsonResponse({'status': 'error', 'message': err_msg}, status=400)
                messages.error(request, err_msg)
                return redirect('inventory_rooms')

            # Cek reservasi aktif
            from bookings.models import Reservation
            has_active_rsv = Reservation.objects.filter(
                room=room,
                status__in=['Menunggu', 'Sudah Dikonfirmasi']
            ).exists()
            if has_active_rsv:
                err_msg = f"Kamar/Ruangan '{room.key}' memiliki reservasi aktif sehingga belum dapat dihapus."
                if is_ajax:
                    return JsonResponse({'status': 'error', 'message': err_msg}, status=400)
                messages.error(request, err_msg)
                return redirect('inventory_rooms')

            try:
                building = room.building
                room_key = room.key
                room_id_deleted = room.id
                building_id = building.id
                building_name = building.name

                with transaction.atomic():
                    # Hapus kamar (barang inventaris dengan room ini otomatis ter-set room=NULL / Gudang Umum)
                    room.delete()

                    # Jika gedung inventaris (bukan asrama) tidak memiliki ruangan lagi, hapus juga gedungnya
                    deleted_building = False
                    if not building.is_asrama and building.name not in CORE_BUILDINGS and building.rooms.count() == 0:
                        building.delete()
                        deleted_building = True

                success_msg = f"Pilihan ruangan '{room_key}' berhasil dihapus dari inventaris."
                if is_ajax:
                    return JsonResponse({
                        'status': 'ok',
                        'message': success_msg,
                        'deleted_room_id': room_id_deleted,
                        'deleted_room_key': room_key,
                        'deleted_building': deleted_building,
                        'deleted_building_id': building_id if deleted_building else None,
                        'deleted_building_name': building_name if deleted_building else None,
                    })

                messages.success(request, success_msg)
                return redirect('inventory_rooms')

            except Exception as e:
                err_msg = f'Gagal menghapus ruangan: {str(e)}'
                if is_ajax:
                    return JsonResponse({'status': 'error', 'message': err_msg}, status=400)
                messages.error(request, err_msg)
                return redirect('inventory_rooms')

        # 9. Hapus Gedung Inventaris oleh Admin
        elif action == 'delete_building_location':
            is_ajax = request.headers.get('x-requested-with') == 'XMLHttpRequest' or request.POST.get('is_ajax') == '1'
            if not is_admin:
                if is_ajax:
                    return JsonResponse({'status': 'error', 'message': 'Akses ditolak: Hanya Admin yang dapat menghapus gedung.'}, status=403)
                messages.error(request, 'Akses ditolak: Hanya Admin yang dapat menghapus gedung.')
                return redirect('inventory_rooms')

            del_bldg_id = request.POST.get('building_id', '').strip()
            if not del_bldg_id or not del_bldg_id.isdigit():
                err_msg = 'Pilih gedung inventaris yang valid untuk dihapus.'
                if is_ajax:
                    return JsonResponse({'status': 'error', 'message': err_msg}, status=400)
                messages.error(request, err_msg)
                return redirect('inventory_rooms')

            bldg = Building.objects.filter(pk=del_bldg_id).first()
            if not bldg:
                err_msg = 'Gedung tidak ditemukan.'
                if is_ajax:
                    return JsonResponse({'status': 'error', 'message': err_msg}, status=404)
                messages.error(request, err_msg)
                return redirect('inventory_rooms')

            CORE_BUILDINGS = {'Gatotkaca', 'Arjuna', 'Kresna', 'Janoko', 'Abimanyu', 'Tetuko'}
            if bldg.is_asrama or bldg.name in CORE_BUILDINGS:
                err_msg = f"Gedung '{bldg.name}' adalah gedung asrama hunian yang terdaftar pada Mapping Room. Gedung asrama tidak dapat dihapus dari menu Inventaris."
                if is_ajax:
                    return JsonResponse({'status': 'error', 'message': err_msg}, status=400)
                messages.error(request, err_msg)
                return redirect('inventory_rooms')

            try:
                bldg_name = bldg.name
                bldg_id = bldg.id
                deleted_room_ids = list(bldg.rooms.values_list('id', flat=True))

                with transaction.atomic():
                    # Pindahkan barang inventaris di seluruh ruangan gedung ini ke Gudang Umum (room=None)
                    InventoryItem.objects.filter(room__building=bldg).update(room=None)
                    bldg.rooms.all().delete()
                    bldg.delete()

                success_msg = f"Gedung inventaris '{bldg_name}' beserta seluruh pilihan ruangannya berhasil dihapus dari inventaris."
                if is_ajax:
                    return JsonResponse({
                        'status': 'ok',
                        'message': success_msg,
                        'deleted_building_id': bldg_id,
                        'deleted_building_name': bldg_name,
                        'deleted_room_ids': deleted_room_ids,
                    })

                messages.success(request, success_msg)
                return redirect('inventory_rooms')

            except Exception as e:
                err_msg = f'Gagal menghapus gedung: {str(e)}'
                if is_ajax:
                    return JsonResponse({'status': 'error', 'message': err_msg}, status=400)
                messages.error(request, err_msg)
                return redirect('inventory_rooms')

        # 10. Hapus Massal Baris Inventaris Ruangan Berdasarkan Checklist
        elif action == 'bulk_delete':
            is_ajax = (
                request.headers.get('x-requested-with') == 'XMLHttpRequest'
                or request.content_type == 'application/json'
                or request.POST.get('is_ajax') == '1'
            )
            if not can_delete_inventory:
                err_msg = 'Akses ditolak: Anda tidak memiliki hak akses untuk menghapus inventaris ruangan.'
                if is_ajax:
                    return JsonResponse({'status': 'error', 'error': err_msg}, status=403)
                messages.error(request, err_msg)
                return _redirect_inventory_rooms_preserving_filters(request)

            raw_ids = []
            if request.content_type == 'application/json' and request.body:
                try:
                    body_data = json.loads(request.body.decode('utf-8'))
                    if isinstance(body_data, dict):
                        raw_ids = body_data.get('item_ids') or body_data.get('ids') or []
                except Exception:
                    raw_ids = []
            if not raw_ids:
                raw_ids = request.POST.getlist('item_ids') or request.POST.getlist('item_ids[]') or request.POST.getlist('ids')
            if len(raw_ids) == 1 and isinstance(raw_ids[0], str) and ',' in raw_ids[0]:
                raw_ids = [x.strip() for x in raw_ids[0].split(',') if x.strip()]

            clean_ids = []
            for val in raw_ids:
                try:
                    clean_ids.append(int(val))
                except (ValueError, TypeError):
                    continue
            clean_ids = list(dict.fromkeys(clean_ids))

            if not clean_ids:
                err_msg = 'Silakan ceklist minimal satu baris inventaris yang ingin dihapus.'
                if is_ajax:
                    return JsonResponse({'status': 'error', 'error': err_msg}, status=400)
                messages.warning(request, err_msg)
                return _redirect_inventory_rooms_preserving_filters(request)

            with transaction.atomic():
                qs_to_delete = InventoryItem.objects.filter(id__in=clean_ids)
                deleted_count = qs_to_delete.count()
                if deleted_count == 0:
                    err_msg = 'Data inventaris yang dipilih tidak ditemukan atau sudah dihapus.'
                    if is_ajax:
                        return JsonResponse({'status': 'error', 'error': err_msg}, status=404)
                    messages.warning(request, err_msg)
                    return _redirect_inventory_rooms_preserving_filters(request)
                qs_to_delete.delete()

            try:
                ChangeStamp.bump('inventory')
            except Exception:
                pass

            success_msg = f'Berhasil menghapus {deleted_count} baris inventaris fasilitas & perlengkapan kamar.'
            messages.success(request, success_msg)
            if is_ajax:
                return JsonResponse({
                    'status': 'ok',
                    'success': True,
                    'deleted_count': deleted_count,
                    'message': success_msg,
                })
            return _redirect_inventory_rooms_preserving_filters(request)

    # Filter parameters
    q = (request.POST.get('q', '') if request.method == 'POST' else request.GET.get('q', '')).strip()
    building_id = request.GET.get('building')
    room_id = request.GET.get('room')
    condition = request.GET.get('condition', '')

    # Filter items: barang tanpa ruangan, atau dari gedung asrama aktif (visible=True), atau dari gedung inventaris non-asrama (is_asrama=False)
    valid_building_q = Q(is_asrama=False) | Q(visible=True)
    valid_room_building_q = Q(room__building__is_asrama=False) | Q(room__building__visible=True)

    items_qs = InventoryItem.objects.select_related('room', 'room__building').filter(
        Q(room__isnull=True) | valid_room_building_q
    )
    items_qs = _apply_inventory_room_filters(
        items_qs,
        q=q,
        building_id=building_id,
        room_id=room_id,
        condition=condition,
    )

    # Summary Statistics (Menyesuaikan filter yang diterapkan)
    kpis = _compute_inventory_room_kpis(items_qs)
    total_items = kpis['total_items']
    total_qty = kpis['total_qty']
    total_good = kpis['total_good']
    total_damaged = kpis['total_damaged']
    total_rooms = kpis['total_rooms']

    # Auto-heal: pastikan setiap gedung aktif/inventaris yang belum memiliki Room tetap muncul di dropdown Penempatan Kamar / Ruangan
    for orphan_b in Building.objects.filter(valid_building_q, rooms__isnull=True):
        default_key = orphan_b.name[:50]
        if Room.objects.filter(key=default_key).exists():
            default_key = f"{orphan_b.name}-Lt1"[:50]
        if not Room.objects.filter(key=default_key).exists():
            Room.objects.create(
                building=orphan_b,
                number='Lantai 1',
                key=default_key,
                status=Room.STATUS_TERSEDIA,
                bed_count=0,
                single_bed_only=False
            )

    buildings = Building.objects.filter(valid_building_q).order_by('order', 'name')
    rooms = Room.objects.filter(Q(building__is_asrama=False) | Q(building__visible=True)).select_related('building').order_by('building__order', 'number')

    # Ambil jenis barang master untuk dropdown
    item_types = RoomItemType.get_active_types()
    all_item_types = RoomItemType.objects.all().order_by('order', 'name') if is_admin else []

    context = {
        'items': items_qs,
        'buildings': buildings,
        'rooms': rooms,
        'item_types': item_types,
        'all_item_types': all_item_types,
        'is_admin': is_admin,
        'can_delete': can_delete_inventory,
        'selected_building': building_id,
        'selected_room': room_id,
        'selected_condition': condition,
        'search_query': q,
        'total_items': total_items,
        'total_qty': total_qty,
        'total_good': total_good,
        'total_damaged': total_damaged,
        'total_rooms': total_rooms,
    }
    return render(request, 'info/inventory_rooms.html', context)


@login_required
def inventory_room_delete_view(request, pk):
    """
    Hapus inventaris ruangan (satuan) dengan tetap mempertahankan filter halaman aktif.
    """
    is_admin = bool(
        request.user.is_superuser
        or str(getattr(request.user, 'role', '')).lower() == 'admin'
        or getattr(request.user, 'is_admin', False)
    )
    can_delete_inventory = bool(is_admin or can_do(request.user, 'tbl_inventory_rooms', 'delete'))
    if request.method == 'POST':
        if not can_delete_inventory:
            messages.error(request, 'Akses ditolak: Anda tidak memiliki hak akses untuk menghapus inventaris ruangan.')
            return _redirect_inventory_rooms_preserving_filters(request)
        item = get_object_or_404(InventoryItem, pk=pk)
        name = item.item_name
        item.delete()
        try:
            ChangeStamp.bump('inventory')
        except Exception:
            pass
        messages.success(request, f'Inventaris "{name}" berhasil dihapus.')
    return _redirect_inventory_rooms_preserving_filters(request)


def _role_can_manage_household_stock_in(role_code, cache=None):
    if str(role_code).lower() == 'admin':
        return True
    return (
        get_role_view_permission(role_code, 'inventory_household', cache=cache)
        and get_role_view_permission(role_code, 'household_stock_in', cache=cache)
        and get_role_action_permission(role_code, 'household_stock_in', 'add', cache=cache)
        and get_role_action_permission(role_code, 'inventory_household', 'add', cache=cache)
        and get_role_action_permission(role_code, 'tbl_inventory_household', 'add', cache=cache)
    )


def _can_manage_household_stock_in(user, cache=None):
    if not user or not user.is_authenticated:
        return False
    if user.is_superuser or str(getattr(user, 'role', '')).lower() == 'admin':
        return True
    role = getattr(user, 'role', '')
    return _role_can_manage_household_stock_in(role, cache=cache)


@login_required
def inventory_household_view(request):
    """
    Submenu: Barang Rumah Tangga.
    Memantau Stok Aktual, Stok Menipis, Stok Habis, Input Barang Masuk,
    serta Form Pengambilan Barang Keluar.
    """
    is_household_admin = (
        request.user.is_superuser
        or str(getattr(request.user, 'role', '')).lower() == 'admin'
    )

    if request.method == 'POST' and request.POST.get('action') == 'update_stock_in_access':
        if not is_household_admin:
            messages.error(request, 'Akses ditolak: Hanya Admin yang dapat mengatur kontrol akses fitur ini.')
            return redirect('inventory_household')

        allowed_roles = set(
            request.POST.getlist('allowed_roles[]')
            or request.POST.getlist('allowed_roles')
        )
        with transaction.atomic():
            for r_code, _r_label in User.ROLE_CHOICES:
                if r_code == 'Admin':
                    continue
                is_allowed = r_code in allowed_roles
                MenuPermission.objects.update_or_create(
                    role=r_code,
                    menu_key='household_stock_in',
                    defaults={'level': 0, 'custom_allowed': is_allowed}
                )
                ActionPermission.objects.update_or_create(
                    role=r_code,
                    menu_key='household_stock_in',
                    action='add',
                    defaults={'allowed': is_allowed}
                )
                if is_allowed:
                    MenuPermission.objects.update_or_create(
                        role=r_code,
                        menu_key='inventory_household',
                        defaults={'level': 0, 'custom_allowed': True}
                    )
                    ActionPermission.objects.update_or_create(
                        role=r_code,
                        menu_key='inventory_household',
                        action='add',
                        defaults={'allowed': True}
                    )
                    ActionPermission.objects.update_or_create(
                        role=r_code,
                        menu_key='tbl_inventory_household',
                        action='add',
                        defaults={'allowed': True}
                    )
        try:
            ChangeStamp.bump('sync')
        except Exception:
            pass
        messages.success(
            request,
            'Kontrol akses "Tambah Barang Baru & Input Barang Masuk" berhasil diperbarui!'
        )
        return redirect('inventory_household')

    perm_cache = build_permission_cache()
    can_manage_stock_in = _can_manage_household_stock_in(request.user, cache=perm_cache)
    stock_in_role_access = []
    if is_household_admin:
        for r_code, r_label in User.ROLE_CHOICES:
            if r_code == 'Admin':
                continue
            stock_in_role_access.append({
                'code': r_code,
                'label': r_label,
                'allowed': _role_can_manage_household_stock_in(r_code, cache=perm_cache),
            })

    all_items = list(HouseholdItem.objects.prefetch_related('incoming_records', 'outgoing_records').all())

    # KPI Aggregation
    total_items = len(all_items)
    total_actual_stock = 0
    count_habis = 0
    count_menipis = 0
    count_aman = 0

    enriched_items = []
    for item in all_items:
        current_stock = item.current_stock
        status = item.stock_status
        if status == 'Habis':
            count_habis += 1
        elif status == 'Menipis':
            count_menipis += 1
        else:
            count_aman += 1

        if current_stock > 0:
            total_actual_stock += current_stock

        photo_url = ''
        if item.photo:
            try:
                photo_url = item.photo.url
            except Exception:
                photo_url = ''

        enriched_items.append({
            'obj': item,
            'photo_url': photo_url,
            'current_stock': current_stock,
            'stock_status': status,
            'total_in': item.total_in,
            'total_out': item.total_out,
        })

    # Filters
    status_filter = request.GET.get('status', 'all')
    category_filter = request.GET.get('category', '')
    q = request.GET.get('q', '').strip().lower()

    filtered_items = []
    for entry in enriched_items:
        item = entry['obj']
        if status_filter == 'habis' and entry['stock_status'] != 'Habis':
            continue
        elif status_filter == 'menipis' and entry['stock_status'] != 'Menipis':
            continue
        elif status_filter == 'aman' and entry['stock_status'] != 'Aman':
            continue

        if category_filter and item.category != category_filter:
            continue

        if q and (q not in item.name.lower() and q not in item.description.lower()):
            continue

        filtered_items.append(entry)

    # Recent Transactions
    stock_out_list = HouseholdStockOut.objects.select_related('item', 'recorded_by').order_by('-date', '-created_at')[:100]
    stock_in_list = HouseholdStockIn.objects.select_related('item', 'recorded_by').order_by('-date', '-created_at')[:100]

    # Dropdown items for stock out (only items that exist in catalog)
    dropdown_items = sorted(enriched_items, key=lambda x: x['obj'].name)

    context = {
        'items': filtered_items,
        'dropdown_items': dropdown_items,
        'total_items': total_items,
        'total_actual_stock': total_actual_stock,
        'count_habis': count_habis,
        'count_menipis': count_menipis,
        'count_aman': count_aman,
        'status_filter': status_filter,
        'category_filter': category_filter,
        'search_query': q,
        'categories': HouseholdItem.CATEGORY_CHOICES,
        'units': HouseholdItem.UNIT_CHOICES,
        'stock_out_list': stock_out_list,
        'stock_in_list': stock_in_list,
        'today': timezone.localdate().isoformat(),
        'can_manage_stock_in': can_manage_stock_in,
        'is_household_admin': is_household_admin,
        'stock_in_role_access': stock_in_role_access,
    }
    return render(request, 'info/household.html', context)


@login_required
def household_stock_in_view(request):
    """
    Proses input barang rumah tangga masuk (mendukung multi-input restock maupun tambah barang baru).
    """
    if not _can_manage_household_stock_in(request.user):
        messages.error(
            request,
            'Akses ditolak: Anda tidak memiliki izin akses untuk fitur "Tambah Barang Baru dan Input Barang Masuk".'
        )
        return redirect('inventory_household')

    if request.method == 'POST':
        mode = request.POST.get('mode', '').strip().lower()
        date = request.POST.get('date') or timezone.localdate()
        source_origin = request.POST.get('source_origin', '').strip()
        notes = request.POST.get('notes', '').strip()

        # Multi-input untuk Tambah Barang Baru
        names = request.POST.getlist('new_name[]') or request.POST.getlist('new_name') or request.POST.getlist('name')
        item_ids = request.POST.getlist('restock_item_id[]') or request.POST.getlist('restock_item_id') or request.POST.getlist('item_id[]') or request.POST.getlist('item_id')

        # Auto-detect mode if needed
        if not mode:
            if any(n.strip() for n in names):
                mode = 'new'
            elif any(str(i).strip() for i in item_ids):
                mode = 'existing'
            else:
                mode = 'new'
        elif mode != 'new' and not any(str(i).strip() for i in item_ids) and any(n.strip() for n in names):
            mode = 'new'

        if mode == 'update_item':
            target_id = request.POST.get('item_id', '').strip()
            item = HouseholdItem.objects.filter(pk=target_id).first() if target_id.isdigit() else None
            if not item:
                messages.error(request, 'Gagal: Data barang rumah tangga tidak ditemukan.')
                return redirect('inventory_household')

            new_name = request.POST.get('name', '').strip()
            if new_name and new_name != item.name:
                if HouseholdItem.objects.filter(name=new_name).exclude(pk=item.pk).exists():
                    messages.error(request, f'Gagal: Nama barang "{new_name}" sudah digunakan.')
                    return redirect('inventory_household')
                item.name = new_name

            cat = request.POST.get('category', '').strip()
            if cat:
                item.category = cat
            unit = request.POST.get('unit', '').strip()
            if unit:
                item.unit = unit
            raw_min = request.POST.get('min_stock', '').strip()
            if raw_min != '':
                try:
                    item.min_stock = max(0, int(raw_min))
                except (ValueError, TypeError):
                    pass
            if 'description' in request.POST:
                item.description = request.POST.get('description', '').strip()

            remove_photo = str(request.POST.get('remove_photo', '')).lower() in ('1', 'true', 'yes', 'on')
            uploaded_photo = request.FILES.get('photo')
            if uploaded_photo:
                item.photo = uploaded_photo
            elif remove_photo and item.photo:
                try:
                    item.photo.delete(save=False)
                except Exception:
                    pass
                item.photo = None

            item.save()
            messages.success(request, f'Foto & informasi produk "{item.name}" berhasil diperbarui!')
            return redirect('inventory_household')

        elif mode == 'new':
            categories = request.POST.getlist('new_category[]') or request.POST.getlist('new_category') or request.POST.getlist('category')
            units = request.POST.getlist('new_unit[]') or request.POST.getlist('new_unit') or request.POST.getlist('unit')
            min_stocks = request.POST.getlist('new_min_stock[]') or request.POST.getlist('new_min_stock') or request.POST.getlist('min_stock')
            descriptions = request.POST.getlist('new_description[]') or request.POST.getlist('new_description') or request.POST.getlist('description')
            quantities = request.POST.getlist('new_quantity[]') or request.POST.getlist('new_quantity') or request.POST.getlist('quantity')
            row_indices = request.POST.getlist('new_row_index[]') or request.POST.getlist('new_row_index')
            photos_list = request.FILES.getlist('new_photo[]') or request.FILES.getlist('new_photo')
            single_photo = request.FILES.get('photo')

            rows_to_save = []
            for i, name_val in enumerate(names):
                name = str(name_val).strip()
                if not name:
                    continue
                cat = categories[i] if i < len(categories) else 'Kebersihan'
                unit = units[i] if i < len(units) else 'pcs'
                try:
                    min_s = int(min_stocks[i]) if i < len(min_stocks) else 5
                except (ValueError, TypeError):
                    min_s = 5
                desc = descriptions[i].strip() if i < len(descriptions) else ''
                try:
                    qty = int(quantities[i]) if i < len(quantities) else 0
                except (ValueError, TypeError):
                    qty = 0

                photo_file = None
                if i < len(row_indices) and str(row_indices[i]).strip() != '':
                    photo_file = request.FILES.get(f"new_photo_{str(row_indices[i]).strip()}")
                if not photo_file:
                    photo_file = request.FILES.get(f"new_photo_{i}")
                if not photo_file and i < len(photos_list):
                    photo_file = photos_list[i]
                if not photo_file and len(names) == 1 and single_photo:
                    photo_file = single_photo

                rows_to_save.append((name, cat, unit, min_s, desc, qty, photo_file))

            if not rows_to_save:
                messages.error(request, 'Gagal: Silakan isi minimal satu nama barang baru.')
                return redirect('inventory_household')

            created_count = 0
            with transaction.atomic():
                for name, cat, unit, min_s, desc, qty, photo_file in rows_to_save:
                    item, created = HouseholdItem.objects.get_or_create(
                        name=name,
                        defaults={
                            'category': cat,
                            'unit': unit,
                            'min_stock': min_s,
                            'description': desc,
                        }
                    )
                    if not created:
                        item.category = cat
                        item.unit = unit
                        item.min_stock = min_s
                        if desc:
                            item.description = desc
                        if photo_file:
                            item.photo = photo_file
                        item.save()
                    else:
                        if photo_file:
                            item.photo = photo_file
                            item.save()
                        created_count += 1

                    if qty > 0:
                        HouseholdStockIn.objects.create(
                            item=item,
                            quantity=qty,
                            date=date,
                            source_origin=source_origin or 'Stok Awal Pengadaan',
                            notes=notes,
                            recorded_by=request.user
                        )

            if len(rows_to_save) == 1:
                name, _, unit, _, _, qty, _ = rows_to_save[0]
                messages.success(request, f'Barang baru "{name}" ({unit}) berhasil disimpan ke katalog!')
            else:
                messages.success(request, f'Berhasil mendaftarkan {len(rows_to_save)} barang baru ke katalog ({created_count} baru).')

        else:
            # Multi-input untuk Restock Barang Terdaftar
            quantities = request.POST.getlist('restock_quantity[]') or request.POST.getlist('restock_quantity') or request.POST.getlist('quantity[]') or request.POST.getlist('quantity')

            rows_to_restock = []
            for i, i_id in enumerate(item_ids):
                i_id_str = str(i_id).strip()
                if not i_id_str:
                    continue
                try:
                    qty = int(quantities[i]) if i < len(quantities) else 0
                except (ValueError, TypeError):
                    qty = 0
                if qty <= 0:
                    continue
                item = HouseholdItem.objects.filter(pk=i_id_str).first()
                if item:
                    rows_to_restock.append((item, qty))

            if not rows_to_restock:
                messages.error(request, 'Gagal: Silakan pilih minimal satu barang dan tentukan jumlah masuk (> 0).')
                return redirect('inventory_household')

            with transaction.atomic():
                for item, qty in rows_to_restock:
                    HouseholdStockIn.objects.create(
                        item=item,
                        quantity=qty,
                        date=date,
                        source_origin=source_origin or 'Pengadaan Rutin',
                        notes=notes,
                        recorded_by=request.user
                    )

            if len(rows_to_restock) == 1:
                item, qty = rows_to_restock[0]
                messages.success(request, f'Restock barang "{item.name}" (+{qty} {item.unit}) berhasil dicatat!')
            else:
                messages.success(request, f'Restock masuk untuk {len(rows_to_restock)} jenis barang berhasil dicatat!')

    return redirect('inventory_household')


@login_required
def household_stock_out_view(request):
    """
    Proses Form Pengambilan Barang Rumah Tangga (Mendukung Multi-Input Barang Sekaligus).
    Input: Daftar Nama Barang & Jumlah, Alokasi, dan Nama Pengambil.
    """
    if request.method == 'POST':
        allocation = request.POST.get('allocation', '').strip()
        recipient_name = request.POST.get('recipient_name', '').strip()
        date = request.POST.get('date') or timezone.localdate()
        notes = request.POST.get('notes', '').strip()

        if not allocation:
            messages.error(request, 'Gagal: Alokasi / penempatan barang wajib diisi.')
            return redirect('inventory_household')

        if not recipient_name:
            messages.error(request, 'Gagal: Nama pengambil barang wajib diisi.')
            return redirect('inventory_household')

        item_ids = request.POST.getlist('item_id[]') or request.POST.getlist('item_id')
        quantity_strs = request.POST.getlist('quantity[]') or request.POST.getlist('quantity')

        # Filter out empty rows
        rows_to_process = []
        for raw_id, raw_qty in zip(item_ids, quantity_strs):
            raw_id = str(raw_id).strip()
            if not raw_id:
                continue
            try:
                qty = int(raw_qty)
            except (ValueError, TypeError):
                qty = 0
            if qty <= 0:
                messages.error(request, 'Gagal: Kuantitas barang yang diambil harus lebih dari 0.')
                return redirect('inventory_household')
            rows_to_process.append((raw_id, qty))

        if not rows_to_process:
            messages.error(request, 'Gagal: Silakan pilih minimal satu barang yang akan diambil.')
            return redirect('inventory_household')

        # Aggregate quantities by item_id to check against current_stock
        requested_totals = {}
        for i_id, qty in rows_to_process:
            requested_totals[i_id] = requested_totals.get(i_id, 0) + qty

        # Validate existence & stock for each item
        items_map = {}
        for i_id, total_qty in requested_totals.items():
            item = HouseholdItem.objects.filter(pk=i_id).first()
            if not item:
                messages.error(request, f'Gagal: Data barang dengan ID {i_id} tidak ditemukan.')
                return redirect('inventory_household')
            items_map[i_id] = item
            current_stock = item.current_stock
            if total_qty > current_stock:
                messages.error(
                    request,
                    f'Gagal: Permintaan pengambilan total {total_qty} {item.unit} melebihi sisa stok aktual "{item.name}" '
                    f'(Stok tersedia: {current_stock} {item.unit}). Transaksi dibatalkan.'
                )
                return redirect('inventory_household')

        # All valid: perform atomic save
        with transaction.atomic():
            saved_records = []
            for i_id, qty in rows_to_process:
                item = items_map[i_id]
                rec = HouseholdStockOut.objects.create(
                    item=item,
                    quantity=qty,
                    date=date,
                    allocation=allocation,
                    recipient_name=recipient_name,
                    notes=notes,
                    recorded_by=request.user
                )
                saved_records.append(rec)

        if len(saved_records) == 1:
            rec = saved_records[0]
            messages.success(
                request,
                f'Pengambilan barang "{rec.item.name}" sebanyak {rec.quantity} {rec.item.unit} '
                f'untuk alokasi "{allocation}" oleh "{recipient_name}" berhasil dicatat!'
            )
        else:
            messages.success(
                request,
                f'Pengambilan {len(saved_records)} jenis barang untuk alokasi "{allocation}" '
                f'oleh "{recipient_name}" berhasil dicatat!'
            )

    return redirect('inventory_household')


@login_required
def inventory_view(request):
    """
    Redirect / alias backwards-compatible untuk Inventaris.
    """
    return redirect('inventory_rooms')


@login_required
def overtime_view(request):
    """
    Laporan Lembur Petugas.
    """
    if request.method == 'POST':
        date = request.POST.get('date')
        hours = request.POST.get('hours')
        reason = request.POST.get('reason')

        OvertimeReport.objects.create(
            officer=request.user,
            date=date,
            hours=hours,
            reason=reason
        )
        messages.success(request, 'Laporan lembur berhasil disimpan!')
        return redirect('overtime_reports')

    reports = OvertimeReport.objects.filter(officer=request.user) if request.user.role != 'Admin' else OvertimeReport.objects.all()
    return render(request, 'info/overtime.html', {'reports': reports})


def _parse_need_date(raw_val):
    if not raw_val:
        return None
    try:
        return datetime.strptime(str(raw_val).strip()[:10], '%Y-%m-%d').date()
    except (ValueError, TypeError):
        return None


def _get_filtered_need_reports(request):
    """Mengambil queryset NeedReport terfilter berdasarkan periode tanggal, urgensi, dan kata kunci."""
    date_from_str = (request.GET.get('date_from') or '').strip()
    date_to_str = (request.GET.get('date_to') or '').strip()
    urgency_filter = (request.GET.get('urgency') or '').strip()
    search_q = (request.GET.get('q') or '').strip()

    date_from = _parse_need_date(date_from_str)
    date_to = _parse_need_date(date_to_str)
    if date_from and date_to and date_from > date_to:
        date_from, date_to = date_to, date_from
        date_from_str = date_from.strftime('%Y-%m-%d')
        date_to_str = date_to.strftime('%Y-%m-%d')

    qs = NeedReport.objects.select_related('officer').all().order_by('-created_at')
    tz = timezone.get_current_timezone()
    if date_from:
        start_dt = timezone.make_aware(datetime.combine(date_from, dt_time.min), tz)
        qs = qs.filter(created_at__gte=start_dt)
    if date_to:
        end_dt = timezone.make_aware(datetime.combine(date_to, dt_time.max), tz)
        qs = qs.filter(created_at__lte=end_dt)
    if urgency_filter in ('Biasa', 'Penting', 'Darurat'):
        qs = qs.filter(urgency=urgency_filter)
    else:
        urgency_filter = ''
    if search_q:
        qs = qs.filter(
            Q(item_name__icontains=search_q)
            | Q(reason__icontains=search_q)
            | Q(officer__username__icontains=search_q)
            | Q(officer__full_name__icontains=search_q)
        )

    return qs, {
        'date_from': date_from,
        'date_to': date_to,
        'date_from_str': date_from.strftime('%Y-%m-%d') if date_from else '',
        'date_to_str': date_to.strftime('%Y-%m-%d') if date_to else '',
        'urgency_filter': urgency_filter,
        'search_q': search_q,
    }


def _need_reports_redirect_url(request):
    params = []
    df = (request.POST.get('date_from') or request.GET.get('date_from') or '').strip()
    dt = (request.POST.get('date_to') or request.GET.get('date_to') or '').strip()
    if _parse_need_date(df):
        params.append(f"date_from={df}")
    if _parse_need_date(dt):
        params.append(f"date_to={dt}")
    if params:
        return f"/informasi/kebutuhan/?{'&'.join(params)}"
    return 'need_reports'


@login_required
def need_report_view(request):
    """
    Laporan Kebutuhan Asrama BP3 Curug.
    Mendukung multiple usulan barang/kebutuhan dalam satu formulir,
    pencarian cepat, filter periode tanggal & urgensi, KPI summary,
    export PDF/Excel, edit, hapus tunggal, serta hapus massal (checklist).
    """
    is_admin = request.user.is_superuser or getattr(request.user, 'role', '') == 'Admin'

    if request.method == 'POST':
        action = request.POST.get('action')

        # 1a. Hapus massal berdasarkan baris yang di-checklist
        if action == 'bulk_delete':
            raw_ids = request.POST.getlist('selected_ids[]') or request.POST.getlist('selected_ids')
            clean_ids = []
            for rid in raw_ids:
                try:
                    clean_ids.append(int(rid))
                except (ValueError, TypeError):
                    continue

            if not clean_ids:
                messages.warning(request, 'Tidak ada baris usulan yang dipilih untuk dihapus.')
                return redirect(_need_reports_redirect_url(request))

            target_qs = NeedReport.objects.filter(id__in=clean_ids)
            if not is_admin:
                allowed_qs = target_qs.filter(officer=request.user)
                skipped = target_qs.count() - allowed_qs.count()
            else:
                allowed_qs = target_qs
                skipped = 0

            deleted_count = allowed_qs.count()
            if deleted_count > 0:
                allowed_qs.delete()
                if skipped > 0:
                    messages.success(
                        request,
                        f'Berhasil menghapus {deleted_count} usulan kebutuhan ({skipped} usulan milik petugas lain dilewati).'
                    )
                else:
                    messages.success(request, f'Berhasil menghapus {deleted_count} usulan kebutuhan terpilih.')
            else:
                messages.error(request, 'Anda tidak memiliki hak untuk menghapus usulan yang dipilih.')
            return redirect(_need_reports_redirect_url(request))

        # 1b. Hapus usulan barang tunggal
        if action == 'delete':
            report_id = request.POST.get('report_id')
            report = get_object_or_404(NeedReport, id=report_id)
            if is_admin or report.officer == request.user:
                deleted_name = report.item_name
                report.delete()
                messages.success(request, f'Usulan kebutuhan "{deleted_name}" berhasil dihapus.')
            else:
                messages.error(request, 'Anda tidak memiliki hak untuk menghapus usulan ini.')
            return redirect(_need_reports_redirect_url(request))

        # 2. Edit usulan barang
        if action == 'edit':
            report_id = request.POST.get('report_id')
            report = get_object_or_404(NeedReport, id=report_id)
            if is_admin or report.officer == request.user:
                item_name = request.POST.get('item_name', '').strip()
                if item_name:
                    report.item_name = item_name
                    try:
                        report.quantity = max(1, int(request.POST.get('quantity', 1)))
                    except (ValueError, TypeError):
                        pass
                    urgency = request.POST.get('urgency', 'Biasa')
                    if urgency in ['Biasa', 'Penting', 'Darurat']:
                        report.urgency = urgency
                    report.reason = request.POST.get('reason', '').strip() or report.reason
                    report.save()
                    messages.success(request, f'Usulan kebutuhan "{report.item_name}" berhasil diperbarui!')
                else:
                    messages.error(request, 'Nama barang tidak boleh kosong.')
            else:
                messages.error(request, 'Anda tidak memiliki hak untuk mengubah usulan ini.')
            return redirect(_need_reports_redirect_url(request))

        # 3. Tambah usulan (Mendukung Multiple Usulan Barang / Kebutuhan)
        names = request.POST.getlist('item_name[]') or request.POST.getlist('item_name')
        qtys = request.POST.getlist('quantity[]') or request.POST.getlist('quantity')
        urgencies = request.POST.getlist('urgency[]') or request.POST.getlist('urgency')
        reasons = request.POST.getlist('reason[]') or request.POST.getlist('reason')
        general_reason = request.POST.get('general_reason', '').strip()

        items_to_create = []
        for idx, raw_name in enumerate(names):
            nm = str(raw_name or '').strip()
            if not nm:
                continue
            raw_qty = qtys[idx] if idx < len(qtys) else 1
            try:
                qty = max(1, int(raw_qty or 1))
            except (ValueError, TypeError):
                qty = 1

            urg = urgencies[idx] if idx < len(urgencies) else 'Biasa'
            if urg not in ['Biasa', 'Penting', 'Darurat']:
                urg = 'Biasa'

            rsn = reasons[idx].strip() if idx < len(reasons) and reasons[idx] else ''
            if not rsn:
                rsn = general_reason or 'Kebutuhan sarana/prasarana fasilitas operasional.'

            items_to_create.append(
                NeedReport(
                    officer=request.user,
                    item_name=nm,
                    quantity=qty,
                    urgency=urg,
                    reason=rsn
                )
            )

        if items_to_create:
            with transaction.atomic():
                NeedReport.objects.bulk_create(items_to_create)
            count = len(items_to_create)
            if count == 1:
                messages.success(request, f'Usulan kebutuhan "{items_to_create[0].item_name}" berhasil dikirim!')
            else:
                messages.success(request, f'Berhasil mengirim {count} usulan barang / kebutuhan fasilitas!')
        else:
            messages.warning(request, 'Tidak ada usulan barang yang dikirim. Pastikan minimal satu nama barang diisi.')

        return redirect(_need_reports_redirect_url(request))

    reports, filters_meta = _get_filtered_need_reports(request)

    # Summary KPI (mengikuti periode tanggal yang dipilih)
    total_reports = reports.count()
    total_units = sum(r.quantity for r in reports)
    darurat_count = sum(1 for r in reports if r.urgency == 'Darurat')
    penting_count = sum(1 for r in reports if r.urgency == 'Penting')
    biasa_count = sum(1 for r in reports if r.urgency == 'Biasa')
    has_deletable_rows = is_admin or any(r.officer_id == request.user.id for r in reports)

    # Auto-suggestions barang dari inventaris, barang RT, dan riwayat usulan
    inv_names = list(InventoryItem.objects.values_list('item_name', flat=True).distinct())
    hh_names = list(HouseholdItem.objects.values_list('name', flat=True).distinct())
    prev_names = list(NeedReport.objects.values_list('item_name', flat=True).distinct())
    item_suggestions = sorted(set([n.strip() for n in (inv_names + hh_names + prev_names) if n and n.strip()]))

    context = {
        'reports': reports,
        'total_reports': total_reports,
        'total_units': total_units,
        'darurat_count': darurat_count,
        'penting_count': penting_count,
        'biasa_count': biasa_count,
        'item_suggestions': item_suggestions,
        'is_admin': is_admin,
        'has_deletable_rows': has_deletable_rows,
        'date_from': filters_meta['date_from_str'],
        'date_to': filters_meta['date_to_str'],
        'urgency_filter': filters_meta['urgency_filter'],
        'search_q': filters_meta['search_q'],
    }
    return render(request, 'info/needs.html', context)


def _format_need_period_label(filters_meta):
    df = filters_meta.get('date_from')
    dt = filters_meta.get('date_to')
    if df and dt:
        return f"{df.strftime('%d/%m/%Y')} s.d. {dt.strftime('%d/%m/%Y')}"
    if df:
        return f"Mulai {df.strftime('%d/%m/%Y')}"
    if dt:
        return f"Sampai {dt.strftime('%d/%m/%Y')}"
    return "Semua Periode"


@login_required
def need_report_export_pdf_view(request):
    """Export Daftar Usulan Kebutuhan Asrama ke PDF sesuai filter periode tanggal, urgensi, dan pencarian."""
    from xml.sax.saxutils import escape as xml_escape
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_LEFT
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.pdfgen import canvas as rl_canvas
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    reports_qs, filters_meta = _get_filtered_need_reports(request)
    reports = list(reports_qs)
    period_label = _format_need_period_label(filters_meta)

    class NeedReportNumberedCanvas(rl_canvas.Canvas):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self._saved_page_states = []

        def showPage(self):
            self._saved_page_states.append(dict(self.__dict__))
            self._startPage()

        def save(self):
            num_pages = len(self._saved_page_states)
            for state in self._saved_page_states:
                self.__dict__.update(state)
                self._draw_footer(num_pages)
                super().showPage()
            super().save()

        def _draw_footer(self, page_count):
            self.saveState()
            page_w = landscape(A4)[0]
            self.setStrokeColor(colors.HexColor('#CBD5E1'))
            self.setLineWidth(0.5)
            self.line(1.5 * cm, 1.35 * cm, page_w - 1.5 * cm, 1.35 * cm)
            self.setFont('Helvetica', 8)
            self.setFillColor(colors.HexColor('#64748B'))
            self.drawString(1.5 * cm, 0.95 * cm, 'Portal SADEWA - Balai Pendidikan dan Pelatihan Penerbangan (BP3) Curug')
            self.drawRightString(page_w - 1.5 * cm, 0.95 * cm, f'Halaman {self._pageNumber} dari {page_count}')
            self.restoreState()

    buf = io.BytesIO()
    page_size = landscape(A4)
    doc = SimpleDocTemplate(
        buf,
        pagesize=page_size,
        leftMargin=1.5 * cm,
        rightMargin=1.5 * cm,
        topMargin=1.4 * cm,
        bottomMargin=1.8 * cm,
        title='Daftar Usulan Kebutuhan Asrama',
    )
    usable_w = page_size[0] - 3.0 * cm

    styles = getSampleStyleSheet()
    st_title = ParagraphStyle('NRTitle', parent=styles['Normal'], fontName='Helvetica-Bold', fontSize=14, leading=18, alignment=TA_CENTER, textColor=colors.HexColor('#0F172A'))
    st_sub = ParagraphStyle('NRSub', parent=styles['Normal'], fontName='Helvetica', fontSize=9.5, leading=13, alignment=TA_CENTER, textColor=colors.HexColor('#475569'))
    st_th = ParagraphStyle('NRTH', parent=styles['Normal'], fontName='Helvetica-Bold', fontSize=8.5, leading=11, alignment=TA_CENTER, textColor=colors.white)
    st_td = ParagraphStyle('NRTD', parent=styles['Normal'], fontName='Helvetica', fontSize=8.5, leading=11.5, alignment=TA_LEFT, textColor=colors.HexColor('#0F172A'))
    st_td_c = ParagraphStyle('NRTDC', parent=st_td, alignment=TA_CENTER)

    story = [
        Paragraph('DAFTAR USULAN KEBUTUHAN ASRAMA BP3 C', st_title),
        Paragraph('Unit Asrama, Kelas, &amp; Tata Boga — Balai Pendidikan dan Pelatihan Penerbangan Curug', st_sub),
        Spacer(1, 0.2 * cm),
    ]

    meta_parts = [f"Periode: <b>{xml_escape(period_label)}</b>"]
    if filters_meta['urgency_filter']:
        meta_parts.append(f"Urgensi: <b>{xml_escape(filters_meta['urgency_filter'])}</b>")
    if filters_meta['search_q']:
        meta_parts.append(f"Pencarian: <b>{xml_escape(filters_meta['search_q'])}</b>")
    total_units = sum(r.quantity for r in reports)
    meta_parts.append(f"Total Usulan: <b>{len(reports)} item ({total_units} unit)</b>")
    story.append(Paragraph(' &nbsp;|&nbsp; '.join(meta_parts), st_sub))
    story.append(Spacer(1, 0.35 * cm))

    table_data = [[
        Paragraph('NO', st_th),
        Paragraph('TANGGAL', st_th),
        Paragraph('NAMA BARANG / PENGADAAN', st_th),
        Paragraph('JUMLAH', st_th),
        Paragraph('URGENSI', st_th),
        Paragraph('ALASAN KEBUTUHAN', st_th),
        Paragraph('PENGUSUL', st_th),
    ]]

    for idx, r in enumerate(reports, start=1):
        tgl_str = timezone.localtime(r.created_at).strftime('%d/%m/%Y %H:%M') if r.created_at else '-'
        pengusul = (r.officer.full_name or r.officer.username) if r.officer else '-'
        table_data.append([
            Paragraph(str(idx), st_td_c),
            Paragraph(xml_escape(tgl_str), st_td_c),
            Paragraph(f"<b>{xml_escape(r.item_name)}</b>", st_td),
            Paragraph(f"{r.quantity} unit", st_td_c),
            Paragraph(xml_escape(r.urgency), st_td_c),
            Paragraph(xml_escape(r.reason or '-').replace('\n', '<br/>'), st_td),
            Paragraph(xml_escape(pengusul), st_td),
        ])

    if len(table_data) == 1:
        table_data.append([
            Paragraph('-', st_td_c),
            Paragraph('-', st_td_c),
            Paragraph('Tidak ada data usulan kebutuhan sesuai filter.', st_td),
            Paragraph('-', st_td_c),
            Paragraph('-', st_td_c),
            Paragraph('-', st_td),
            Paragraph('-', st_td),
        ])

    col_widths = [
        1.1 * cm,
        3.0 * cm,
        6.2 * cm,
        2.1 * cm,
        2.2 * cm,
        usable_w - (1.1 + 3.0 + 6.2 + 2.1 + 2.2 + 3.6) * cm,
        3.6 * cm,
    ]
    tbl = Table(table_data, colWidths=col_widths, repeatRows=1)
    tbl.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1E3A8A')),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#F8FAFC')]),
        ('GRID', (0, 0), (-1, -1), 0.5, colors.HexColor('#CBD5E1')),
        ('BOX', (0, 0), (-1, -1), 0.8, colors.HexColor('#1E293B')),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('TOPPADDING', (0, 0), (-1, -1), 5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
        ('LEFTPADDING', (0, 0), (-1, -1), 5),
        ('RIGHTPADDING', (0, 0), (-1, -1), 5),
    ]))
    story.append(tbl)

    doc.build(story, canvasmaker=NeedReportNumberedCanvas)
    pdf_bytes = buf.getvalue()
    today_tag = timezone.localdate().strftime('%Y%m%d')
    response = HttpResponse(pdf_bytes, content_type='application/pdf')
    disposition = 'attachment' if request.GET.get('download') == '1' else 'inline'
    response['Content-Disposition'] = f'{disposition}; filename="Daftar_Usulan_Kebutuhan_{today_tag}.pdf"'
    return response


@login_required
def need_report_export_excel_view(request):
    """Export Daftar Usulan Kebutuhan Asrama ke Excel (.xlsx) sesuai filter periode tanggal, urgensi, dan pencarian."""
    import openpyxl
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    reports_qs, filters_meta = _get_filtered_need_reports(request)
    reports = list(reports_qs)
    period_label = _format_need_period_label(filters_meta)

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Usulan Kebutuhan'
    ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.oddFooter.left.text = 'Portal SADEWA - Balai Pendidikan dan Pelatihan Penerbangan (BP3) Curug'
    ws.oddFooter.right.text = 'Halaman &P dari &N'

    thin_side = Side(style='thin', color='CBD5E1')
    border_all = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

    # Judul & Info Periode
    ws.merge_cells('A1:G1')
    ws['A1'] = 'DAFTAR USULAN KEBUTUHAN ASRAMA BP3 CURUG'
    ws['A1'].font = Font(name='Calibri', size=13, bold=True, color='0F172A')
    ws['A1'].alignment = Alignment(horizontal='center', vertical='center')
    ws.row_dimensions[1].height = 24

    ws.merge_cells('A2:G2')
    ws['A2'] = f'Periode: {period_label} | Dicetak: {timezone.localtime().strftime("%d/%m/%Y %H:%M")} WIB'
    ws['A2'].font = Font(name='Calibri', size=10, italic=True, color='475569')
    ws['A2'].alignment = Alignment(horizontal='center', vertical='center')

    headers = ['NO', 'TANGGAL', 'NAMA BARANG / PENGADAAN', 'JUMLAH (UNIT)', 'URGENSI', 'ALASAN KEBUTUHAN', 'PENGUSUL']
    header_fill = PatternFill(start_color='1E3A8A', end_color='1E3A8A', fill_type='solid')
    header_font = Font(name='Calibri', size=10, bold=True, color='FFFFFF')

    ws.row_dimensions[4].height = 22
    for c_idx, h_text in enumerate(headers, start=1):
        cell = ws.cell(row=4, column=c_idx, value=h_text)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
        cell.border = border_all

    total_units = 0
    row_num = 5
    for idx, r in enumerate(reports, start=1):
        tgl_str = timezone.localtime(r.created_at).strftime('%d/%m/%Y %H:%M') if r.created_at else '-'
        pengusul = (r.officer.full_name or r.officer.username) if r.officer else '-'
        total_units += r.quantity
        vals = [idx, tgl_str, r.item_name, r.quantity, r.urgency, r.reason or '-', pengusul]
        for c_idx, val in enumerate(vals, start=1):
            cell = ws.cell(row=row_num, column=c_idx, value=val)
            cell.font = Font(name='Calibri', size=10, color='0F172A')
            cell.border = border_all
            horiz = 'center' if c_idx in (1, 2, 4, 5) else 'left'
            cell.alignment = Alignment(horizontal=horiz, vertical='center', wrap_text=True)
        row_num += 1

    # Baris Total
    total_fill = PatternFill(start_color='F1F5F9', end_color='F1F5F9', fill_type='solid')
    ws.cell(row=row_num, column=1, value='').fill = total_fill
    ws.cell(row=row_num, column=2, value='').fill = total_fill
    c_lbl = ws.cell(row=row_num, column=3, value=f'TOTAL ({len(reports)} Usulan)')
    c_lbl.font = Font(name='Calibri', size=10, bold=True)
    c_lbl.fill = total_fill
    c_tot = ws.cell(row=row_num, column=4, value=total_units)
    c_tot.font = Font(name='Calibri', size=10, bold=True)
    c_tot.alignment = Alignment(horizontal='center', vertical='center')
    c_tot.fill = total_fill
    for c_idx in range(1, 8):
        ws.cell(row=row_num, column=c_idx).border = border_all
        ws.cell(row=row_num, column=c_idx).fill = total_fill

    col_widths = [6, 18, 32, 15, 13, 42, 24]
    for i, width in enumerate(col_widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = width

    out = io.BytesIO()
    wb.save(out)
    today_tag = timezone.localdate().strftime('%Y%m%d')
    response = HttpResponse(
        out.getvalue(),
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    )
    response['Content-Disposition'] = f'attachment; filename="Daftar_Usulan_Kebutuhan_{today_tag}.xlsx"'
    return response



def _extract_loan_items_from_post(post_data):
    """
    Mengekstrak daftar barang (banyak barang / multi-item) dari request.POST.
    Mendukung input array (item_name[], quantity[], serial_number[]) maupun input tunggal (item_name, quantity, serial_number).
    """
    names = post_data.getlist('item_name[]') or post_data.getlist('item_name')
    qtys = post_data.getlist('quantity[]') or post_data.getlist('quantity')
    sns = post_data.getlist('serial_number[]') or post_data.getlist('serial_number')

    items = []
    for idx, raw_name in enumerate(names):
        nm = str(raw_name or '').strip()
        if not nm:
            continue
        raw_qty = qtys[idx] if idx < len(qtys) else 1
        try:
            qty = max(1, int(raw_qty or 1))
        except (ValueError, TypeError):
            qty = 1
        raw_sn = sns[idx] if idx < len(sns) else ''
        sn = str(raw_sn or '').strip()
        items.append({
            'item_name': nm,
            'quantity': qty,
            'serial_number': sn,
            'returned': False,
            'returned_at': '',
        })
    return items


def _process_loan_return_submission(loan, post_data):
    """
    Memproses pengembalian barang sesuai data pinjaman (mendukung pengembalian penuh maupun pilih barang tertentu).
    Mengembalikan tuple (returned_names_list, all_returned_bool).
    """
    selected_indices_raw = post_data.getlist('return_item_idx[]') or post_data.getlist('return_item_idx')
    selected_indices = set()
    for val in selected_indices_raw:
        try:
            selected_indices.add(int(val))
        except (ValueError, TypeError):
            pass

    items_list = loan.items_list
    now_str = timezone.localtime().strftime('%d/%m/%Y %H:%M WIB')

    # Jika tidak ada indeks spesifik yang dikirim, tandai semua barang yang belum kembali sebagai dikembalikan
    if not selected_indices:
        selected_indices = set(range(len(items_list)))

    returned_names = []
    for idx, it in enumerate(items_list):
        if idx in selected_indices and not it.get('returned'):
            it['returned'] = True
            it['returned_at'] = now_str
            returned_names.append(f"{it['item_name']} ({it['quantity']} Unit)")
        elif idx in selected_indices:
            it['returned'] = True
            if not it.get('returned_at'):
                it['returned_at'] = now_str
            returned_names.append(f"{it['item_name']} ({it['quantity']} Unit)")

    all_returned = all(bool(it.get('returned')) for it in items_list)

    return_condition = post_data.get('return_condition', 'Baik & Lengkap').strip() or 'Baik & Lengkap'
    return_notes = post_data.get('return_notes', '').strip()
    return_sig = post_data.get('return_signature', '').strip()

    loan.items_json = items_list
    loan.return_condition = return_condition
    if return_notes:
        loan.return_notes = return_notes
    if return_sig:
        loan.return_signature = return_sig

    if all_returned:
        loan.status = 'Dikembalikan'
        loan.actual_returned_at = timezone.now()
    else:
        loan.status = 'Dipinjam'

    loan.save()
    return returned_names, all_returned


def public_lookup_loans_api_view(request):
    """
    Endpoint pencarian data pinjaman aktif berdasarkan Nama Peminjam atau NIK
    untuk Formulir Pengembalian Barang (dapat diakses dari form publik maupun internal).
    """
    from .models import ItemLoan

    q = request.GET.get('q', '').strip()
    qs = ItemLoan.objects.exclude(status='Dikembalikan').order_by('-borrow_date', '-id')
    if q:
        qs = qs.filter(
            Q(borrower_name__icontains=q)
            | Q(nik__icontains=q)
            | Q(item_name__icontains=q)
            | Q(phone_wa__icontains=q)
        )
    else:
        qs = qs[:30]

    results = []
    for loan in qs[:30]:
        items_data = []
        for idx, it in enumerate(loan.items_list):
            items_data.append({
                'index': idx,
                'item_name': it.get('item_name', ''),
                'quantity': it.get('quantity', 1),
                'serial_number': it.get('serial_number', ''),
                'returned': bool(it.get('returned', False)),
                'returned_at': it.get('returned_at', ''),
            })
        results.append({
            'id': loan.id,
            'loan_code': loan.loan_code,
            'borrower_name': loan.borrower_name,
            'nik': loan.nik,
            'nik_masked': loan.nik,
            'work_unit': loan.work_unit,
            'phone_wa': loan.phone_wa,
            'borrow_date': loan.borrow_date.strftime('%d/%m/%Y') if loan.borrow_date else '-',
            'return_date': loan.return_date.strftime('%d/%m/%Y') if loan.return_date else '-',
            'borrow_time': loan.borrow_time.strftime('%H:%M') if loan.borrow_time else '-',
            'return_time': loan.return_time.strftime('%H:%M') if loan.return_time else '-',
            'purpose': loan.purpose,
            'status': loan.status,
            'effective_status': loan.effective_status,
            'items': items_data,
        })

    return JsonResponse({'ok': True, 'status': 'success', 'loans': results})


@login_required
def item_loans_view(request):
    """
    Menu Peminjaman Barang Asrama BP3 Curug:
    - Data Barang (Mendukung Banyak Barang / Multi-Item): Nama Barang, Jumlah Barang, Serial Number (Opsional)
    - Data Peminjam: Nama Peminjam, NIK, Unit Kerja, No HP/WA
    - Rincian Peminjaman: Tanggal Pinjam, Tanggal Kembali, Waktu Pinjam, Waktu Kembali, Tujuan Peminjaman
    - Agreement, Ketentuan & Persyaratan Peminjaman (4 poin resmi)
    - Tanda Tangan Mengetahui Kepala Unit Asrama (ADE SUGANDI) & Tanda Tangan Peminjam
    - Formulir Pengembalian Barang (Cari Nama/NIK & Pilih Barang yang Dikembalikan)
    - Fitur Share Link Form Peminjaman/Pengembalian (Tanpa Login) & Export PDF
    """
    from django.urls import reverse
    from .models import ItemLoan

    can_add_loan = (
        request.user.is_superuser
        or getattr(request.user, 'role', '') in ['Admin', 'Petugas', 'UPU', 'CS', 'Teknisi', 'User']
        or can_do(request.user, 'item_loans', 'add')
    )
    can_edit_loan = (
        request.user.is_superuser
        or getattr(request.user, 'role', '') in ['Admin', 'Petugas', 'UPU', 'CS']
        or can_do(request.user, 'item_loans', 'edit')
    )
    can_delete_loan = (
        request.user.is_superuser
        or getattr(request.user, 'role', '') in ['Admin', 'Petugas']
        or can_do(request.user, 'item_loans', 'delete')
    )
    is_admin = request.user.is_superuser or getattr(request.user, 'role', '') == 'Admin'

    if request.method == 'POST':
        action = request.POST.get('action', '').strip()

        # 1. TAMBAH PEMINJAMAN BARANG BARU (MENDUKUNG BANYAK BARANG)
        if action == 'add':
            if not can_add_loan:
                messages.error(request, 'Anda tidak memiliki hak akses untuk menambah data peminjaman barang.')
                return redirect('item_loans')

            items_list = _extract_loan_items_from_post(request.POST)
            borrower_name = request.POST.get('borrower_name', '').strip()
            nik = request.POST.get('nik', '').strip()
            work_unit = request.POST.get('work_unit', '').strip()
            phone_wa = request.POST.get('phone_wa', '').strip()
            borrow_date = request.POST.get('borrow_date', '').strip()
            return_date = request.POST.get('return_date', '').strip()
            borrow_time = request.POST.get('borrow_time', '').strip()
            return_time = request.POST.get('return_time', '').strip()
            purpose = request.POST.get('purpose', '').strip()
            notes = request.POST.get('notes', '').strip()
            agreement_accepted = request.POST.get('agreement_accepted') in ['on', '1', 'true', 'True']

            if not items_list or not all([borrower_name, nik, work_unit, phone_wa, borrow_date, return_date, borrow_time, return_time, purpose]):
                messages.error(request, 'Gagal: Mohon isi minimal 1 barang dan lengkapi seluruh kolom wajib pada formulir peminjaman.')
                return redirect('item_loans')

            if not agreement_accepted:
                messages.error(request, 'Gagal: Peminjam wajib menyetujui Ketentuan dan Persyaratan Peminjaman.')
                return redirect('item_loans')

            borrower_signature = request.POST.get('borrower_signature', '').strip()
            head_unit_name = request.POST.get('head_unit_name', 'ADE SUGANDI').strip() or 'ADE SUGANDI'
            show_head_signature = request.POST.get('show_head_signature', '1') in ['1', 'true', 'True', 'on']
            head_unit_signature = request.POST.get('head_unit_signature', '').strip()

            loan = ItemLoan.objects.create(
                item_name=", ".join(it['item_name'] for it in items_list)[:500],
                quantity=sum(it['quantity'] for it in items_list),
                serial_number=", ".join(it['serial_number'] for it in items_list if it['serial_number'])[:300],
                items_json=items_list,
                borrower_name=borrower_name,
                nik=nik,
                work_unit=work_unit,
                phone_wa=phone_wa,
                borrow_date=borrow_date,
                return_date=return_date,
                borrow_time=borrow_time,
                return_time=return_time,
                purpose=purpose,
                notes=notes,
                agreement_accepted=True,
                status='Dipinjam',
                borrower_signature=borrower_signature,
                head_unit_name=head_unit_name,
                show_head_signature=show_head_signature,
                head_unit_signature=head_unit_signature,
                recorded_by=request.user,
            )

            messages.success(request, f'Data peminjaman {len(items_list)} jenis barang oleh "{loan.borrower_name}" ({loan.loan_code}) berhasil disimpan!')
            return redirect('item_loans')

        # 2. UBAH / EDIT DATA PEMINJAMAN BARANG
        elif action == 'edit':
            if not can_edit_loan:
                messages.error(request, 'Anda tidak memiliki hak akses untuk mengubah data peminjaman barang.')
                return redirect('item_loans')

            loan_id = request.POST.get('loan_id')
            loan = get_object_or_404(ItemLoan, pk=loan_id)

            items_list = _extract_loan_items_from_post(request.POST)
            borrower_name = request.POST.get('borrower_name', '').strip()
            nik = request.POST.get('nik', '').strip()
            work_unit = request.POST.get('work_unit', '').strip()
            phone_wa = request.POST.get('phone_wa', '').strip()
            borrow_date = request.POST.get('borrow_date', '').strip()
            return_date = request.POST.get('return_date', '').strip()
            borrow_time = request.POST.get('borrow_time', '').strip()
            return_time = request.POST.get('return_time', '').strip()
            purpose = request.POST.get('purpose', '').strip()
            notes = request.POST.get('notes', '').strip()
            status_val = request.POST.get('status', loan.status).strip()

            if not items_list or not all([borrower_name, nik, work_unit, phone_wa, borrow_date, return_date, borrow_time, return_time, purpose]):
                messages.error(request, 'Gagal: Mohon isi minimal 1 barang dan lengkapi seluruh kolom wajib pada formulir peminjaman.')
                return redirect('item_loans')

            loan.items_json = items_list
            loan.item_name = ", ".join(it['item_name'] for it in items_list)[:500]
            loan.quantity = sum(it['quantity'] for it in items_list)
            loan.serial_number = ", ".join(it['serial_number'] for it in items_list if it['serial_number'])[:300]
            loan.borrower_name = borrower_name
            loan.nik = nik
            loan.work_unit = work_unit
            loan.phone_wa = phone_wa
            loan.borrow_date = borrow_date
            loan.return_date = return_date
            loan.borrow_time = borrow_time
            loan.return_time = return_time
            loan.purpose = purpose
            loan.notes = notes

            if status_val in ['Dipinjam', 'Dikembalikan', 'Terlambat']:
                if status_val == 'Dikembalikan' and loan.status != 'Dikembalikan':
                    loan.actual_returned_at = timezone.now()
                elif status_val != 'Dikembalikan':
                    loan.actual_returned_at = None
                loan.status = status_val

            head_unit_name = request.POST.get('head_unit_name', '').strip()
            if head_unit_name:
                loan.head_unit_name = head_unit_name

            if 'show_head_signature_present' in request.POST:
                loan.show_head_signature = request.POST.get('show_head_signature') in ['1', 'true', 'True', 'on']

            borrower_sig = request.POST.get('borrower_signature', '').strip()
            if request.POST.get('clear_borrower_signature') == '1':
                loan.borrower_signature = ''
            elif borrower_sig:
                loan.borrower_signature = borrower_sig

            head_sig = request.POST.get('head_unit_signature', '').strip()
            if request.POST.get('clear_head_unit_signature') == '1':
                loan.head_unit_signature = ''
            elif head_sig:
                loan.head_unit_signature = head_sig

            loan.save()
            messages.success(request, f'Data peminjaman barang ({loan.loan_code}) berhasil diperbarui!')
            return redirect('item_loans')

        # 3. PROSES FORMULIR PENGEMBALIAN BARANG (SESUAI DATA PINJAMAN)
        elif action in ('return_item', 'return_form'):
            loan_id = request.POST.get('loan_id')
            loan = get_object_or_404(ItemLoan, pk=loan_id)
            returned_names, all_returned = _process_loan_return_submission(loan, request.POST)
            if all_returned:
                messages.success(
                    request,
                    f'Pengembalian seluruh barang ({", ".join(returned_names)}) oleh "{loan.borrower_name}" ({loan.loan_code}) berhasil dikonfirmasi!'
                )
            else:
                messages.success(
                    request,
                    f'Pengembalian sebagian barang ({", ".join(returned_names)}) oleh "{loan.borrower_name}" berhasil dicatat. Sisa barang masih berstatus Dipinjam.'
                )
            return redirect('item_loans')

        # 4. HAPUS DATA PEMINJAMAN BARANG
        elif action == 'delete':
            if not can_delete_loan:
                messages.error(request, 'Anda tidak memiliki hak akses untuk menghapus data peminjaman barang.')
                return redirect('item_loans')

            loan_id = request.POST.get('loan_id')
            loan = get_object_or_404(ItemLoan, pk=loan_id)
            title_info = f"{loan.item_name} ({loan.borrower_name})"
            loan.delete()
            messages.success(request, f'Data peminjaman barang "{title_info}" berhasil dihapus.')
            return redirect('item_loans')

    # Filter & Pencarian
    search_q = request.GET.get('q', '').strip()
    status_filter = request.GET.get('status', '').strip()

    all_loans_qs = ItemLoan.objects.select_related('recorded_by').all()

    total_loans = all_loans_qs.count()
    returned_count = 0
    overdue_count = 0
    active_count = 0
    for item in all_loans_qs:
        eff = item.effective_status
        if eff == 'Dikembalikan':
            returned_count += 1
        elif eff == 'Terlambat':
            overdue_count += 1
        else:
            active_count += 1

    loans_qs = all_loans_qs
    if search_q:
        loans_qs = loans_qs.filter(
            Q(item_name__icontains=search_q)
            | Q(serial_number__icontains=search_q)
            | Q(borrower_name__icontains=search_q)
            | Q(nik__icontains=search_q)
            | Q(work_unit__icontains=search_q)
            | Q(phone_wa__icontains=search_q)
            | Q(purpose__icontains=search_q)
        )

    loans_list = list(loans_qs)
    if status_filter in ['Dipinjam', 'Dikembalikan', 'Terlambat']:
        loans_list = [l for l in loans_list if l.effective_status == status_filter]

    inv_names = list(InventoryItem.objects.values_list('item_name', flat=True).distinct()[:100])
    hh_names = list(HouseholdItem.objects.values_list('name', flat=True).distinct()[:100])
    item_suggestions = sorted(set(inv_names + hh_names))

    public_form_url = request.build_absolute_uri(reverse('public_item_loan_form'))
    public_return_url = f"{public_form_url}?mode=return"
    now_local = timezone.localtime()
    context = {
        'loans': loans_list,
        'agreement_clauses': ItemLoan.AGREEMENT_CLAUSES,
        'total_loans': total_loans,
        'active_count': active_count,
        'returned_count': returned_count,
        'overdue_count': overdue_count,
        'search_q': search_q,
        'status_filter': status_filter,
        'can_add_loan': can_add_loan,
        'can_edit_loan': can_edit_loan,
        'can_delete_loan': can_delete_loan,
        'is_admin': is_admin,
        'item_suggestions': item_suggestions,
        'public_form_url': public_form_url,
        'public_return_url': public_return_url,
        'default_date': now_local.strftime('%Y-%m-%d'),
        'default_time': now_local.strftime('%H:%M'),
    }
    return render(request, 'info/item_loans.html', context)


def public_item_loan_form_view(request):
    """
    Halaman Formulir Peminjaman & Pengembalian Barang Asrama Publik (Tanpa Login):
    - Mode 1: Formulir Peminjaman Barang (mendukung input banyak barang / multi-item)
    - Mode 2: Formulir Pengembalian Barang (peminjam memasukkan Nama / NIK untuk memilih barang sesuai pinjaman)
    """
    from django.urls import reverse
    from .models import ItemLoan

    if request.method == 'POST':
        action = request.POST.get('action', 'add').strip()

        # PROSES FORMULIR PENGEMBALIAN BARANG (DARI FORM PUBLIK TANPA LOGIN)
        if action == 'return_form':
            loan_id = request.POST.get('loan_id')
            if not loan_id:
                messages.error(request, 'Mohon cari dan pilih data pinjaman barang Anda terlebih dahulu.')
                return redirect(f"{reverse('public_item_loan_form')}?mode=return")

            loan = get_object_or_404(ItemLoan, pk=loan_id)
            returned_names, all_returned = _process_loan_return_submission(loan, request.POST)
            if all_returned:
                messages.success(
                    request,
                    f'Terima kasih! Pengembalian barang ({", ".join(returned_names)}) atas nama "{loan.borrower_name}" telah berhasil dikonfirmasi.'
                )
            else:
                messages.success(
                    request,
                    f'Pengembalian sebagian barang ({", ".join(returned_names)}) atas nama "{loan.borrower_name}" berhasil dicatat.'
                )
            return redirect(f"{reverse('public_item_loan_form')}?submitted={loan.id}&mode=return")

        # PROSES FORMULIR PEMINJAMAN BARANG BARU
        items_list = _extract_loan_items_from_post(request.POST)
        borrower_name = request.POST.get('borrower_name', '').strip()
        nik = request.POST.get('nik', '').strip()
        work_unit = request.POST.get('work_unit', '').strip()
        phone_wa = request.POST.get('phone_wa', '').strip()
        borrow_date = request.POST.get('borrow_date', '').strip()
        return_date = request.POST.get('return_date', '').strip()
        borrow_time = request.POST.get('borrow_time', '').strip()
        return_time = request.POST.get('return_time', '').strip()
        purpose = request.POST.get('purpose', '').strip()
        notes = request.POST.get('notes', '').strip()
        agreement_accepted = request.POST.get('agreement_accepted') in ['on', '1', 'true', 'True']
        borrower_signature = request.POST.get('borrower_signature', '').strip()

        if not items_list or not all([borrower_name, nik, work_unit, phone_wa, borrow_date, return_date, borrow_time, return_time, purpose]):
            messages.error(request, 'Mohon isi minimal 1 barang dan lengkapi seluruh kolom wajib pada formulir peminjaman.')
            return redirect('public_item_loan_form')

        if not agreement_accepted:
            messages.error(request, 'Anda wajib menyetujui Ketentuan dan Persyaratan Peminjaman Barang Asrama.')
            return redirect('public_item_loan_form')

        loan = ItemLoan.objects.create(
            item_name=", ".join(it['item_name'] for it in items_list)[:500],
            quantity=sum(it['quantity'] for it in items_list),
            serial_number=", ".join(it['serial_number'] for it in items_list if it['serial_number'])[:300],
            items_json=items_list,
            borrower_name=borrower_name,
            nik=nik,
            work_unit=work_unit,
            phone_wa=phone_wa,
            borrow_date=borrow_date,
            return_date=return_date,
            borrow_time=borrow_time,
            return_time=return_time,
            purpose=purpose,
            notes=notes,
            agreement_accepted=True,
            status='Dipinjam',
            borrower_signature=borrower_signature,
            head_unit_name='ADE SUGANDI',
            show_head_signature=True,
            recorded_by=request.user if getattr(request, 'user', None) and request.user.is_authenticated else None,
        )

        request.session['last_public_loan_id'] = loan.id
        return redirect(f"{reverse('public_item_loan_form')}?submitted={loan.id}")

    submitted_loan = None
    submitted_id = request.GET.get('submitted')
    if submitted_id:
        try:
            submitted_loan = ItemLoan.objects.filter(pk=int(submitted_id)).first()
        except (ValueError, TypeError):
            submitted_loan = None

    active_mode = 'return' if request.GET.get('mode') == 'return' else 'borrow'

    inv_names = list(InventoryItem.objects.values_list('item_name', flat=True).distinct()[:100])
    hh_names = list(HouseholdItem.objects.values_list('name', flat=True).distinct()[:100])
    item_suggestions = sorted(set(inv_names + hh_names))

    now_local = timezone.localtime()
    context = {
        'agreement_clauses': ItemLoan.AGREEMENT_CLAUSES,
        'item_suggestions': item_suggestions,
        'submitted_loan': submitted_loan,
        'active_mode': active_mode,
        'default_date': now_local.strftime('%Y-%m-%d'),
        'default_time': now_local.strftime('%H:%M'),
    }
    return render(request, 'info/public_item_loan_form.html', context)


def public_item_loan_pdf_view(request, pk):
    """
    Unduh / Cetak PDF Formulir Peminjaman Barang Asrama untuk peminjam melalui tautan publik.
    """
    from django.http import HttpResponse
    from .models import ItemLoan
    from .loan_pdf_generator import generate_item_loan_pdf_bytes

    loan = get_object_or_404(ItemLoan, pk=pk)
    pdf_bytes = generate_item_loan_pdf_bytes(loan)

    safe_borrower = "".join(c if c.isalnum() else "_" for c in (loan.borrower_name or "Peminjam"))[:30]
    filename = f"Formulir_Peminjaman_Barang_{loan.pk:04d}_{safe_borrower}.pdf"
    disposition = 'attachment' if request.GET.get('download') == '1' else 'inline'

    response = HttpResponse(pdf_bytes, content_type='application/pdf')
    response['Content-Disposition'] = f'{disposition}; filename="{filename}"'
    return response


@login_required
def item_loan_pdf_view(request, pk):
    """
    Export / Cetak PDF Formulir Peminjaman Barang Asrama (Per Transaksi).
    """
    from django.http import HttpResponse
    from .models import ItemLoan
    from .loan_pdf_generator import generate_item_loan_pdf_bytes

    loan = get_object_or_404(ItemLoan, pk=pk)
    pdf_bytes = generate_item_loan_pdf_bytes(loan)

    safe_borrower = "".join(c if c.isalnum() else "_" for c in (loan.borrower_name or "Peminjam"))[:30]
    filename = f"Formulir_Peminjaman_Barang_{loan.pk:04d}_{safe_borrower}.pdf"
    disposition = 'attachment' if request.GET.get('download') == '1' else 'inline'

    response = HttpResponse(pdf_bytes, content_type='application/pdf')
    response['Content-Disposition'] = f'{disposition}; filename="{filename}"'
    return response


@login_required
def item_loans_recap_pdf_view(request):
    """
    Export / Cetak PDF Rekapitulasi Daftar Peminjaman Barang Asrama.
    """
    from django.http import HttpResponse
    from .models import ItemLoan
    from .loan_pdf_generator import generate_item_loans_recap_pdf_bytes

    search_q = request.GET.get('q', '').strip()
    status_filter = request.GET.get('status', '').strip()

    loans_qs = ItemLoan.objects.select_related('recorded_by').all()
    if search_q:
        loans_qs = loans_qs.filter(
            Q(item_name__icontains=search_q)
            | Q(serial_number__icontains=search_q)
            | Q(borrower_name__icontains=search_q)
            | Q(nik__icontains=search_q)
            | Q(work_unit__icontains=search_q)
            | Q(phone_wa__icontains=search_q)
            | Q(purpose__icontains=search_q)
        )

    loans_list = list(loans_qs)
    if status_filter in ['Dipinjam', 'Dikembalikan', 'Terlambat']:
        loans_list = [l for l in loans_list if l.effective_status == status_filter]

    pdf_bytes = generate_item_loans_recap_pdf_bytes(loans_list, status_filter=status_filter, search_query=search_q)
    date_code = timezone.localdate().strftime('%Y%m%d')
    filename = f"Rekap_Peminjaman_Barang_Asrama_{date_code}.pdf"
    disposition = 'attachment' if request.GET.get('download') == '1' else 'inline'

    response = HttpResponse(pdf_bytes, content_type='application/pdf')
    response['Content-Disposition'] = f'{disposition}; filename="{filename}"'
    return response


def _extract_handover_items_from_post(post_data):
    """
    Mengekstrak daftar barang serah terima (multi-item) dari request.POST:
    item_name[], quantity[], unit[], condition[], notes[].
    Mendukung format array maupun JSON payload.
    """
    import json
    raw_json = post_data.get('items_json_payload', '').strip()
    if raw_json:
        try:
            parsed = json.loads(raw_json)
            if isinstance(parsed, list) and parsed:
                cleaned = []
                for idx, it in enumerate(parsed):
                    if isinstance(it, dict) and it.get('item_name'):
                        nm = str(it['item_name']).strip()
                        if nm:
                            try:
                                q = max(1, int(it.get('quantity', 1)))
                            except (ValueError, TypeError):
                                q = 1
                            cleaned.append({
                                'index': idx + 1,
                                'item_name': nm,
                                'quantity': q,
                                'unit': str(it.get('unit', 'Unit')).strip() or 'Unit',
                                'condition': str(it.get('condition', 'Baik')).strip() or 'Baik',
                                'notes': str(it.get('notes', '')).strip(),
                            })
                if cleaned:
                    return cleaned
        except Exception:
            pass

    names = post_data.getlist('item_name[]') or post_data.getlist('item_name')
    qtys = post_data.getlist('quantity[]') or post_data.getlist('quantity')
    units = post_data.getlist('unit[]') or post_data.getlist('unit')
    conditions = post_data.getlist('condition[]') or post_data.getlist('condition')
    notes_list = post_data.getlist('item_notes[]') or post_data.getlist('item_notes')

    items = []
    for idx, raw_name in enumerate(names):
        nm = str(raw_name or '').strip()
        if not nm:
            continue
        raw_qty = qtys[idx] if idx < len(qtys) else 1
        try:
            qty = max(1, int(raw_qty or 1))
        except (ValueError, TypeError):
            qty = 1
        raw_unit = units[idx] if idx < len(units) else 'Unit'
        unit = str(raw_unit or 'Unit').strip() or 'Unit'

        raw_cond = conditions[idx] if idx < len(conditions) else 'Baik'
        cond = str(raw_cond or 'Baik').strip() or 'Baik'

        raw_note = notes_list[idx] if idx < len(notes_list) else ''
        note = str(raw_note or '').strip()

        items.append({
            'index': len(items) + 1,
            'item_name': nm,
            'quantity': qty,
            'unit': unit,
            'condition': cond,
            'notes': note,
        })
    return items


@login_required
def item_handovers_view(request):
    """
    Menu Berita Acara Serah Terima Barang Asrama (BAST):
    - Multi-item: Nama Barang, Jumlah, Satuan, Kondisi, Keterangan
    - Pembubuhan tanda tangan langsung secara interaktif (Canvas Pad)
    - TTD Penerima Barang & Nama Penerima Barang
    - TTD Mengetahui Kepala Unit Asrama (ADE SUGANDI)
    - Output Dokumen: PDF & Excel
    """
    from .models import ItemHandover

    can_add_handover = (
        request.user.is_superuser
        or getattr(request.user, 'role', '') in ['Admin', 'Petugas', 'UPU', 'CS', 'Teknisi', 'User']
        or can_do(request.user, 'item_handovers', 'add')
        or can_do(request.user, 'tbl_item_handovers', 'add')
    )
    can_edit_handover = (
        request.user.is_superuser
        or getattr(request.user, 'role', '') in ['Admin', 'Petugas', 'UPU', 'CS', 'Teknisi']
        or can_do(request.user, 'item_handovers', 'edit')
        or can_do(request.user, 'tbl_item_handovers', 'edit')
    )
    can_delete_handover = (
        request.user.is_superuser
        or getattr(request.user, 'role', '') in ['Admin', 'Petugas']
        or can_do(request.user, 'item_handovers', 'delete')
        or can_do(request.user, 'tbl_item_handovers', 'delete')
    )

    if request.method == 'POST':
        action = request.POST.get('action', '').strip()

        # 1. TAMBAH BERITA ACARA SERAH TERIMA BARU
        if action == 'add':
            if not can_add_handover:
                messages.error(request, 'Anda tidak memiliki hak akses untuk menambah Berita Acara Serah Terima Barang.')
                return redirect('item_handovers')

            items_list = _extract_handover_items_from_post(request.POST)
            receiver_name = request.POST.get('receiver_name', '').strip()
            giver_name = request.POST.get('giver_name', '').strip() or request.user.get_full_name() or request.user.username

            if not items_list:
                messages.error(request, 'Gagal: Mohon tambahkan minimal 1 barang yang diserahterimakan.')
                return redirect('item_handovers')

            if not receiver_name:
                messages.error(request, 'Gagal: Nama Penerima Barang wajib diisi.')
                return redirect('item_handovers')

            if not giver_name:
                messages.error(request, 'Gagal: Nama Yang Menyerahkan wajib diisi.')
                return redirect('item_handovers')

            handover_date_str = request.POST.get('handover_date', '').strip()
            handover_time_str = request.POST.get('handover_time', '').strip()
            location = request.POST.get('location', '').strip() or 'Asrama BP3 Curug'

            giver_nip = request.POST.get('giver_nip', '').strip()
            giver_position = request.POST.get('giver_position', '').strip() or 'Petugas Asrama'
            giver_phone = request.POST.get('giver_phone', '').strip()
            giver_signature = request.POST.get('giver_signature', '').strip()

            receiver_nip = request.POST.get('receiver_nip', '').strip()
            receiver_position = request.POST.get('receiver_position', '').strip()
            receiver_institution = request.POST.get('receiver_institution', '').strip()
            receiver_phone = request.POST.get('receiver_phone', '').strip()
            receiver_signature = request.POST.get('receiver_signature', '').strip()

            purpose = request.POST.get('purpose', '').strip()
            notes = request.POST.get('notes', '').strip()

            head_unit_name = request.POST.get('head_unit_name', 'ADE SUGANDI').strip() or 'ADE SUGANDI'
            head_unit_title = request.POST.get('head_unit_title', 'Kepala Unit Asrama').strip() or 'Kepala Unit Asrama'
            head_unit_subtext = request.POST.get('head_unit_subtext', '').strip()
            head_signature_type = request.POST.get('head_signature_type', 'official').strip() or 'official'
            head_unit_signature = request.POST.get('head_unit_signature', '').strip()
            show_head_signature = head_signature_type != 'none'

            handover = ItemHandover(
                location=location,
                giver_name=giver_name,
                giver_nip=giver_nip,
                giver_position=giver_position,
                giver_phone=giver_phone,
                giver_signature=giver_signature,
                receiver_name=receiver_name,
                receiver_nip=receiver_nip,
                receiver_position=receiver_position,
                receiver_institution=receiver_institution,
                receiver_phone=receiver_phone,
                receiver_signature=receiver_signature,
                items_json=items_list,
                purpose=purpose,
                notes=notes,
                head_unit_name=head_unit_name,
                head_unit_title=head_unit_title,
                head_unit_subtext=head_unit_subtext,
                head_signature_type=head_signature_type,
                head_unit_signature=head_unit_signature,
                show_head_signature=show_head_signature,
                created_by=request.user,
            )
            if handover_date_str:
                handover.handover_date = handover_date_str
            if handover_time_str:
                handover.handover_time = handover_time_str

            handover.save()
            messages.success(request, f'Berita Acara Serah Terima Barang ({handover.code}) berhasil disimpan.')
            return redirect('item_handovers')

        # 2. UBAH / PERBARUI BAST
        elif action == 'edit':
            if not can_edit_handover:
                messages.error(request, 'Anda tidak memiliki hak akses untuk mengedit Berita Acara Serah Terima Barang.')
                return redirect('item_handovers')

            handover_id = request.POST.get('id', '').strip()
            handover = get_object_or_404(ItemHandover, pk=handover_id)

            items_list = _extract_handover_items_from_post(request.POST)
            receiver_name = request.POST.get('receiver_name', '').strip()
            giver_name = request.POST.get('giver_name', '').strip()

            if not items_list:
                messages.error(request, 'Gagal: Mohon cantumkan minimal 1 barang yang diserahterimakan.')
                return redirect('item_handovers')

            if not receiver_name:
                messages.error(request, 'Gagal: Nama Penerima Barang tidak boleh kosong.')
                return redirect('item_handovers')

            if not giver_name:
                messages.error(request, 'Gagal: Nama Yang Menyerahkan tidak boleh kosong.')
                return redirect('item_handovers')

            handover_date_str = request.POST.get('handover_date', '').strip()
            handover_time_str = request.POST.get('handover_time', '').strip()
            if handover_date_str:
                handover.handover_date = handover_date_str
            if handover_time_str:
                handover.handover_time = handover_time_str

            handover.location = request.POST.get('location', '').strip() or 'Asrama BP3 Curug'
            handover.giver_name = giver_name
            handover.giver_nip = request.POST.get('giver_nip', '').strip()
            handover.giver_position = request.POST.get('giver_position', '').strip() or 'Petugas Asrama'
            handover.giver_phone = request.POST.get('giver_phone', '').strip()

            handover.receiver_name = receiver_name
            handover.receiver_nip = request.POST.get('receiver_nip', '').strip()
            handover.receiver_position = request.POST.get('receiver_position', '').strip()
            handover.receiver_institution = request.POST.get('receiver_institution', '').strip()
            handover.receiver_phone = request.POST.get('receiver_phone', '').strip()

            handover.purpose = request.POST.get('purpose', '').strip()
            handover.notes = request.POST.get('notes', '').strip()
            handover.head_unit_name = request.POST.get('head_unit_name', 'ADE SUGANDI').strip() or 'ADE SUGANDI'
            handover.head_unit_title = request.POST.get('head_unit_title', 'Kepala Unit Asrama').strip() or 'Kepala Unit Asrama'
            handover.head_unit_subtext = request.POST.get('head_unit_subtext', '').strip()
            handover.head_signature_type = request.POST.get('head_signature_type', 'official').strip() or 'official'

            clear_head_sig = request.POST.get('clear_head_signature', '0') == '1'
            new_head_sig = request.POST.get('head_unit_signature', '').strip()
            if clear_head_sig:
                handover.head_unit_signature = ''
            elif new_head_sig:
                handover.head_unit_signature = new_head_sig

            handover.show_head_signature = handover.head_signature_type != 'none'

            # Tanda Tangan Penerima
            clear_receiver_sig = request.POST.get('clear_receiver_signature', '0') == '1'
            new_receiver_sig = request.POST.get('receiver_signature', '').strip()
            if clear_receiver_sig:
                handover.receiver_signature = ''
            elif new_receiver_sig:
                handover.receiver_signature = new_receiver_sig

            # Tanda Tangan Penyerah
            clear_giver_sig = request.POST.get('clear_giver_signature', '0') == '1'
            new_giver_sig = request.POST.get('giver_signature', '').strip()
            if clear_giver_sig:
                handover.giver_signature = ''
            elif new_giver_sig:
                handover.giver_signature = new_giver_sig

            handover.items_json = items_list
            handover.save()

            messages.success(request, f'Perubahan Berita Acara Serah Terima ({handover.code}) berhasil disimpan.')
            return redirect('item_handovers')

        # 3. HAPUS BAST
        elif action == 'delete':
            if not can_delete_handover:
                messages.error(request, 'Anda tidak memiliki hak akses untuk menghapus Berita Acara Serah Terima Barang.')
                return redirect('item_handovers')

            handover_id = request.POST.get('id', '').strip()
            handover = get_object_or_404(ItemHandover, pk=handover_id)
            code = handover.code
            handover.delete()
            messages.success(request, f'Berita Acara Serah Terima ({code}) berhasil dihapus.')
            return redirect('item_handovers')

    # GET: Tampilkan Daftar BAST dengan Filter & Ringkasan
    search_q = request.GET.get('q', '').strip()
    start_date = request.GET.get('start_date', '').strip()
    end_date = request.GET.get('end_date', '').strip()

    handovers_qs = ItemHandover.objects.select_related('created_by').all()

    if search_q:
        handovers_qs = handovers_qs.filter(
            Q(code__icontains=search_q)
            | Q(receiver_name__icontains=search_q)
            | Q(receiver_nip__icontains=search_q)
            | Q(receiver_institution__icontains=search_q)
            | Q(receiver_position__icontains=search_q)
            | Q(giver_name__icontains=search_q)
            | Q(giver_nip__icontains=search_q)
            | Q(item_summary__icontains=search_q)
            | Q(purpose__icontains=search_q)
            | Q(notes__icontains=search_q)
        )

    if start_date:
        handovers_qs = handovers_qs.filter(handover_date__gte=start_date)
    if end_date:
        handovers_qs = handovers_qs.filter(handover_date__lte=end_date)

    all_handovers = ItemHandover.objects.all()
    today = timezone.localdate()
    total_handovers = all_handovers.count()
    total_items_delivered = sum(h.total_items for h in all_handovers)
    handovers_today = all_handovers.filter(handover_date=today).count()
    handovers_this_month = all_handovers.filter(handover_date__year=today.year, handover_date__month=today.month).count()

    handovers_list = list(handovers_qs)

    default_giver_name = request.user.get_full_name() or request.user.username or 'Petugas Asrama'

    context = {
        'handovers': handovers_list,
        'search_q': search_q,
        'start_date': start_date,
        'end_date': end_date,
        'total_handovers': total_handovers,
        'total_items_delivered': total_items_delivered,
        'handovers_today': handovers_today,
        'handovers_this_month': handovers_this_month,
        'default_date': today.strftime('%Y-%m-%d'),
        'default_time': timezone.localtime().strftime('%H:%M'),
        'default_giver_name': default_giver_name,
        'can_add_handover': can_add_handover,
        'can_edit_handover': can_edit_handover,
        'can_delete_handover': can_delete_handover,
    }
    return render(request, 'info/item_handovers.html', context)


@login_required
def item_handover_delete_view(request, pk):
    """
    Hapus dokumen Berita Acara Serah Terima Barang Asrama.
    """
    from .models import ItemHandover

    can_delete_handover = (
        request.user.is_superuser
        or getattr(request.user, 'role', '') in ['Admin', 'Petugas']
        or can_do(request.user, 'item_handovers', 'delete')
        or can_do(request.user, 'tbl_item_handovers', 'delete')
    )
    if not can_delete_handover:
        messages.error(request, 'Anda tidak memiliki hak akses untuk menghapus Berita Acara Serah Terima Barang.')
        return redirect('item_handovers')

    handover = get_object_or_404(ItemHandover, pk=pk)
    code = handover.code
    handover.delete()
    messages.success(request, f'Berita Acara Serah Terima ({code}) berhasil dihapus.')
    return redirect('item_handovers')


@login_required
def item_handover_pdf_view(request, pk):
    """
    Cetak / Unduh Berita Acara Serah Terima Barang Asrama dalam format PDF resmi.
    """
    from django.http import HttpResponse
    from .models import ItemHandover
    from .handover_doc_generator import generate_item_handover_pdf_bytes

    handover = get_object_or_404(ItemHandover, pk=pk)
    pdf_bytes = generate_item_handover_pdf_bytes(handover)

    safe_receiver = "".join(c if c.isalnum() else "_" for c in (handover.receiver_name or "Penerima"))[:30]
    safe_code = "".join(c if c.isalnum() else "_" for c in (handover.code or f"BAST_{handover.pk}"))
    filename = f"{safe_code}_{safe_receiver}.pdf"
    disposition = 'attachment' if request.GET.get('download') == '1' else 'inline'

    response = HttpResponse(pdf_bytes, content_type='application/pdf')
    response['Content-Disposition'] = f'{disposition}; filename="{filename}"'
    return response


@login_required
def item_handover_excel_view(request, pk):
    """
    Unduh Berita Acara Serah Terima Barang Asrama dalam format Excel (.xlsx).
    """
    from django.http import HttpResponse
    from .models import ItemHandover
    from .handover_doc_generator import generate_item_handover_excel_bytes

    handover = get_object_or_404(ItemHandover, pk=pk)
    excel_bytes = generate_item_handover_excel_bytes(handover)

    safe_receiver = "".join(c if c.isalnum() else "_" for c in (handover.receiver_name or "Penerima"))[:30]
    safe_code = "".join(c if c.isalnum() else "_" for c in (handover.code or f"BAST_{handover.pk}"))
    filename = f"{safe_code}_{safe_receiver}.xlsx"

    response = HttpResponse(excel_bytes, content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response


@login_required
def item_handovers_recap_pdf_view(request):
    """
    Cetak / Unduh Rekapitulasi Berita Acara Serah Terima Barang Asrama dalam format PDF (Landscape).
    """
    from django.http import HttpResponse
    from .models import ItemHandover
    from .handover_doc_generator import generate_item_handovers_recap_pdf_bytes

    search_q = request.GET.get('q', '').strip()
    start_date = request.GET.get('start_date', '').strip()
    end_date = request.GET.get('end_date', '').strip()

    handovers_qs = ItemHandover.objects.select_related('created_by').all()

    if search_q:
        handovers_qs = handovers_qs.filter(
            Q(code__icontains=search_q)
            | Q(receiver_name__icontains=search_q)
            | Q(receiver_nip__icontains=search_q)
            | Q(receiver_institution__icontains=search_q)
            | Q(receiver_position__icontains=search_q)
            | Q(giver_name__icontains=search_q)
            | Q(giver_nip__icontains=search_q)
            | Q(item_summary__icontains=search_q)
            | Q(purpose__icontains=search_q)
            | Q(notes__icontains=search_q)
        )

    if start_date:
        handovers_qs = handovers_qs.filter(handover_date__gte=start_date)
    if end_date:
        handovers_qs = handovers_qs.filter(handover_date__lte=end_date)

    pdf_bytes = generate_item_handovers_recap_pdf_bytes(
        list(handovers_qs), search_query=search_q, date_start=start_date, date_end=end_date
    )
    date_code = timezone.localdate().strftime('%Y%m%d')
    filename = f"Rekap_Serah_Terima_Barang_Asrama_{date_code}.pdf"
    disposition = 'attachment' if request.GET.get('download') == '1' else 'inline'

    response = HttpResponse(pdf_bytes, content_type='application/pdf')
    response['Content-Disposition'] = f'{disposition}; filename="{filename}"'
    return response


@login_required
def item_handovers_recap_excel_view(request):
    """
    Unduh Rekapitulasi Berita Acara Serah Terima Barang Asrama dalam format Excel (.xlsx).
    """
    from django.http import HttpResponse
    from .models import ItemHandover
    from .handover_doc_generator import generate_item_handovers_recap_excel_bytes

    search_q = request.GET.get('q', '').strip()
    start_date = request.GET.get('start_date', '').strip()
    end_date = request.GET.get('end_date', '').strip()

    handovers_qs = ItemHandover.objects.select_related('created_by').all()

    if search_q:
        handovers_qs = handovers_qs.filter(
            Q(code__icontains=search_q)
            | Q(receiver_name__icontains=search_q)
            | Q(receiver_nip__icontains=search_q)
            | Q(receiver_institution__icontains=search_q)
            | Q(receiver_position__icontains=search_q)
            | Q(giver_name__icontains=search_q)
            | Q(giver_nip__icontains=search_q)
            | Q(item_summary__icontains=search_q)
            | Q(purpose__icontains=search_q)
            | Q(notes__icontains=search_q)
        )

    if start_date:
        handovers_qs = handovers_qs.filter(handover_date__gte=start_date)
    if end_date:
        handovers_qs = handovers_qs.filter(handover_date__lte=end_date)

    excel_bytes = generate_item_handovers_recap_excel_bytes(
        handovers_qs, search_query=search_q, date_start=start_date, date_end=end_date
    )
    date_code = timezone.localdate().strftime('%Y%m%d')
    filename = f"Rekap_Serah_Terima_Barang_Asrama_{date_code}.xlsx"

    response = HttpResponse(excel_bytes, content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response
