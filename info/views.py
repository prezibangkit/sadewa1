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
    HouseholdReportSetting, OvertimeReport, NeedReport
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


def _can_edit_inventory_condition(user):
    """
    Hanya Super Admin (role='Admin' / is_superuser) dan Admin Asrama
    (code='admin_asrama' / nama tampilan 'Admin Asrama') yang berhak
    mengubah Persentase & Kondisi Barang Inventaris Ruangan.
    """
    if not user or not getattr(user, 'is_authenticated', False):
        return False
    if getattr(user, 'is_superuser', False):
        return True
    role_code = str(getattr(user, 'role', '') or '').strip().lower()
    role_name = str(getattr(user, 'role_display_name', '') or '').strip().lower()
    if role_code in {'admin', 'super_admin', 'super admin', 'admin_asrama', 'admin asrama'}:
        return True
    if role_name in {'super admin', 'admin asrama'}:
        return True
    return False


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
    can_edit_condition = _can_edit_inventory_condition(request.user)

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
            if can_edit_condition:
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
            if not can_edit_condition:
                err_msg = 'Akses ditolak: Hanya Super Admin dan Admin Asrama yang dapat mengubah Persentase & Kondisi Barang.'
                if is_ajax:
                    return JsonResponse({'status': 'error', 'message': err_msg}, status=403)
                messages.error(request, err_msg)
                return _redirect_inventory_rooms_preserving_filters(request)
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
        'can_edit_condition': can_edit_condition,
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


def _get_filtered_inventory_rooms_export_data(request):
    """Helper untuk mengambil data Daftar Inventaris Ruangan sesuai filter aktif."""
    q = (request.GET.get('q') or '').strip()
    building_id = (request.GET.get('building') or '').strip()
    room_id = (request.GET.get('room') or '').strip()
    condition = (request.GET.get('condition') or '').strip()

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
    ).order_by('room__building__order', 'room__key', 'item_name')

    building_label = ''
    if building_id.isdigit():
        b_obj = Building.objects.filter(pk=int(building_id)).first()
        if b_obj:
            building_label = b_obj.name

    room_label = ''
    if room_id.isdigit():
        r_obj = Room.objects.select_related('building').filter(pk=int(room_id)).first()
        if r_obj:
            room_label = f"{r_obj.key} ({r_obj.building.name})"

    def _cond_tier_info(pct_val):
        if pct_val >= 91:
            return 'Kondisi Prima / Sangat Baik', '#059669'
        if pct_val >= 81:
            return 'Kondisi Baik / Layak Pakai', '#0D9488'
        if pct_val >= 71:
            return 'Rusak Ringan / Perlu Perawatan', '#D97706'
        return 'Rusak / Prioritas Perbaikan & Ganti', '#DC2626'

    def _fmt_pct(val):
        r = round(float(val), 1)
        return f"{int(r)}%" if r.is_integer() else f"{r:.1f}%"

    items = list(items_qs)
    total_qty = sum(int(it.quantity or 0) for it in items)

    # Hitung prosentase rata-rata kondisi per kamar (berbobot berdasarkan kuantitas unit)
    room_buckets = {}
    room_order = []
    overall_weighted_sum = 0.0
    overall_weight = 0
    overall_simple_sum = 0.0

    for it in items:
        qty = max(0, int(it.quantity or 0))
        pct = float(it.condition_percentage if it.condition_percentage is not None else 100)
        weight = qty if qty > 0 else 1

        overall_weighted_sum += pct * weight
        overall_weight += weight
        overall_simple_sum += pct

        r_key = it.room_id if it.room_id else 'gudang_umum'
        if r_key not in room_buckets:
            room_order.append(r_key)
            room_buckets[r_key] = {
                'building_name': it.room.building.name if it.room else 'Gudang Umum',
                'room_label': f"{it.room.key} (Lt. {it.room.floor})" if it.room else 'Gudang Umum',
                'item_count': 0,
                'total_qty': 0,
                'weighted_sum': 0.0,
                'weight_total': 0,
            }
        b = room_buckets[r_key]
        b['item_count'] += 1
        b['total_qty'] += qty
        b['weighted_sum'] += pct * weight
        b['weight_total'] += weight

    room_averages = []
    for r_key in room_order:
        b = room_buckets[r_key]
        avg_val = (b['weighted_sum'] / b['weight_total']) if b['weight_total'] > 0 else 0.0
        tier_label, tier_color = _cond_tier_info(avg_val)
        room_averages.append({
            'building_name': b['building_name'],
            'room_label': b['room_label'],
            'item_count': b['item_count'],
            'total_qty': b['total_qty'],
            'avg_pct': round(avg_val, 1),
            'avg_pct_display': _fmt_pct(avg_val),
            'condition_label': tier_label,
            'condition_color': tier_color,
        })

    if items:
        overall_avg_val = (overall_weighted_sum / overall_weight) if overall_weight > 0 else (overall_simple_sum / len(items))
        overall_avg_label, overall_avg_color = _cond_tier_info(overall_avg_val)
        overall_avg_display = _fmt_pct(overall_avg_val)
    else:
        overall_avg_val = 0.0
        overall_avg_label, overall_avg_color = '-', '#64748B'
        overall_avg_display = '0%'

    return {
        'items': items,
        'room_averages': room_averages,
        'total_items': len(items),
        'total_qty': total_qty,
        'overall_avg_pct': round(overall_avg_val, 1),
        'overall_avg_display': overall_avg_display,
        'overall_avg_label': overall_avg_label,
        'overall_avg_color': overall_avg_color,
        'q': q,
        'building_label': building_label,
        'room_label': room_label,
        'condition': condition,
    }


@login_required
def inventory_rooms_export_pdf_view(request):
    """Export Daftar Inventaris Fasilitas & Perlengkapan Ruangan ke PDF (Landscape A4)."""
    from xml.sax.saxutils import escape as xml_escape
    from PIL import Image as PILImage
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.pdfgen import canvas as rl_canvas
    from reportlab.platypus import Image as RLImage, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    data = _get_filtered_inventory_rooms_export_data(request)
    items = data['items']
    report_setting = HouseholdReportSetting.get_solo()

    class RoomInvNumberedCanvas(rl_canvas.Canvas):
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
            self.line(1.4 * cm, 1.3 * cm, page_w - 1.4 * cm, 1.3 * cm)
            self.setFont('Helvetica', 8)
            self.setFillColor(colors.HexColor('#64748B'))
            self.drawString(1.4 * cm, 0.9 * cm, 'Portal SADEWA - Daftar Inventaris Ruangan BP3 Curug')
            self.drawRightString(page_w - 1.4 * cm, 0.9 * cm, f'Halaman {self._pageNumber} dari {page_count}')
            self.restoreState()

    buf = io.BytesIO()
    page_size = landscape(A4)
    doc = SimpleDocTemplate(
        buf,
        pagesize=page_size,
        leftMargin=1.4 * cm,
        rightMargin=1.4 * cm,
        topMargin=1.3 * cm,
        bottomMargin=1.7 * cm,
        title='Laporan Daftar Inventaris Ruangan Asrama',
    )
    usable_w = page_size[0] - 2.8 * cm

    styles = getSampleStyleSheet()
    st_title = ParagraphStyle('RITitle', parent=styles['Normal'], fontName='Helvetica-Bold', fontSize=14, leading=18, alignment=TA_CENTER, textColor=colors.HexColor('#0F172A'))
    st_sub = ParagraphStyle('RISub', parent=styles['Normal'], fontName='Helvetica', fontSize=9, leading=13, alignment=TA_CENTER, textColor=colors.HexColor('#475569'))
    st_th = ParagraphStyle('RITH', parent=styles['Normal'], fontName='Helvetica-Bold', fontSize=8, leading=10.5, alignment=TA_CENTER, textColor=colors.white)
    st_td_c = ParagraphStyle('RITDC', parent=styles['Normal'], fontName='Helvetica', fontSize=8, leading=11, alignment=TA_CENTER, textColor=colors.HexColor('#0F172A'))
    st_sign = ParagraphStyle('RISign', parent=styles['Normal'], fontName='Helvetica', fontSize=9, leading=13, alignment=TA_CENTER, textColor=colors.HexColor('#0F172A'))

    meta_parts = []
    if data['building_label']:
        meta_parts.append(f"Gedung: <b>{xml_escape(data['building_label'])}</b>")
    if data['room_label']:
        meta_parts.append(f"Kamar / Ruangan: <b>{xml_escape(data['room_label'])}</b>")
    if data['condition']:
        meta_parts.append(f"Kondisi: <b>{xml_escape(data['condition'])}</b>")
    if data['q']:
        meta_parts.append(f"Pencarian: <b>{xml_escape(data['q'])}</b>")
    meta_parts.append(f"Dicetak: {timezone.localtime().strftime('%d/%m/%Y %H:%M')} WIB")

    story = [
        Paragraph('LAPORAN DAFTAR INVENTARIS FASILITAS &amp; PERLENGKAPAN RUANGAN', st_title),
        Paragraph('Unit Asrama, Kelas, &amp; Tata Boga — Balai Pendidikan dan Pelatihan Penerbangan (BP3) Curug', st_sub),
        Spacer(1, 0.15 * cm),
        Paragraph(' &nbsp;|&nbsp; '.join(meta_parts), st_sub),
        Spacer(1, 0.35 * cm),
    ]

    has_notes = any((it.notes or '').strip() for it in items)
    headers = [
        Paragraph('NO', st_th),
        Paragraph('NAMA BARANG', st_th),
        Paragraph('GEDUNG', st_th),
        Paragraph('KAMAR / RUANGAN', st_th),
        Paragraph('JUMLAH', st_th),
        Paragraph('PERSENTASE', st_th),
        Paragraph('KONDISI BARANG', st_th),
    ]
    if has_notes:
        headers.append(Paragraph('KETERANGAN', st_th))

    table_rows = [headers]
    for idx, it in enumerate(items, start=1):
        building_name = it.room.building.name if it.room else 'Gudang Umum'
        room_str = f"{it.room.key} (Lt. {it.room.floor})" if it.room else 'Gudang Umum'
        pct = int(it.condition_percentage if it.condition_percentage is not None else 100)
        cond_label = it.condition or it.condition_tier_label
        cond_color = '#059669' if pct >= 81 else ('#D97706' if pct >= 71 else '#DC2626')

        row_cells = [
            Paragraph(str(idx), st_td_c),
            Paragraph(f"<b>{xml_escape(it.item_name)}</b>", st_td_c),
            Paragraph(xml_escape(building_name), st_td_c),
            Paragraph(xml_escape(room_str), st_td_c),
            Paragraph(f"{it.quantity} unit", st_td_c),
            Paragraph(f"<b>{pct}%</b>", st_td_c),
            Paragraph(f"<font color='{cond_color}'><b>{xml_escape(cond_label)}</b></font>", st_td_c),
        ]
        if has_notes:
            row_cells.append(Paragraph(xml_escape((it.notes or '').strip() or '-'), st_td_c))
        table_rows.append(row_cells)

    if len(table_rows) == 1:
        empty_row = [Paragraph('-', st_td_c), Paragraph('Tidak ada data inventaris ruangan sesuai filter.', st_td_c)] + [Paragraph('-', st_td_c)] * (len(headers) - 2)
        table_rows.append(empty_row)
    else:
        tot_row = [
            Paragraph('', st_td_c),
            Paragraph(f"<b>TOTAL ({data['total_items']} Item)</b>", st_td_c),
            Paragraph('', st_td_c),
            Paragraph('', st_td_c),
            Paragraph(f"<b>{data['total_qty']} unit</b>", st_td_c),
            Paragraph(f"<b>{xml_escape(data['overall_avg_display'])}</b>", st_td_c),
            Paragraph(f"<font color='{data['overall_avg_color']}'><b>{xml_escape(data['overall_avg_label'])}</b></font>", st_td_c),
        ]
        if has_notes:
            tot_row.append(Paragraph('', st_td_c))
        table_rows.append(tot_row)

    if has_notes:
        fixed = [1.1, 5.2, 3.2, 4.0, 2.2, 2.4, 4.4]
        col_widths = [w * cm for w in fixed] + [usable_w - sum(fixed) * cm]
    else:
        fixed = [1.2, 6.6, 3.8, 4.8, 2.5, 2.6]
        col_widths = [w * cm for w in fixed] + [usable_w - sum(fixed) * cm]

    tbl = Table(table_rows, colWidths=col_widths, repeatRows=1)
    tbl_style = [
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#312E81')),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#F8FAFC')]),
        ('GRID', (0, 0), (-1, -1), 0.45, colors.HexColor('#CBD5E1')),
        ('BOX', (0, 0), (-1, -1), 0.8, colors.HexColor('#0F172A')),
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('TOPPADDING', (0, 0), (-1, -1), 5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
        ('LEFTPADDING', (0, 0), (-1, -1), 4),
        ('RIGHTPADDING', (0, 0), (-1, -1), 4),
    ]
    if items:
        tbl_style.append(('BACKGROUND', (0, -1), (-1, -1), colors.HexColor('#EEF2FF')))
    tbl.setStyle(TableStyle(tbl_style))

    # Bangun Blok Tanda Tangan Mengetahui Kepala Unit Asrama + TTD + Nama + NIP terlebih dahulu
    # agar tingginya dapat dihitung dan digabungkan (KeepTogether) dengan tabel di atasnya
    sig_png_bytes = report_setting.get_signature_png_bytes()
    if sig_png_bytes:
        try:
            pil_im = PILImage.open(io.BytesIO(sig_png_bytes))
            iw, ih = pil_im.size
            ratio = min((3.8 * cm) / max(iw, 1), (1.65 * cm) / max(ih, 1))
            sig_flowable = RLImage(io.BytesIO(sig_png_bytes), width=iw * ratio, height=ih * ratio)
            sig_flowable.hAlign = 'CENTER'
        except Exception:
            sig_flowable = Spacer(1, 1.5 * cm)
    else:
        sig_flowable = Spacer(1, 1.5 * cm)

    today_indo = _format_indo_date_label(timezone.localdate())
    head_title_txt = xml_escape(report_setting.head_title or 'Kepala Unit Asrama')
    head_name_txt = xml_escape(report_setting.head_name or 'ADE SUGANDI')
    head_nip_txt = xml_escape(report_setting.formatted_nip)

    sign_block = [
        Paragraph(f"Curug, {xml_escape(today_indo)}<br/>Mengetahui,<br/><b>{head_title_txt}</b>", st_sign),
        Spacer(1, 0.15 * cm),
        sig_flowable,
        Spacer(1, 0.15 * cm),
        Paragraph(f"<b><u>{head_name_txt}</u></b><br/><font size='8' color='#334155'>{head_nip_txt}</font>", st_sign),
    ]
    sign_w = 7.4 * cm
    sign_wrapper = Table([[Paragraph('', st_td_c), sign_block]], colWidths=[usable_w - sign_w, sign_w])
    sign_wrapper.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('ALIGN', (1, 0), (1, 0), 'CENTER'),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
    ]))

    usable_h = page_size[1] - 1.3 * cm - 1.7 * cm
    _, sig_h = sign_wrapper.wrap(usable_w, usable_h)

    # Tabel 2: Rekapitulasi Prosentase Rata-Rata Kondisi per Kamar / Ruangan
    # Digabungkan dengan blok TTD melalui KeepTogether agar TTD TIDAK PERNAH berdiri sendiri di halaman terakhir
    room_averages = data['room_averages']
    if room_averages:
        story.append(tbl)
        st_sec_room = ParagraphStyle('RISecRoom', parent=styles['Normal'], fontName='Helvetica-Bold', fontSize=10.5, leading=14, alignment=TA_CENTER, textColor=colors.HexColor('#1E3A8A'))
        sec_heading = Paragraph('REKAPITULASI PROSENTASE RATA-RATA KONDISI PER KAMAR / RUANGAN', st_sec_room)

        avg_hdr_row = [
            Paragraph('NO', st_th),
            Paragraph('GEDUNG', st_th),
            Paragraph('KAMAR / RUANGAN', st_th),
            Paragraph('JUMLAH ITEM', st_th),
            Paragraph('TOTAL UNIT', st_th),
            Paragraph('RATA-RATA KONDISI (%)', st_th),
            Paragraph('STATUS KONDISI RATA-RATA', st_th),
        ]
        avg_data_rows = []
        for idx, ra in enumerate(room_averages, start=1):
            avg_data_rows.append([
                Paragraph(str(idx), st_td_c),
                Paragraph(f"<b>{xml_escape(ra['building_name'])}</b>", st_td_c),
                Paragraph(f"<b>{xml_escape(ra['room_label'])}</b>", st_td_c),
                Paragraph(f"{ra['item_count']} item", st_td_c),
                Paragraph(f"{ra['total_qty']} unit", st_td_c),
                Paragraph(f"<b>{xml_escape(ra['avg_pct_display'])}</b>", st_td_c),
                Paragraph(f"<font color='{ra['condition_color']}'><b>{xml_escape(ra['condition_label'])}</b></font>", st_td_c),
            ])
        avg_total_row = [
            Paragraph('', st_td_c),
            Paragraph(f"<b>RATA-RATA KESELURUHAN ({len(room_averages)} Kamar)</b>", st_td_c),
            Paragraph('', st_td_c),
            Paragraph(f"<b>{data['total_items']} item</b>", st_td_c),
            Paragraph(f"<b>{data['total_qty']} unit</b>", st_td_c),
            Paragraph(f"<b>{xml_escape(data['overall_avg_display'])}</b>", st_td_c),
            Paragraph(f"<font color='{data['overall_avg_color']}'><b>{xml_escape(data['overall_avg_label'])}</b></font>", st_td_c),
        ]

        fixed_avg = [1.2, 4.4, 5.2, 2.8, 2.8, 3.8]
        col_w_avg = [w * cm for w in fixed_avg] + [usable_w - sum(fixed_avg) * cm]

        def _make_avg_table(rows_list, include_total_bg=True):
            t = Table(rows_list, colWidths=col_w_avg, repeatRows=1)
            st_list = [
                ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#0F766E')),
                ('ROWBACKGROUNDS', (0, 1), (-1, -2 if include_total_bg else -1), [colors.white, colors.HexColor('#F8FAFC')]),
                ('GRID', (0, 0), (-1, -1), 0.45, colors.HexColor('#CBD5E1')),
                ('BOX', (0, 0), (-1, -1), 0.8, colors.HexColor('#0F172A')),
                ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
                ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
                ('TOPPADDING', (0, 0), (-1, -1), 5),
                ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
                ('LEFTPADDING', (0, 0), (-1, -1), 4),
                ('RIGHTPADDING', (0, 0), (-1, -1), 4),
            ]
            if include_total_bg:
                st_list.append(('BACKGROUND', (0, -1), (-1, -1), colors.HexColor('#CCFBF1')))
            t.setStyle(TableStyle(st_list))
            return t

        full_avg_rows = [avg_hdr_row] + avg_data_rows + [avg_total_row]
        tbl_avg_full = _make_avg_table(full_avg_rows, include_total_bg=True)
        _, sec_h = sec_heading.wrap(usable_w, usable_h)
        _, avg_h = tbl_avg_full.wrap(usable_w, 100000)

        if sec_h + 0.18 * cm + avg_h + 0.45 * cm + sig_h <= usable_h - 0.4 * cm:
            # Seluruh tabel Rekapitulasi + TTD muat dalam 1 halaman -> ikat bersama dalam KeepTogether
            # sehingga jika TTD pindah halaman, seluruh tabel Rekapitulasi ikut pindah ke halaman terakhir
            story.append(Spacer(1, 0.45 * cm))
            story.append(KeepTogether([
                sec_heading,
                Spacer(1, 0.18 * cm),
                tbl_avg_full,
                Spacer(1, 0.45 * cm),
                sign_wrapper,
            ]))
        else:
            # Jika tabel Rekapitulasi sangat panjang (> 1 halaman), ikat baris-baris akhir + baris total
            # bersama blok TTD agar TTD tetap selalu didampingi bagian akhir tabel pada halaman terakhir
            tail_count = min(2, len(avg_data_rows))
            head_rows = [avg_hdr_row] + avg_data_rows[:-tail_count]
            tail_rows = [avg_hdr_row] + avg_data_rows[-tail_count:] + [avg_total_row]
            story.append(Spacer(1, 0.45 * cm))
            story.append(sec_heading)
            story.append(Spacer(1, 0.18 * cm))
            if len(head_rows) > 1:
                story.append(_make_avg_table(head_rows, include_total_bg=False))
                story.append(Spacer(1, 0.2 * cm))
            story.append(KeepTogether([
                _make_avg_table(tail_rows, include_total_bg=True),
                Spacer(1, 0.45 * cm),
                sign_wrapper,
            ]))
    else:
        story.append(KeepTogether([
            tbl,
            Spacer(1, 0.45 * cm),
            sign_wrapper,
        ]))

    doc.build(story, canvasmaker=RoomInvNumberedCanvas)
    today_tag = timezone.localdate().strftime('%Y%m%d')
    response = HttpResponse(buf.getvalue(), content_type='application/pdf')
    disposition = 'attachment' if request.GET.get('download') == '1' else 'inline'
    response['Content-Disposition'] = f'{disposition}; filename="Daftar_Inventaris_Ruangan_{today_tag}.pdf"'
    return response


@login_required
def inventory_rooms_export_excel_view(request):
    """Export Daftar Inventaris Fasilitas & Perlengkapan Ruangan ke Excel (.xlsx)."""
    import openpyxl
    from openpyxl.drawing.image import Image as XLImage
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.pagebreak import Break
    from PIL import Image as PILImage

    data = _get_filtered_inventory_rooms_export_data(request)
    items = data['items']
    report_setting = HouseholdReportSetting.get_solo()
    sig_png_bytes = report_setting.get_signature_png_bytes()
    today_indo = _format_indo_date_label(timezone.localdate())

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Inventaris Ruangan'
    ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_margins.top = 0.55
    ws.page_margins.bottom = 0.65
    ws.page_margins.left = 0.45
    ws.page_margins.right = 0.45
    ws.oddFooter.left.text = 'Portal SADEWA - Daftar Inventaris Ruangan BP3 Curug'
    ws.oddFooter.right.text = 'Halaman &P dari &N'

    thin_side = Side(style='thin', color='CBD5E1')
    border_all = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

    has_notes = any((it.notes or '').strip() for it in items)
    headers = ['NO', 'NAMA BARANG', 'GEDUNG', 'KAMAR / RUANGAN', 'JUMLAH (UNIT)', 'PERSENTASE (%)', 'KONDISI BARANG']
    col_widths = [8, 32, 22, 24, 16, 17, 32]
    if has_notes:
        headers.append('KETERANGAN')
        col_widths.append(30)

    last_col = get_column_letter(len(headers))
    ws.merge_cells(f'A1:{last_col}1')
    ws['A1'] = 'LAPORAN DAFTAR INVENTARIS FASILITAS & PERLENGKAPAN RUANGAN'
    ws['A1'].font = Font(name='Calibri', size=13, bold=True, color='0F172A')
    ws['A1'].alignment = Alignment(horizontal='center', vertical='center')
    ws.row_dimensions[1].height = 24

    filter_parts = []
    if data['building_label']:
        filter_parts.append(f"Gedung: {data['building_label']}")
    if data['room_label']:
        filter_parts.append(f"Kamar / Ruangan: {data['room_label']}")
    if data['condition']:
        filter_parts.append(f"Kondisi: {data['condition']}")
    if data['q']:
        filter_parts.append(f"Pencarian: {data['q']}")
    filter_parts.append(f"Dicetak: {timezone.localtime().strftime('%d/%m/%Y %H:%M')} WIB")

    ws.merge_cells(f'A2:{last_col}2')
    ws['A2'] = ' | '.join(filter_parts)
    ws['A2'].font = Font(name='Calibri', size=10, italic=True, color='475569')
    ws['A2'].alignment = Alignment(horizontal='center', vertical='center')

    h_fill = PatternFill(start_color='312E81', end_color='312E81', fill_type='solid')
    h_font = Font(name='Calibri', size=10, bold=True, color='FFFFFF')
    ws.row_dimensions[4].height = 24
    for c_idx, h_text in enumerate(headers, start=1):
        cell = ws.cell(row=4, column=c_idx, value=h_text)
        cell.fill = h_fill
        cell.font = h_font
        cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
        cell.border = border_all
        ws.column_dimensions[get_column_letter(c_idx)].width = max(col_widths[c_idx - 1], len(h_text) + 5)

    row_num = 5
    for idx, it in enumerate(items, start=1):
        building_name = it.room.building.name if it.room else 'Gudang Umum'
        room_str = f"{it.room.key} (Lt. {it.room.floor})" if it.room else 'Gudang Umum'
        pct = int(it.condition_percentage if it.condition_percentage is not None else 100)
        cond_label = it.condition or it.condition_tier_label
        vals = [idx, it.item_name, building_name, room_str, it.quantity, f'{pct}%', cond_label]
        if has_notes:
            vals.append((it.notes or '').strip() or '-')
        for c_idx, val in enumerate(vals, start=1):
            cell = ws.cell(row=row_num, column=c_idx, value=val)
            cell.font = Font(name='Calibri', size=10, color='0F172A')
            cell.border = border_all
            cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
        row_num += 1

    tot_fill = PatternFill(start_color='EEF2FF', end_color='EEF2FF', fill_type='solid')
    c_lbl = ws.cell(row=row_num, column=2, value=f"TOTAL ({data['total_items']} Item)")
    c_lbl.font = Font(name='Calibri', size=10, bold=True)
    c_lbl.alignment = Alignment(horizontal='center', vertical='center')
    c_qty = ws.cell(row=row_num, column=5, value=data['total_qty'])
    c_qty.font = Font(name='Calibri', size=10, bold=True)
    c_qty.alignment = Alignment(horizontal='center', vertical='center')
    c_avg = ws.cell(row=row_num, column=6, value=data['overall_avg_display'])
    c_avg.font = Font(name='Calibri', size=10, bold=True)
    c_avg.alignment = Alignment(horizontal='center', vertical='center')
    c_avg_lbl = ws.cell(row=row_num, column=7, value=data['overall_avg_label'])
    c_avg_lbl.font = Font(name='Calibri', size=10, bold=True)
    c_avg_lbl.alignment = Alignment(horizontal='center', vertical='center')
    for c_idx in range(1, len(headers) + 1):
        ws.cell(row=row_num, column=c_idx).border = border_all
        ws.cell(row=row_num, column=c_idx).fill = tot_fill

    def _append_room_signature_block(target_ws, after_row, total_cols):
        sig_start_col = max(1, total_cols - 2)
        c1 = get_column_letter(sig_start_col)
        c2 = get_column_letter(total_cols)
        r = after_row + 2

        target_ws.merge_cells(f'{c1}{r}:{c2}{r}')
        target_ws[f'{c1}{r}'] = f'Curug, {today_indo}'
        target_ws[f'{c1}{r}'].font = Font(name='Calibri', size=10, color='0F172A')
        target_ws[f'{c1}{r}'].alignment = Alignment(horizontal='center', vertical='center')
        r += 1

        target_ws.merge_cells(f'{c1}{r}:{c2}{r}')
        target_ws[f'{c1}{r}'] = 'Mengetahui,'
        target_ws[f'{c1}{r}'].font = Font(name='Calibri', size=10, color='0F172A')
        target_ws[f'{c1}{r}'].alignment = Alignment(horizontal='center', vertical='center')
        r += 1

        target_ws.merge_cells(f'{c1}{r}:{c2}{r}')
        target_ws[f'{c1}{r}'] = report_setting.head_title or 'Kepala Unit Asrama'
        target_ws[f'{c1}{r}'].font = Font(name='Calibri', size=10, bold=True, color='0F172A')
        target_ws[f'{c1}{r}'].alignment = Alignment(horizontal='center', vertical='center')
        r += 1

        img_anchor_row = r
        for offset in range(3):
            target_ws.row_dimensions[r + offset].height = 20
        if sig_png_bytes:
            try:
                pil_im = PILImage.open(io.BytesIO(sig_png_bytes))
                iw, ih = pil_im.size
                ratio = min(135.0 / max(iw, 1), 54.0 / max(ih, 1))
                xl_img = XLImage(io.BytesIO(sig_png_bytes))
                xl_img.width = int(iw * ratio)
                xl_img.height = int(ih * ratio)
                mid_col = get_column_letter(min(total_cols, sig_start_col + 1))
                target_ws.add_image(xl_img, f'{mid_col}{img_anchor_row}')
            except Exception:
                pass
        r += 3

        target_ws.merge_cells(f'{c1}{r}:{c2}{r}')
        target_ws[f'{c1}{r}'] = report_setting.head_name or 'ADE SUGANDI'
        target_ws[f'{c1}{r}'].font = Font(name='Calibri', size=10, bold=True, underline='single', color='0F172A')
        target_ws[f'{c1}{r}'].alignment = Alignment(horizontal='center', vertical='center')
        r += 1

        target_ws.merge_cells(f'{c1}{r}:{c2}{r}')
        target_ws[f'{c1}{r}'] = report_setting.formatted_nip
        target_ws[f'{c1}{r}'].font = Font(name='Calibri', size=9, color='334155')
        target_ws[f'{c1}{r}'].alignment = Alignment(horizontal='center', vertical='center')

    # Helper mencegah blok TTD berdiri sendiri di halaman terakhir saat dicetak dari Excel
    PAGE_USABLE_PT = 465.0
    SIG_BLOCK_PT = 148.0

    def _estimate_sheet_rows_pt(target_ws, r_start, r_end, default_row_pt=18.0):
        total_pt = 0.0
        for rr in range(r_start, r_end + 1):
            h = target_ws.row_dimensions[rr].height
            total_pt += float(h) if h else default_row_pt
        return total_pt

    def _prevent_orphan_signature_break(target_ws, block_start_row, block_data_start_row, block_end_row):
        """
        Jika posisi akhir tabel + tinggi blok TTD melampaui batas halaman cetak:
        - Bila seluruh tabel di atas TTD + blok TTD muat dalam 1 halaman, pindahkan seluruh tabel ikut ke halaman terakhir bersama TTD.
        - Bila tabel sangat panjang (> 1 halaman), pindahkan baris-baris akhir + baris total ikut ke halaman terakhir bersama TTD.
        """
        if block_end_row < block_start_row:
            return
        h_before = _estimate_sheet_rows_pt(target_ws, 1, block_start_row - 1) if block_start_row > 1 else 0.0
        h_block = _estimate_sheet_rows_pt(target_ws, block_start_row, block_end_row)
        pos_before = h_before % PAGE_USABLE_PT
        pos_after = (h_before + h_block) % PAGE_USABLE_PT

        # Cek apakah TTD akan terdorong ke halaman baru sendirian
        if (pos_after + SIG_BLOCK_PT > PAGE_USABLE_PT) or (pos_before + h_block + SIG_BLOCK_PT > PAGE_USABLE_PT and pos_before > 0):
            if block_start_row > 1 and (h_block + SIG_BLOCK_PT <= PAGE_USABLE_PT):
                # Pindahkan seluruh tabel di atasnya bersama blok TTD ke halaman terakhir
                target_ws.row_breaks.append(Break(id=block_start_row - 1))
            elif block_end_row - block_data_start_row >= 2:
                # Tabel panjang: tarik 2 baris terakhir + baris total ikut ke halaman terakhir bersama TTD
                break_before = max(block_data_start_row, block_end_row - 2)
                if break_before > 1:
                    target_ws.row_breaks.append(Break(id=break_before - 1))

    room_averages = data['room_averages']
    avg_headers = ['NO', 'GEDUNG', 'KAMAR / RUANGAN', 'JUMLAH ITEM', 'TOTAL UNIT', 'RATA-RATA KONDISI (%)', 'STATUS KONDISI RATA-RATA']
    avg_hdr_fill = PatternFill(start_color='0F766E', end_color='0F766E', fill_type='solid')
    avg_tot_fill = PatternFill(start_color='CCFBF1', end_color='CCFBF1', fill_type='solid')

    # Rekapitulasi Prosentase Rata-Rata per Kamar langsung di bawah tabel utama Sheet 1
    if room_averages:
        row_num += 2
        recap_start_row = row_num
        ws.merge_cells(f'A{row_num}:{last_col}{row_num}')
        ws[f'A{row_num}'] = 'REKAPITULASI PROSENTASE RATA-RATA KONDISI PER KAMAR / RUANGAN'
        ws[f'A{row_num}'].font = Font(name='Calibri', size=11, bold=True, color='0F766E')
        ws[f'A{row_num}'].alignment = Alignment(horizontal='center', vertical='center')
        ws.row_dimensions[row_num].height = 22
        row_num += 1

        ws.row_dimensions[row_num].height = 24
        for c_idx, h_text in enumerate(avg_headers, start=1):
            c = ws.cell(row=row_num, column=c_idx, value=h_text)
            c.fill = avg_hdr_fill
            c.font = h_font
            c.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
            c.border = border_all
        row_num += 1
        recap_data_start_row = row_num

        for idx, ra in enumerate(room_averages, start=1):
            vals = [idx, ra['building_name'], ra['room_label'], ra['item_count'], ra['total_qty'], ra['avg_pct_display'], ra['condition_label']]
            for c_idx, val in enumerate(vals, start=1):
                c = ws.cell(row=row_num, column=c_idx, value=val)
                c.font = Font(name='Calibri', size=10, color='0F172A', bold=(c_idx == 6))
                c.border = border_all
                c.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
            row_num += 1

        tot_avg_vals = ['', f"RATA-RATA KESELURUHAN ({len(room_averages)} Kamar)", '', data['total_items'], data['total_qty'], data['overall_avg_display'], data['overall_avg_label']]
        for c_idx, val in enumerate(tot_avg_vals, start=1):
            c = ws.cell(row=row_num, column=c_idx, value=val)
            c.font = Font(name='Calibri', size=10, bold=True, color='0F172A')
            c.border = border_all
            c.fill = avg_tot_fill
            c.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)

        _prevent_orphan_signature_break(ws, recap_start_row, recap_data_start_row, row_num)
    else:
        _prevent_orphan_signature_break(ws, 4, 5, row_num)

    _append_room_signature_block(ws, row_num, len(headers))

    # Sheet 2: Rata-Rata per Kamar (Khusus Rekapitulasi Prosentase per Kamar)
    ws_avg = wb.create_sheet(title='Rata-Rata per Kamar')
    ws_avg.page_setup.orientation = ws_avg.ORIENTATION_LANDSCAPE
    ws_avg.page_setup.paperSize = ws_avg.PAPERSIZE_A4
    ws_avg.page_setup.fitToWidth = 1
    ws_avg.page_setup.fitToHeight = 0
    ws_avg.sheet_properties.pageSetUpPr.fitToPage = True
    ws_avg.page_margins.top = 0.55
    ws_avg.page_margins.bottom = 0.65
    ws_avg.page_margins.left = 0.45
    ws_avg.page_margins.right = 0.45
    ws_avg.print_title_rows = '1:4'
    ws_avg.oddFooter.left.text = 'Portal SADEWA - Rekap Prosentase Rata-Rata per Kamar BP3 Curug'
    ws_avg.oddFooter.right.text = 'Halaman &P dari &N'

    avg_last_col = get_column_letter(len(avg_headers))
    ws_avg.merge_cells(f'A1:{avg_last_col}1')
    ws_avg['A1'] = 'REKAPITULASI PROSENTASE RATA-RATA KONDISI INVENTARIS PER KAMAR'
    ws_avg['A1'].font = Font(name='Calibri', size=13, bold=True, color='0F172A')
    ws_avg['A1'].alignment = Alignment(horizontal='center', vertical='center')
    ws_avg.row_dimensions[1].height = 24

    ws_avg.merge_cells(f'A2:{avg_last_col}2')
    ws_avg['A2'] = ' | '.join(filter_parts)
    ws_avg['A2'].font = Font(name='Calibri', size=10, italic=True, color='475569')
    ws_avg['A2'].alignment = Alignment(horizontal='center', vertical='center')

    avg_widths = [8, 24, 28, 16, 16, 24, 34]
    ws_avg.row_dimensions[4].height = 24
    for c_idx, h_text in enumerate(avg_headers, start=1):
        c = ws_avg.cell(row=4, column=c_idx, value=h_text)
        c.fill = avg_hdr_fill
        c.font = h_font
        c.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
        c.border = border_all
        ws_avg.column_dimensions[get_column_letter(c_idx)].width = max(avg_widths[c_idx - 1], len(h_text) + 5)

    r_avg = 5
    for idx, ra in enumerate(room_averages, start=1):
        vals = [idx, ra['building_name'], ra['room_label'], ra['item_count'], ra['total_qty'], ra['avg_pct_display'], ra['condition_label']]
        for c_idx, val in enumerate(vals, start=1):
            c = ws_avg.cell(row=r_avg, column=c_idx, value=val)
            c.font = Font(name='Calibri', size=10, color='0F172A', bold=(c_idx == 6))
            c.border = border_all
            c.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
        r_avg += 1

    tot_avg_vals2 = ['', f"RATA-RATA KESELURUHAN ({len(room_averages)} Kamar)", '', data['total_items'], data['total_qty'], data['overall_avg_display'], data['overall_avg_label']]
    for c_idx, val in enumerate(tot_avg_vals2, start=1):
        c = ws_avg.cell(row=r_avg, column=c_idx, value=val)
        c.font = Font(name='Calibri', size=10, bold=True, color='0F172A')
        c.border = border_all
        c.fill = avg_tot_fill
        c.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)

    _prevent_orphan_signature_break(ws_avg, 4, 5, r_avg)
    _append_room_signature_block(ws_avg, r_avg, len(avg_headers))

    buf = io.BytesIO()
    wb.save(buf)
    today_tag = timezone.localdate().strftime('%Y%m%d')
    response = HttpResponse(
        buf.getvalue(),
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    )
    response['Content-Disposition'] = f'attachment; filename="Daftar_Inventaris_Ruangan_{today_tag}.xlsx"'
    return response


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


def _is_household_admin(user):
    if not user or not user.is_authenticated:
        return False
    return bool(user.is_superuser or str(getattr(user, 'role', '')).lower() == 'admin')


def _can_view_household_stock_mutation(user):
    """
    Hanya Super Admin (role='Admin' / is_superuser) dan Admin Asrama
    (code='admin_asrama' / nama tampilan 'Admin Asrama') yang dapat melihat
    keterangan '+ masuk' dan '- keluar' pada kartu/tabel Stok Aktual.
    """
    return _can_edit_inventory_condition(user)


def _apply_household_stock_adjustment(item_id, new_stock, user, notes=''):
    """
    Menyesuaikan stok aktual HouseholdItem menjadi `new_stock` secara atomik
    dengan mencatat transaksi penyesuaian (HouseholdStockIn atau HouseholdStockOut)
    agar histori mutasi dan perhitungan stok (total_in - total_out) tetap konsisten.
    """
    with transaction.atomic():
        locked_item = HouseholdItem.objects.select_for_update().get(pk=item_id)
        old_stock = locked_item.current_stock
        diff = new_stock - old_stock
        clean_notes = (notes or '').strip()
        default_note = f'Penyesuaian stok oleh Admin ({old_stock} -> {new_stock} {locked_item.unit})'
        final_notes = f'{clean_notes} ({old_stock} -> {new_stock} {locked_item.unit})' if clean_notes else default_note

        if diff > 0:
            HouseholdStockIn.objects.create(
                item=locked_item,
                quantity=diff,
                date=timezone.localdate(),
                source_origin='Penyesuaian Stok (Admin)',
                notes=final_notes,
                recorded_by=user,
            )
        elif diff < 0:
            recipient = (getattr(user, 'full_name', '') or '').strip() or user.username
            HouseholdStockOut.objects.create(
                item=locked_item,
                quantity=abs(diff),
                date=timezone.localdate(),
                allocation='Penyesuaian Stok (Admin)',
                recipient_name=recipient,
                notes=final_notes,
                recorded_by=user,
            )

        return locked_item, old_stock, new_stock, diff


def _redirect_inventory_household_preserving_filters(request, history_tab=None):
    base_url = reverse('inventory_household')
    params = {}
    status_val = (request.POST.get('status') or request.GET.get('status') or '').strip()
    cat_val = (request.POST.get('category') or request.GET.get('category') or '').strip()
    q_val = (request.POST.get('q') or request.GET.get('q') or '').strip()
    tab_val = (history_tab or request.POST.get('history_tab') or request.GET.get('history_tab') or '').strip().lower()

    if status_val and status_val != 'all':
        params['status'] = status_val
    if cat_val:
        params['category'] = cat_val
    if q_val:
        params['q'] = q_val
    if tab_val in ('out', 'in'):
        params['history_tab'] = tab_val

    if params:
        return redirect(f"{base_url}?{urlencode(params)}")
    return redirect(base_url)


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
    perm_cache = build_permission_cache()
    # Diagram Analytics & Riwayat Mutasi & Pengambilan Barang khusus Admin
    can_delete_history = is_household_admin

    if request.method == 'POST' and request.POST.get('action') == 'update_report_setting':
        if not (is_household_admin or _can_manage_household_stock_in(request.user, cache=perm_cache)):
            messages.error(request, 'Akses ditolak: Anda tidak memiliki izin untuk mengelola pengaturan TTD laporan.')
            return _redirect_inventory_household_preserving_filters(request)

        setting = HouseholdReportSetting.get_solo()
        head_title = (request.POST.get('head_title') or '').strip()
        head_name = (request.POST.get('head_name') or '').strip()
        head_nip = (request.POST.get('head_nip') or '').strip()

        setting.head_title = head_title or 'Kepala Unit Asrama'
        setting.head_name = head_name or 'ADE SUGANDI'
        setting.head_nip = head_nip

        clear_sig = str(request.POST.get('clear_signature', '')).lower() in ('1', 'true', 'yes', 'on')
        reset_default = str(request.POST.get('reset_default_signature', '')).lower() in ('1', 'true', 'yes', 'on')
        uploaded_sig = request.FILES.get('signature_image')
        sig_data = (request.POST.get('signature_data') or '').strip()

        if clear_sig:
            if setting.signature_image:
                try:
                    setting.signature_image.delete(save=False)
                except Exception:
                    pass
            setting.signature_image = None
            setting.signature_data = ''
            setting.use_default_signature = False
        elif reset_default:
            if setting.signature_image:
                try:
                    setting.signature_image.delete(save=False)
                except Exception:
                    pass
            setting.signature_image = None
            setting.signature_data = ''
            setting.use_default_signature = True
        elif uploaded_sig:
            setting.signature_image = uploaded_sig
            setting.signature_data = ''
            setting.use_default_signature = False
        elif sig_data.startswith('data:image'):
            if setting.signature_image:
                try:
                    setting.signature_image.delete(save=False)
                except Exception:
                    pass
            setting.signature_image = None
            setting.signature_data = sig_data
            setting.use_default_signature = False

        setting.save()
        try:
            ChangeStamp.bump('sync')
        except Exception:
            pass
        messages.success(
            request,
            f'Pengaturan penandatangan laporan ({setting.head_title} — {setting.head_name}) berhasil disimpan!'
        )
        return _redirect_inventory_household_preserving_filters(request)

    if request.method == 'POST' and request.POST.get('action') == 'adjust_stock':
        if not is_household_admin:
            messages.error(request, 'Akses ditolak: Hanya Admin yang dapat mengubah jumlah stok barang rumah tangga.')
            return _redirect_inventory_household_preserving_filters(request)

        target_id = (request.POST.get('item_id') or '').strip()
        raw_new_stock = (request.POST.get('new_stock') or '').strip()
        adj_notes = (request.POST.get('adjustment_notes') or '').strip()

        if not target_id.isdigit() or not HouseholdItem.objects.filter(pk=int(target_id)).exists():
            messages.error(request, 'Gagal: Data barang rumah tangga tidak ditemukan.')
            return _redirect_inventory_household_preserving_filters(request)

        try:
            new_stock = int(raw_new_stock)
        except (ValueError, TypeError):
            messages.error(request, 'Gagal: Jumlah stok baru harus berupa angka bulat yang valid.')
            return _redirect_inventory_household_preserving_filters(request)

        if new_stock < 0:
            messages.error(request, 'Gagal: Jumlah stok baru tidak boleh kurang dari 0.')
            return _redirect_inventory_household_preserving_filters(request)

        locked_item, old_stock, updated_stock, diff = _apply_household_stock_adjustment(
            int(target_id), new_stock, request.user, notes=adj_notes
        )
        if diff == 0:
            messages.info(request, f'Stok "{locked_item.name}" tetap {old_stock} {locked_item.unit} (tidak ada perubahan).')
        else:
            try:
                ChangeStamp.bump('sync')
            except Exception:
                pass
            sign = f'+{diff}' if diff > 0 else str(diff)
            messages.success(
                request,
                f'Stok "{locked_item.name}" berhasil diubah dari {old_stock} menjadi {updated_stock} {locked_item.unit} ({sign} {locked_item.unit}).'
            )
        return _redirect_inventory_household_preserving_filters(request)

    if request.method == 'POST' and request.POST.get('action') == 'bulk_delete':
        record_type = (request.POST.get('record_type') or 'out').strip().lower()
        if record_type not in ('out', 'in'):
            record_type = 'out'

        if not can_delete_history:
            messages.error(request, 'Akses ditolak: Anda tidak memiliki hak akses untuk menghapus riwayat mutasi barang.')
            return _redirect_inventory_household_preserving_filters(request, history_tab=record_type)

        raw_ids = (
            request.POST.getlist('record_ids[]')
            or request.POST.getlist('record_ids')
            or request.POST.getlist('ids')
        )
        if len(raw_ids) == 1 and isinstance(raw_ids[0], str) and ',' in raw_ids[0]:
            raw_ids = [x.strip() for x in raw_ids[0].split(',') if x.strip()]

        clean_ids = []
        for val in raw_ids:
            try:
                iv = int(val)
                if iv > 0:
                    clean_ids.append(iv)
            except (ValueError, TypeError):
                continue
        clean_ids = list(dict.fromkeys(clean_ids))

        if not clean_ids:
            messages.warning(request, 'Silakan ceklist minimal satu baris riwayat yang ingin dihapus.')
            return _redirect_inventory_household_preserving_filters(request, history_tab=record_type)

        restore_raw = (request.POST.get('restore_stock') or '1').strip().lower()
        restore_stock = restore_raw not in ('0', 'false', 'no', 'off', 'without_restore', 'keep')

        if record_type == 'out':
            with transaction.atomic():
                records = list(
                    HouseholdStockOut.objects.select_related('item')
                    .filter(id__in=clean_ids)
                )
                if not records:
                    messages.warning(request, 'Data riwayat pengambilan yang dipilih tidak ditemukan atau sudah dihapus.')
                    return _redirect_inventory_household_preserving_filters(request, history_tab='out')

                returned_by_item = {}
                for rec in records:
                    entry = returned_by_item.setdefault(rec.item_id, {
                        'name': rec.item.name,
                        'unit': rec.item.unit,
                        'qty': 0,
                    })
                    entry['qty'] += int(rec.quantity or 0)

                if not restore_stock:
                    # Hapus baris riwayat tanpa mengembalikan jumlah ke stok aktual:
                    # kompensasi total_out yang berkurang dengan menurunkan stock_adjustment
                    for item_id, info in returned_by_item.items():
                        locked_item = HouseholdItem.objects.select_for_update().get(pk=item_id)
                        locked_item.stock_adjustment = (locked_item.stock_adjustment or 0) - info['qty']
                        locked_item.save(update_fields=['stock_adjustment'])

                deleted_count = len(records)
                HouseholdStockOut.objects.filter(id__in=[r.id for r in records]).delete()

            try:
                ChangeStamp.bump('sync')
            except Exception:
                pass

            if restore_stock:
                summary_parts = [
                    f"{info['name']} (+{info['qty']} {info['unit']})"
                    for info in returned_by_item.values()
                ]
                messages.success(
                    request,
                    f"Berhasil menghapus {deleted_count} baris riwayat pengambilan. "
                    f"Stok dikembalikan: {', '.join(summary_parts)}."
                )
            else:
                summary_parts = [
                    f"{info['name']} ({info['qty']} {info['unit']})"
                    for info in returned_by_item.values()
                ]
                messages.success(
                    request,
                    f"Berhasil menghapus {deleted_count} baris riwayat pengambilan tanpa dikembalikan ke stok "
                    f"(stok aktual tidak berubah): {', '.join(summary_parts)}."
                )
            return _redirect_inventory_household_preserving_filters(request, history_tab='out')

        else:
            with transaction.atomic():
                records = list(
                    HouseholdStockIn.objects.select_related('item')
                    .filter(id__in=clean_ids)
                )
                if not records:
                    messages.warning(request, 'Data riwayat barang masuk yang dipilih tidak ditemukan atau sudah dihapus.')
                    return _redirect_inventory_household_preserving_filters(request, history_tab='in')

                reduce_by_item = {}
                for rec in records:
                    entry = reduce_by_item.setdefault(rec.item_id, {
                        'item': rec.item,
                        'qty': 0,
                    })
                    entry['qty'] += int(rec.quantity or 0)

                if restore_stock:
                    # Validasi agar penghapusan barang masuk tidak membuat stok aktual minus
                    insufficient_errors = []
                    for item_id, entry in reduce_by_item.items():
                        locked_item = HouseholdItem.objects.select_for_update().get(pk=item_id)
                        if locked_item.current_stock < entry['qty']:
                            insufficient_errors.append(
                                f"{locked_item.name} (stok aktual {locked_item.current_stock} {locked_item.unit}, "
                                f"tidak cukup untuk mengurangi {entry['qty']} {locked_item.unit} karena sebagian sudah diambil)"
                            )

                    if insufficient_errors:
                        messages.error(
                            request,
                            'Gagal menghapus riwayat barang masuk karena akan menyebabkan stok negatif: '
                            + '; '.join(insufficient_errors) + '.'
                        )
                        return _redirect_inventory_household_preserving_filters(request, history_tab='in')
                else:
                    # Hapus baris riwayat masuk tanpa mengubah stok aktual:
                    # kompensasi total_in yang berkurang dengan menaikkan stock_adjustment
                    for item_id, entry in reduce_by_item.items():
                        locked_item = HouseholdItem.objects.select_for_update().get(pk=item_id)
                        locked_item.stock_adjustment = (locked_item.stock_adjustment or 0) + entry['qty']
                        locked_item.save(update_fields=['stock_adjustment'])

                deleted_count = len(records)
                HouseholdStockIn.objects.filter(id__in=[r.id for r in records]).delete()

            try:
                ChangeStamp.bump('sync')
            except Exception:
                pass

            if restore_stock:
                summary_parts = [
                    f"{entry['item'].name} (-{entry['qty']} {entry['item'].unit})"
                    for entry in reduce_by_item.values()
                ]
                messages.success(
                    request,
                    f"Berhasil menghapus {deleted_count} baris riwayat barang masuk. "
                    f"Penyesuaian stok: {', '.join(summary_parts)}."
                )
            else:
                summary_parts = [
                    f"{entry['item'].name} ({entry['qty']} {entry['item'].unit})"
                    for entry in reduce_by_item.values()
                ]
                messages.success(
                    request,
                    f"Berhasil menghapus {deleted_count} baris riwayat barang masuk tanpa mengubah stok aktual: "
                    f"{', '.join(summary_parts)}."
                )
            return _redirect_inventory_household_preserving_filters(request, history_tab='in')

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

    if request.method == 'POST' and request.POST.get('action') == 'update_display_setting':
        if not is_household_admin:
            messages.error(request, 'Akses ditolak: Hanya Super Admin yang dapat mengatur tampilan kartu & baner Barang Rumah Tangga.')
            return _redirect_inventory_household_preserving_filters(request)

        def _post_flag(name):
            return str(request.POST.get(name, '')).strip().lower() in ('1', 'true', 'yes', 'on')

        setting = HouseholdReportSetting.get_solo()
        setting.show_card_katalog = _post_flag('show_card_katalog')
        setting.show_card_stok_aktual = _post_flag('show_card_stok_aktual')
        setting.show_card_stok_menipis = _post_flag('show_card_stok_menipis')
        setting.show_card_stok_habis = _post_flag('show_card_stok_habis')
        setting.show_marketplace_banner = _post_flag('show_marketplace_banner')
        setting.show_export_buttons = _post_flag('show_export_buttons')
        setting.show_stock_out_button = _post_flag('show_stock_out_button')
        setting.save(update_fields=[
            'show_card_katalog',
            'show_card_stok_aktual',
            'show_card_stok_menipis',
            'show_card_stok_habis',
            'show_marketplace_banner',
            'show_export_buttons',
            'show_stock_out_button',
            'updated_at',
        ])
        try:
            ChangeStamp.bump('sync')
        except Exception:
            pass
        hidden_cnt = setting.hidden_display_count
        if hidden_cnt == 0:
            messages.success(request, 'Pengaturan tampilan berhasil disimpan: seluruh kartu, baner & tombol ditampilkan.')
        else:
            messages.success(
                request,
                f'Pengaturan tampilan berhasil disimpan ({hidden_cnt} bagian disembunyikan).'
            )
        return _redirect_inventory_household_preserving_filters(request)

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

    # Recent Transactions (hanya diakses oleh Admin)
    if is_household_admin:
        stock_out_list = HouseholdStockOut.objects.select_related('item', 'recorded_by').order_by('-date', '-created_at')[:100]
        stock_in_list = HouseholdStockIn.objects.select_related('item', 'recorded_by').order_by('-date', '-created_at')[:100]
    else:
        stock_out_list = []
        stock_in_list = []

    # Dropdown items for stock out (only items that exist in catalog)
    dropdown_items = sorted(enriched_items, key=lambda x: x['obj'].name)

    history_tab = (request.GET.get('history_tab') or 'out').strip().lower()
    if history_tab not in ('out', 'in'):
        history_tab = 'out'

    allocation_options = list(
        HouseholdStockOut.objects.exclude(allocation__isnull=True)
        .exclude(allocation__exact='')
        .values_list('allocation', flat=True)
        .distinct()
        .order_by('allocation')
    )

    report_setting = HouseholdReportSetting.get_solo()
    default_recipient_name = (
        (getattr(request.user, 'full_name', '') or '').strip()
        or (request.user.get_full_name() or '').strip()
        or (getattr(request.user, 'username', '') or '').strip()
    )
    can_view_stock_mutation = _can_view_household_stock_mutation(request.user)
    clear_take_cart_after_submit = bool(request.session.pop('clear_household_take_cart', False))
    clear_restock_cart_after_submit = bool(request.session.pop('clear_household_restock_cart', False))

    context = {
        'items': filtered_items,
        'dropdown_items': dropdown_items,
        'allocation_options': allocation_options,
        'report_setting': report_setting,
        'default_recipient_name': default_recipient_name,
        'can_view_stock_mutation': can_view_stock_mutation,
        'clear_take_cart_after_submit': clear_take_cart_after_submit,
        'clear_restock_cart_after_submit': clear_restock_cart_after_submit,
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
        'can_delete_history': can_delete_history,
        'history_tab': history_tab,
        'is_household_admin': is_household_admin,
        'stock_in_role_access': stock_in_role_access,
    }
    return render(request, 'info/household.html', context)


def _get_filtered_household_export_data(request):
    """
    Helper untuk mengambil data Barang Rumah Tangga & riwayat mutasi sesuai filter export:
    - Periode tanggal (start_date, end_date)
    - Nama barang (item_id dan/atau item_name / q)
    - Alokasi penempatan (allocation)
    - Status stok (status) & Kategori (category)
    """
    from datetime import date as dt_date

    status_filter = (request.GET.get('status') or 'all').strip().lower()
    category_filter = (request.GET.get('category') or '').strip()
    item_id_raw = (request.GET.get('item_id') or '').strip()
    item_id = int(item_id_raw) if item_id_raw.isdigit() else None
    item_name_raw = (request.GET.get('item_name') or '').strip()
    q_raw = (request.GET.get('q') or '').strip()
    search_term_raw = item_name_raw or q_raw
    search_term = search_term_raw.lower()
    allocation_filter = (request.GET.get('allocation') or '').strip()

    start_date_raw = (request.GET.get('start_date') or '').strip()
    end_date_raw = (request.GET.get('end_date') or '').strip()
    start_date = None
    end_date = None
    if start_date_raw:
        try:
            start_date = dt_date.fromisoformat(start_date_raw)
        except ValueError:
            start_date = None
    if end_date_raw:
        try:
            end_date = dt_date.fromisoformat(end_date_raw)
        except ValueError:
            end_date = None
    if start_date and end_date and start_date > end_date:
        start_date, end_date = end_date, start_date

    has_date_filter = bool(start_date or end_date)
    if start_date and end_date:
        period_label = f"{start_date.strftime('%d/%m/%Y')} s.d. {end_date.strftime('%d/%m/%Y')}"
    elif start_date:
        period_label = f"Mulai {start_date.strftime('%d/%m/%Y')}"
    elif end_date:
        period_label = f"Sampai {end_date.strftime('%d/%m/%Y')}"
    else:
        period_label = 'Semua Periode'

    all_items = list(HouseholdItem.objects.prefetch_related('incoming_records', 'outgoing_records').all())
    selected_item_label = ''
    base_items = []
    for item in all_items:
        if item_id is not None and item.id != item_id:
            continue
        if item_id is not None and item.id == item_id:
            selected_item_label = item.name

        status = item.stock_status
        if status_filter == 'habis' and status != 'Habis':
            continue
        elif status_filter == 'menipis' and status != 'Menipis':
            continue
        elif status_filter == 'aman' and status != 'Aman':
            continue

        if category_filter and item.category != category_filter:
            continue

        if search_term and (search_term not in item.name.lower() and search_term not in item.description.lower()):
            continue

        base_items.append(item)

    base_ids = [it.id for it in base_items]
    has_item_filter = (
        (status_filter not in ('', 'all'))
        or bool(category_filter)
        or bool(search_term)
        or (item_id is not None)
    )

    stock_out_qs = HouseholdStockOut.objects.select_related('item', 'recorded_by').order_by('-date', '-created_at')
    stock_in_qs = HouseholdStockIn.objects.select_related('item', 'recorded_by').order_by('-date', '-created_at')

    if has_item_filter:
        stock_out_qs = stock_out_qs.filter(item_id__in=base_ids)
        stock_in_qs = stock_in_qs.filter(item_id__in=base_ids)

    if start_date:
        stock_out_qs = stock_out_qs.filter(date__gte=start_date)
        stock_in_qs = stock_in_qs.filter(date__gte=start_date)
    if end_date:
        stock_out_qs = stock_out_qs.filter(date__lte=end_date)
        stock_in_qs = stock_in_qs.filter(date__lte=end_date)

    if allocation_filter:
        stock_out_qs = stock_out_qs.filter(allocation__icontains=allocation_filter)
        # Fokuskan daftar barang & barang masuk pada barang yang dialokasikan ke penempatan tersebut
        alloc_item_ids = list(stock_out_qs.values_list('item_id', flat=True).distinct())
        base_items = [it for it in base_items if it.id in alloc_item_ids]
        stock_in_qs = stock_in_qs.filter(item_id__in=alloc_item_ids)

    # Hitung agregasi masuk/keluar sesuai periode (jika filter periode/alokasi aktif)
    period_in_map = {}
    period_out_map = {}
    if has_date_filter or allocation_filter:
        for row in stock_in_qs.values('item_id').annotate(tot=Sum('quantity')):
            period_in_map[row['item_id']] = row['tot'] or 0
        for row in stock_out_qs.values('item_id').annotate(tot=Sum('quantity')):
            period_out_map[row['item_id']] = row['tot'] or 0

    filtered_items = []
    count_aman = 0
    count_menipis = 0
    count_habis = 0
    total_actual_stock = 0

    for item in base_items:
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

        if has_date_filter or allocation_filter:
            t_in = period_in_map.get(item.id, 0)
            t_out = period_out_map.get(item.id, 0)
        else:
            t_in = item.total_in
            t_out = item.total_out

        filtered_items.append({
            'obj': item,
            'current_stock': current_stock,
            'stock_status': status,
            'total_in': t_in,
            'total_out': t_out,
        })

    return {
        'items': filtered_items,
        'stock_out_list': list(stock_out_qs[:500]),
        'stock_in_list': list(stock_in_qs[:500]),
        'status_filter': status_filter or 'all',
        'category_filter': category_filter,
        'item_id': item_id,
        'selected_item_label': selected_item_label,
        'search_query': search_term_raw,
        'allocation_filter': allocation_filter,
        'start_date': start_date,
        'end_date': end_date,
        'period_label': period_label,
        'has_date_filter': has_date_filter,
        'count_aman': count_aman,
        'count_menipis': count_menipis,
        'count_habis': count_habis,
        'total_actual_stock': total_actual_stock,
    }


def _format_indo_date_label(dt_val):
    months = [
        '', 'Januari', 'Februari', 'Maret', 'April', 'Mei', 'Juni',
        'Juli', 'Agustus', 'September', 'Oktober', 'November', 'Desember',
    ]
    return f"{dt_val.day} {months[dt_val.month]} {dt_val.year}"


@login_required
def household_export_pdf_view(request):
    """Export Laporan Stok & Riwayat Mutasi Barang Rumah Tangga ke PDF (Landscape A4)."""
    from xml.sax.saxutils import escape as xml_escape
    from PIL import Image as PILImage
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_LEFT
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import cm
    from reportlab.pdfgen import canvas as rl_canvas
    from reportlab.platypus import Flowable, Image as RLImage, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    class _TitledTableFlowable(Flowable):
        """
        Membungkus blok judul (judul laporan/seksi + spacer) bersama ReportLab Table
        dan opsional blok penutup (Spacer + blok TTD) agar:
        1. Judul TIDAK PERNAH berdiri sendiri pada 1 halaman atau tertinggal di bawah halaman
           tanpa diikuti minimal header + `min_head_rows` baris data tabel di bawahnya.
        2. Bila sisa halaman cukup untuk judul + minimal `min_head_rows` baris, tabel langsung
           dimulai di halaman yang sama dan memecah (split) secara normal ke halaman berikutnya.
        3. Bila `trailing_flowables` (blok TTD) disertakan, blok TTD TIDAK PERNAH berdiri
           sendiri di halaman terakhir: minimal `min_tail_rows` baris terakhir tabel (lengkap
           dengan header tabel ulang) ikut turun bersama blok TTD.
        """
        def __init__(self, title_flowables, table, trailing_flowables=None, min_head_rows=1, min_tail_rows=2, max_frame_h=None):
            super().__init__()
            self.title_flowables = list(title_flowables or [])
            self.table = table
            self.trailing = list(trailing_flowables or [])
            self.min_head_rows = max(1, int(min_head_rows))
            self.min_tail_rows = max(1, int(min_tail_rows))
            self.max_frame_h = max_frame_h
            self._title_sizes = []
            self._title_h = 0.0
            self._table_h = 0.0
            self._trailing_sizes = []
            self._trailing_h = 0.0

        def _measure(self, availWidth, availHeight):
            title_sizes = []
            title_h = 0.0
            max_w = 0.0
            for fl in self.title_flowables:
                fw, fh = fl.wrap(availWidth, availHeight)
                title_sizes.append((fl, fw, fh))
                title_h += fh
                if fw > max_w:
                    max_w = fw
            tw, th = self.table.wrap(availWidth, availHeight)
            if tw > max_w:
                max_w = tw
            trailing_sizes = []
            trailing_h = 0.0
            for fl in self.trailing:
                fw, fh = fl.wrap(availWidth, availHeight)
                trailing_sizes.append((fl, fw, fh))
                trailing_h += fh
                if fw > max_w:
                    max_w = fw
            return title_sizes, title_h, tw, th, trailing_sizes, trailing_h, max_w

        def wrap(self, availWidth, availHeight):
            (
                self._title_sizes,
                self._title_h,
                _,
                self._table_h,
                self._trailing_sizes,
                self._trailing_h,
                max_w,
            ) = self._measure(availWidth, availHeight)
            self.width = max_w
            self.height = self._title_h + self._table_h + self._trailing_h
            return self.width, self.height

        def draw(self):
            y = self.height
            for fl, _, fh in self._title_sizes:
                y -= fh
                fl.drawOn(self.canv, 0, y)
            y -= self._table_h
            self.table.drawOn(self.canv, 0, y)
            for fl, _, fh in self._trailing_sizes:
                y -= fh
                fl.drawOn(self.canv, 0, y)

        def split(self, availWidth, availHeight):
            _, title_h, _, th, _, trailing_h, _ = self._measure(availWidth, availHeight)
            if title_h + th + trailing_h <= availHeight:
                return [self]

            repeat_rows = getattr(self.table, 'repeatRows', 0) or 0
            total_rows = len(getattr(self.table, '_cellvalues', []))
            data_rows = max(0, total_rows - repeat_rows)
            row_heights = getattr(self.table, '_rowHeights', None) or []

            avail_for_table = availHeight - title_h
            min_first_rows = min(total_rows, repeat_rows + self.min_head_rows)
            min_first_h = sum(row_heights[:min_first_rows]) if row_heights else 0.0

            def _is_fresh_full_page():
                return bool(self.max_frame_h and availHeight >= self.max_frame_h - 1.0)

            # Jika ruang tersisa tidak cukup untuk judul + header + minimal min_head_rows baris data,
            # pindahkan seluruh blok ke halaman berikutnya agar judul tidak pernah berdiri sendiri.
            if avail_for_table < min_first_h:
                if _is_fresh_full_page():
                    return self.title_flowables + [self.table] + self.trailing
                return []

            def _split_table_at_row_count(first_total_rows):
                if first_total_rows < min_first_rows or first_total_rows >= total_rows or not row_heights:
                    return None
                target_h = sum(row_heights[:first_total_rows]) + 0.01
                if target_h > avail_for_table:
                    return None
                parts = self.table.split(availWidth, target_h)
                if len(parts) >= 2:
                    return parts[0], parts[1]
                return None

            # Kasus A: Tidak ada trailing (Seksi 1 & Seksi 2)
            if not self.trailing:
                parts = self.table.split(availWidth, avail_for_table)
                if len(parts) >= 2:
                    p1, p2 = parts[0], parts[1]
                    return [
                        _TitledTableFlowable(
                            self.title_flowables,
                            p1,
                            trailing_flowables=[],
                            min_head_rows=self.min_head_rows,
                            min_tail_rows=self.min_tail_rows,
                            max_frame_h=self.max_frame_h,
                        ),
                        p2,
                    ]
                if _is_fresh_full_page():
                    return self.title_flowables + [self.table]
                return []

            # Kasus B: Ada trailing (Seksi 3 + Blok TTD)
            # Jika Seksi 3 ringkas (<= 4 baris data) dan muat 1 halaman penuh bersama judul + TTD,
            # pindahkan seluruh Seksi 3 + TTD utuh ke halaman berikutnya daripada memecahnya.
            if (
                self.title_flowables
                and data_rows <= 4
                and self.max_frame_h
                and (title_h + th + trailing_h) <= self.max_frame_h
                and not _is_fresh_full_page()
            ):
                return []

            # Subkasus B1: Tabel sendiri muat di sisa halaman, TETAPI blok TTD tidak muat
            if th <= avail_for_table:
                if data_rows > self.min_tail_rows:
                    res = _split_table_at_row_count(total_rows - self.min_tail_rows)
                    if res:
                        p1, p2 = res
                        return [
                            _TitledTableFlowable(
                                self.title_flowables,
                                p1,
                                trailing_flowables=[],
                                min_head_rows=self.min_head_rows,
                                min_tail_rows=self.min_tail_rows,
                                max_frame_h=self.max_frame_h,
                            ),
                            _TitledTableFlowable(
                                [],
                                p2,
                                trailing_flowables=self.trailing,
                                min_head_rows=1,
                                min_tail_rows=self.min_tail_rows,
                                max_frame_h=self.max_frame_h,
                            ),
                        ]
                if _is_fresh_full_page() and (title_h + th + trailing_h > self.max_frame_h):
                    return self.title_flowables + [self.table, KeepTogether(self.trailing)]
                return []

            # Subkasus B2: Tabel sendiri lebih tinggi dari sisa halaman ini
            parts = self.table.split(availWidth, avail_for_table)
            if not parts or len(parts) == 1:
                if _is_fresh_full_page():
                    return self.title_flowables + [self.table, KeepTogether(self.trailing)]
                return []

            p1, p2 = parts[0], parts[1]
            p2_repeat = getattr(p2, 'repeatRows', 0) or 0
            p2_data_rows = max(0, len(getattr(p2, '_cellvalues', [])) - p2_repeat)
            if p2_data_rows < self.min_tail_rows and data_rows > self.min_tail_rows:
                res = _split_table_at_row_count(total_rows - self.min_tail_rows)
                if res:
                    p1, p2 = res

            return [
                _TitledTableFlowable(
                    self.title_flowables,
                    p1,
                    trailing_flowables=[],
                    min_head_rows=self.min_head_rows,
                    min_tail_rows=self.min_tail_rows,
                    max_frame_h=self.max_frame_h,
                ),
                _TitledTableFlowable(
                    [],
                    p2,
                    trailing_flowables=self.trailing,
                    min_head_rows=1,
                    min_tail_rows=self.min_tail_rows,
                    max_frame_h=self.max_frame_h,
                ),
            ]

    data = _get_filtered_household_export_data(request)
    items = data['items']
    stock_out_list = data['stock_out_list']
    stock_in_list = data['stock_in_list']
    report_setting = HouseholdReportSetting.get_solo()

    class HouseholdNumberedCanvas(rl_canvas.Canvas):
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
            self.line(1.4 * cm, 1.3 * cm, page_w - 1.4 * cm, 1.3 * cm)
            self.setFont('Helvetica', 8)
            self.setFillColor(colors.HexColor('#64748B'))
            self.drawString(1.4 * cm, 0.9 * cm, 'Portal SADEWA - Inventaris Barang Rumah Tangga BP3 Curug')
            self.drawRightString(page_w - 1.4 * cm, 0.9 * cm, f'Halaman {self._pageNumber} dari {page_count}')
            self.restoreState()

    buf = io.BytesIO()
    page_size = landscape(A4)
    doc = SimpleDocTemplate(
        buf,
        pagesize=page_size,
        leftMargin=1.4 * cm,
        rightMargin=1.4 * cm,
        topMargin=1.3 * cm,
        bottomMargin=1.7 * cm,
        title='Laporan Inventaris Barang Rumah Tangga',
    )
    usable_w = doc.width - 12
    usable_h = doc.height - 12

    styles = getSampleStyleSheet()
    st_title = ParagraphStyle('HHTitle', parent=styles['Normal'], fontName='Helvetica-Bold', fontSize=14, leading=18, alignment=TA_CENTER, textColor=colors.HexColor('#0F172A'))
    st_sub = ParagraphStyle('HHSub', parent=styles['Normal'], fontName='Helvetica', fontSize=9, leading=13, alignment=TA_CENTER, textColor=colors.HexColor('#475569'))
    st_sec = ParagraphStyle('HHSec', parent=styles['Normal'], fontName='Helvetica-Bold', fontSize=10.5, leading=14, alignment=TA_LEFT, textColor=colors.HexColor('#065F46'))
    st_th = ParagraphStyle('HHTH', parent=styles['Normal'], fontName='Helvetica-Bold', fontSize=8, leading=10.5, alignment=TA_CENTER, textColor=colors.white)
    st_td_c = ParagraphStyle('HHTDC', parent=styles['Normal'], fontName='Helvetica', fontSize=8, leading=11, alignment=TA_CENTER, textColor=colors.HexColor('#0F172A'))
    st_sign = ParagraphStyle('HHSign', parent=styles['Normal'], fontName='Helvetica', fontSize=9, leading=13, alignment=TA_CENTER, textColor=colors.HexColor('#0F172A'))

    # Header ringkas tanpa Status / Kategori / Ringkasan stok
    meta_parts = [f"Periode: <b>{xml_escape(data['period_label'])}</b>"]
    if data['selected_item_label']:
        meta_parts.append(f"Nama Barang: <b>{xml_escape(data['selected_item_label'])}</b>")
    elif data['search_query']:
        meta_parts.append(f"Nama Barang: <b>{xml_escape(data['search_query'])}</b>")
    if data['allocation_filter']:
        meta_parts.append(f"Alokasi Penempatan: <b>{xml_escape(data['allocation_filter'])}</b>")
    meta_parts.append(f"Dicetak: {timezone.localtime().strftime('%d/%m/%Y %H:%M')} WIB")

    in_col_label = 'MASUK (PERIODE)' if (data['has_date_filter'] or data['allocation_filter']) else 'TOTAL MASUK'
    out_col_label = 'KELUAR (PERIODE)' if (data['has_date_filter'] or data['allocation_filter']) else 'TOTAL KELUAR'

    story = []
    sec1_header_flowables = [
        Paragraph('LAPORAN INVENTARIS BARANG RUMAH TANGGA ASRAMA', st_title),
        Paragraph('Unit Asrama, Kelas, &amp; Tata Boga — Balai Pendidikan dan Pelatihan Penerbangan (BP3) Curug', st_sub),
        Spacer(1, 0.15 * cm),
        Paragraph(' &nbsp;|&nbsp; '.join(meta_parts), st_sub),
        Spacer(1, 0.35 * cm),
        Paragraph('1. Daftar Stok Barang Rumah Tangga', st_sec),
        Spacer(1, 0.15 * cm),
    ]

    # Cek apakah ada kolom KETERANGAN yang terisi di Tabel 1
    has_item_desc = any((e['obj'].description or '').strip() for e in items)

    stock_hdr = [
        Paragraph('NO', st_th),
        Paragraph('NAMA BARANG', st_th),
        Paragraph('KATEGORI', st_th),
        Paragraph('SATUAN', st_th),
        Paragraph('MIN. STOK', st_th),
        Paragraph(in_col_label, st_th),
        Paragraph(out_col_label, st_th),
        Paragraph('STOK AKTUAL', st_th),
        Paragraph('STATUS STOK', st_th),
    ]
    if has_item_desc:
        stock_hdr.append(Paragraph('KETERANGAN', st_th))
    stock_rows = [stock_hdr]

    total_in_sum = 0
    total_out_sum = 0
    for idx, entry in enumerate(items, start=1):
        obj = entry['obj']
        total_in_sum += entry['total_in']
        total_out_sum += entry['total_out']
        st_txt = entry['stock_status']
        st_color = '#DC2626' if st_txt == 'Habis' else ('#D97706' if st_txt == 'Menipis' else '#059669')
        row_cells = [
            Paragraph(str(idx), st_td_c),
            Paragraph(f"<b>{xml_escape(obj.name)}</b>", st_td_c),
            Paragraph(xml_escape(obj.get_category_display() or obj.category), st_td_c),
            Paragraph(xml_escape(obj.unit), st_td_c),
            Paragraph(str(obj.min_stock), st_td_c),
            Paragraph(f"+{entry['total_in']}", st_td_c),
            Paragraph(f"-{entry['total_out']}", st_td_c),
            Paragraph(f"<b>{entry['current_stock']}</b>", st_td_c),
            Paragraph(f"<font color='{st_color}'><b>{xml_escape(st_txt)}</b></font>", st_td_c),
        ]
        if has_item_desc:
            row_cells.append(Paragraph(xml_escape((obj.description or '').strip() or '-'), st_td_c))
        stock_rows.append(row_cells)

    if len(stock_rows) == 1:
        empty_row = [Paragraph('-', st_td_c), Paragraph('Tidak ada data barang rumah tangga sesuai filter.', st_td_c)] + [Paragraph('-', st_td_c)] * (len(stock_hdr) - 2)
        stock_rows.append(empty_row)
    else:
        tot_row = [
            Paragraph('', st_td_c),
            Paragraph(f"<b>TOTAL ({len(items)} Jenis Barang)</b>", st_td_c),
            Paragraph('', st_td_c),
            Paragraph('', st_td_c),
            Paragraph('', st_td_c),
            Paragraph(f"<b>+{total_in_sum}</b>", st_td_c),
            Paragraph(f"<b>-{total_out_sum}</b>", st_td_c),
            Paragraph(f"<b>{data['total_actual_stock']}</b>", st_td_c),
            Paragraph('', st_td_c),
        ]
        if has_item_desc:
            tot_row.append(Paragraph('', st_td_c))
        stock_rows.append(tot_row)

    if has_item_desc:
        fixed1 = [1.1, 4.8, 2.7, 1.8, 2.1, 2.6, 2.6, 2.3, 2.3]
        col_w1 = [w * cm for w in fixed1] + [usable_w - sum(fixed1) * cm]
    else:
        fixed1 = [1.2, 6.8, 3.2, 2.0, 2.4, 2.9, 2.9, 2.7]
        col_w1 = [w * cm for w in fixed1] + [usable_w - sum(fixed1) * cm]

    tbl1 = Table(stock_rows, colWidths=col_w1, repeatRows=1)
    tbl1_style = [
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#065F46')),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#F8FAFC')]),
        ('GRID', (0, 0), (-1, -1), 0.45, colors.HexColor('#CBD5E1')),
        ('BOX', (0, 0), (-1, -1), 0.8, colors.HexColor('#0F172A')),
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('TOPPADDING', (0, 0), (-1, -1), 5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
        ('LEFTPADDING', (0, 0), (-1, -1), 4),
        ('RIGHTPADDING', (0, 0), (-1, -1), 4),
    ]
    if items:
        tbl1_style.append(('BACKGROUND', (0, -1), (-1, -1), colors.HexColor('#ECFDF5')))
    tbl1.setStyle(TableStyle(tbl1_style))
    story.append(_TitledTableFlowable(
        sec1_header_flowables,
        tbl1,
        min_head_rows=1,
        max_frame_h=usable_h,
    ))

    # Tabel 2: Riwayat Pengambilan Barang (Keluar)
    story.append(Spacer(1, 0.45 * cm))
    sec2_header_flowables = [
        Paragraph(f'2. Riwayat Pengambilan Barang (Keluar) — {len(stock_out_list)} Transaksi', st_sec),
        Spacer(1, 0.15 * cm),
    ]

    has_out_notes = any((rec.notes or '').strip() for rec in stock_out_list)
    out_hdr = [
        Paragraph('NO', st_th),
        Paragraph('TANGGAL', st_th),
        Paragraph('NAMA BARANG', st_th),
        Paragraph('JUMLAH KELUAR', st_th),
        Paragraph('ALOKASI PENEMPATAN', st_th),
        Paragraph('NAMA PENGAMBIL', st_th),
        Paragraph('PETUGAS PENCATAT', st_th),
    ]
    if has_out_notes:
        out_hdr.append(Paragraph('KETERANGAN', st_th))
    out_rows = [out_hdr]

    for idx, rec in enumerate(stock_out_list, start=1):
        recorder = (rec.recorded_by.full_name or rec.recorded_by.username) if rec.recorded_by else '-'
        row_cells = [
            Paragraph(str(idx), st_td_c),
            Paragraph(rec.date.strftime('%d/%m/%Y') if rec.date else '-', st_td_c),
            Paragraph(f"<b>{xml_escape(rec.item.name)}</b>", st_td_c),
            Paragraph(f"-{rec.quantity} {xml_escape(rec.item.unit)}", st_td_c),
            Paragraph(xml_escape(rec.allocation or '-'), st_td_c),
            Paragraph(xml_escape(rec.recipient_name or '-'), st_td_c),
            Paragraph(xml_escape(recorder), st_td_c),
        ]
        if has_out_notes:
            row_cells.append(Paragraph(xml_escape((rec.notes or '').strip() or '-'), st_td_c))
        out_rows.append(row_cells)

    if len(out_rows) == 1:
        out_rows.append([Paragraph('-', st_td_c), Paragraph('-', st_td_c), Paragraph('Belum ada catatan pengambilan barang.', st_td_c)] + [Paragraph('-', st_td_c)] * (len(out_hdr) - 3))

    if has_out_notes:
        fixed2 = [1.1, 2.4, 4.7, 2.7, 4.1, 3.6, 3.5]
        col_w2 = [w * cm for w in fixed2] + [usable_w - sum(fixed2) * cm]
    else:
        fixed2 = [1.2, 2.7, 5.8, 3.0, 5.2, 4.5]
        col_w2 = [w * cm for w in fixed2] + [usable_w - sum(fixed2) * cm]

    tbl2 = Table(out_rows, colWidths=col_w2, repeatRows=1)
    tbl2.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#1E3A8A')),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#F8FAFC')]),
        ('GRID', (0, 0), (-1, -1), 0.45, colors.HexColor('#CBD5E1')),
        ('BOX', (0, 0), (-1, -1), 0.8, colors.HexColor('#0F172A')),
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('TOPPADDING', (0, 0), (-1, -1), 5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
        ('LEFTPADDING', (0, 0), (-1, -1), 4),
        ('RIGHTPADDING', (0, 0), (-1, -1), 4),
    ]))
    story.append(_TitledTableFlowable(
        sec2_header_flowables,
        tbl2,
        min_head_rows=1,
        max_frame_h=usable_h,
    ))

    # Tabel 3: Riwayat Barang Masuk
    story.append(Spacer(1, 0.45 * cm))
    sec3_header_flowables = [
        Paragraph(f'3. Riwayat Barang Masuk (Restock) — {len(stock_in_list)} Transaksi', st_sec),
        Spacer(1, 0.15 * cm),
    ]

    has_in_notes = any((rec.notes or '').strip() for rec in stock_in_list)
    in_hdr = [
        Paragraph('NO', st_th),
        Paragraph('TANGGAL MASUK', st_th),
        Paragraph('NAMA BARANG', st_th),
        Paragraph('JUMLAH MASUK', st_th),
        Paragraph('SUMBER / VENDOR', st_th),
        Paragraph('PETUGAS PENCATAT', st_th),
    ]
    if has_in_notes:
        in_hdr.append(Paragraph('KETERANGAN', st_th))
    in_rows = [in_hdr]

    for idx, rec in enumerate(stock_in_list, start=1):
        recorder = (rec.recorded_by.full_name or rec.recorded_by.username) if rec.recorded_by else '-'
        row_cells = [
            Paragraph(str(idx), st_td_c),
            Paragraph(rec.date.strftime('%d/%m/%Y') if rec.date else '-', st_td_c),
            Paragraph(f"<b>{xml_escape(rec.item.name)}</b>", st_td_c),
            Paragraph(f"+{rec.quantity} {xml_escape(rec.item.unit)}", st_td_c),
            Paragraph(xml_escape(rec.source_origin or 'Pengadaan Internal'), st_td_c),
            Paragraph(xml_escape(recorder), st_td_c),
        ]
        if has_in_notes:
            row_cells.append(Paragraph(xml_escape((rec.notes or '').strip() or '-'), st_td_c))
        in_rows.append(row_cells)

    if len(in_rows) == 1:
        in_rows.append([Paragraph('-', st_td_c), Paragraph('-', st_td_c), Paragraph('Belum ada catatan barang masuk.', st_td_c)] + [Paragraph('-', st_td_c)] * (len(in_hdr) - 3))

    if has_in_notes:
        fixed3 = [1.1, 2.8, 5.2, 2.8, 5.0, 4.1]
        col_w3 = [w * cm for w in fixed3] + [usable_w - sum(fixed3) * cm]
    else:
        fixed3 = [1.3, 3.2, 7.0, 3.3, 6.8]
        col_w3 = [w * cm for w in fixed3] + [usable_w - sum(fixed3) * cm]

    tbl3 = Table(in_rows, colWidths=col_w3, repeatRows=1)
    tbl3.setStyle(TableStyle([
        ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#0F766E')),
        ('ROWBACKGROUNDS', (0, 1), (-1, -1), [colors.white, colors.HexColor('#F8FAFC')]),
        ('GRID', (0, 0), (-1, -1), 0.45, colors.HexColor('#CBD5E1')),
        ('BOX', (0, 0), (-1, -1), 0.8, colors.HexColor('#0F172A')),
        ('ALIGN', (0, 0), (-1, -1), 'CENTER'),
        ('VALIGN', (0, 0), (-1, -1), 'MIDDLE'),
        ('TOPPADDING', (0, 0), (-1, -1), 5),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 5),
        ('LEFTPADDING', (0, 0), (-1, -1), 4),
        ('RIGHTPADDING', (0, 0), (-1, -1), 4),
    ]))

    # Blok Tanda Tangan Mengetahui Kepala Unit Asrama + TTD + Nama + NIP
    sig_spacer = Spacer(1, 0.55 * cm)
    sig_png_bytes = report_setting.get_signature_png_bytes()
    if sig_png_bytes:
        try:
            pil_im = PILImage.open(io.BytesIO(sig_png_bytes))
            iw, ih = pil_im.size
            max_w = 3.8 * cm
            max_h = 1.65 * cm
            ratio = min(max_w / max(iw, 1), max_h / max(ih, 1))
            sig_flowable = RLImage(io.BytesIO(sig_png_bytes), width=iw * ratio, height=ih * ratio)
            sig_flowable.hAlign = 'CENTER'
        except Exception:
            sig_flowable = Spacer(1, 1.5 * cm)
    else:
        sig_flowable = Spacer(1, 1.5 * cm)

    today_indo = _format_indo_date_label(timezone.localdate())
    head_title_txt = xml_escape(report_setting.head_title or 'Kepala Unit Asrama')
    head_name_txt = xml_escape(report_setting.head_name or 'ADE SUGANDI')
    head_nip_txt = xml_escape(report_setting.formatted_nip)

    sign_block = [
        Paragraph(f"Curug, {xml_escape(today_indo)}<br/>Mengetahui,<br/><b>{head_title_txt}</b>", st_sign),
        Spacer(1, 0.15 * cm),
        sig_flowable,
        Spacer(1, 0.15 * cm),
        Paragraph(f"<b><u>{head_name_txt}</u></b><br/><font size='8' color='#334155'>{head_nip_txt}</font>", st_sign),
    ]
    sign_w = 7.4 * cm
    sign_wrapper = Table(
        [[Paragraph('', st_td_c), sign_block]],
        colWidths=[usable_w - sign_w, sign_w],
    )
    sign_wrapper.setStyle(TableStyle([
        ('VALIGN', (0, 0), (-1, -1), 'TOP'),
        ('ALIGN', (1, 0), (1, 0), 'CENTER'),
        ('TOPPADDING', (0, 0), (-1, -1), 4),
        ('BOTTOMPADDING', (0, 0), (-1, -1), 4),
        ('LEFTPADDING', (0, 0), (-1, -1), 6),
        ('RIGHTPADDING', (0, 0), (-1, -1), 6),
    ]))

    # Pastikan judul Seksi 3 tidak pernah berdiri sendiri di bawah halaman
    # dan blok TTD tidak pernah berdiri sendiri di halaman terakhir.
    story.append(_TitledTableFlowable(
        sec3_header_flowables,
        tbl3,
        trailing_flowables=[sig_spacer, sign_wrapper],
        min_head_rows=1,
        min_tail_rows=2,
        max_frame_h=usable_h,
    ))

    doc.build(story, canvasmaker=HouseholdNumberedCanvas)
    pdf_bytes = buf.getvalue()
    today_tag = timezone.localdate().strftime('%Y%m%d')
    response = HttpResponse(pdf_bytes, content_type='application/pdf')
    disposition = 'attachment' if request.GET.get('download') == '1' else 'inline'
    response['Content-Disposition'] = f'{disposition}; filename="Inventaris_Barang_Rumah_Tangga_{today_tag}.pdf"'
    return response


@login_required
def household_export_excel_view(request):
    """Export Laporan Stok & Riwayat Mutasi Barang Rumah Tangga ke Excel (.xlsx) multi-sheet."""
    import math
    import openpyxl
    from openpyxl.drawing.image import Image as XLImage
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.pagebreak import Break
    from PIL import Image as PILImage

    data = _get_filtered_household_export_data(request)
    items = data['items']
    stock_out_list = data['stock_out_list']
    stock_in_list = data['stock_in_list']
    report_setting = HouseholdReportSetting.get_solo()
    sig_png_bytes = report_setting.get_signature_png_bytes()
    today_indo = _format_indo_date_label(timezone.localdate())

    wb = openpyxl.Workbook()
    thin_side = Side(style='thin', color='CBD5E1')
    border_all = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

    def _setup_sheet(ws, title_text, subtitle_text, headers, header_hex, col_widths):
        ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE
        ws.page_setup.paperSize = ws.PAPERSIZE_A4
        ws.page_setup.fitToWidth = 1
        ws.page_setup.fitToHeight = 0
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.page_margins.left = 0.45
        ws.page_margins.right = 0.45
        ws.page_margins.top = 0.55
        ws.page_margins.bottom = 0.6
        ws.page_margins.header = 0.25
        ws.page_margins.footer = 0.25
        ws.print_title_rows = '4:4'
        ws.oddFooter.left.text = 'Portal SADEWA - Inventaris Barang Rumah Tangga BP3 Curug'
        ws.oddFooter.right.text = 'Halaman &P dari &N'

        last_col = get_column_letter(len(headers))
        ws.merge_cells(f'A1:{last_col}1')
        ws['A1'] = title_text
        ws['A1'].font = Font(name='Calibri', size=13, bold=True, color='0F172A')
        ws['A1'].alignment = Alignment(horizontal='center', vertical='center')
        ws.row_dimensions[1].height = 24

        ws.merge_cells(f'A2:{last_col}2')
        ws['A2'] = subtitle_text
        ws['A2'].font = Font(name='Calibri', size=10, italic=True, color='475569')
        ws['A2'].alignment = Alignment(horizontal='center', vertical='center')
        ws.row_dimensions[2].height = 18
        ws.row_dimensions[3].height = 10

        h_fill = PatternFill(start_color=header_hex, end_color=header_hex, fill_type='solid')
        h_font = Font(name='Calibri', size=10, bold=True, color='FFFFFF')
        ws.row_dimensions[4].height = 24
        final_widths = []
        for c_idx, h_text in enumerate(headers, start=1):
            cell = ws.cell(row=4, column=c_idx, value=h_text)
            cell.fill = h_fill
            cell.font = h_font
            cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
            cell.border = border_all
            # Sesuaikan lebar kolom agar header tidak terpotong
            min_hdr_width = len(str(h_text)) + 5
            col_w = max(col_widths[c_idx - 1], min_hdr_width)
            ws.column_dimensions[get_column_letter(c_idx)].width = col_w
            final_widths.append(col_w)
        return final_widths

    def _set_data_row_height(ws, row_idx, values, final_widths, min_height=18.0):
        max_lines = 1
        for c_idx, val in enumerate(values):
            txt = str(val if val is not None else '')
            if not txt:
                continue
            eff_chars = max(6, int(final_widths[c_idx] * 0.9))
            lines = 0
            for part in (txt.splitlines() or ['']):
                lines += max(1, math.ceil(len(part) / eff_chars))
            if lines > max_lines:
                max_lines = lines
        ws.row_dimensions[row_idx].height = max(min_height, max_lines * 14.5 + 4.0)

    def _append_signature_block(ws, start_row, total_cols):
        sig_start_col = max(1, total_cols - 2)
        c1 = get_column_letter(sig_start_col)
        c2 = get_column_letter(total_cols)
        ws.row_dimensions[start_row + 1].height = 12
        r = start_row + 2

        ws.merge_cells(f'{c1}{r}:{c2}{r}')
        ws[f'{c1}{r}'] = f'Curug, {today_indo}'
        ws[f'{c1}{r}'].font = Font(name='Calibri', size=10, color='0F172A')
        ws[f'{c1}{r}'].alignment = Alignment(horizontal='center', vertical='center')
        ws.row_dimensions[r].height = 16
        r += 1

        ws.merge_cells(f'{c1}{r}:{c2}{r}')
        ws[f'{c1}{r}'] = 'Mengetahui,'
        ws[f'{c1}{r}'].font = Font(name='Calibri', size=10, color='0F172A')
        ws[f'{c1}{r}'].alignment = Alignment(horizontal='center', vertical='center')
        ws.row_dimensions[r].height = 16
        r += 1

        ws.merge_cells(f'{c1}{r}:{c2}{r}')
        ws[f'{c1}{r}'] = report_setting.head_title or 'Kepala Unit Asrama'
        ws[f'{c1}{r}'].font = Font(name='Calibri', size=10, bold=True, color='0F172A')
        ws[f'{c1}{r}'].alignment = Alignment(horizontal='center', vertical='center')
        ws.row_dimensions[r].height = 16
        r += 1

        # Area Tanda Tangan (3 baris kosong tinggi 20pt)
        img_anchor_row = r
        for offset in range(3):
            ws.row_dimensions[r + offset].height = 20
        if sig_png_bytes:
            try:
                pil_im = PILImage.open(io.BytesIO(sig_png_bytes))
                iw, ih = pil_im.size
                ratio = min(135.0 / max(iw, 1), 54.0 / max(ih, 1))
                xl_img = XLImage(io.BytesIO(sig_png_bytes))
                xl_img.width = int(iw * ratio)
                xl_img.height = int(ih * ratio)
                mid_col = get_column_letter(min(total_cols, sig_start_col + 1))
                ws.add_image(xl_img, f'{mid_col}{img_anchor_row}')
            except Exception:
                pass
        r += 3

        ws.merge_cells(f'{c1}{r}:{c2}{r}')
        ws[f'{c1}{r}'] = report_setting.head_name or 'ADE SUGANDI'
        ws[f'{c1}{r}'].font = Font(name='Calibri', size=10, bold=True, underline='single', color='0F172A')
        ws[f'{c1}{r}'].alignment = Alignment(horizontal='center', vertical='center')
        ws.row_dimensions[r].height = 16
        r += 1

        ws.merge_cells(f'{c1}{r}:{c2}{r}')
        ws[f'{c1}{r}'] = report_setting.formatted_nip
        ws[f'{c1}{r}'].font = Font(name='Calibri', size=9, color='334155')
        ws[f'{c1}{r}'].alignment = Alignment(horizontal='center', vertical='center')
        ws.row_dimensions[r].height = 15
        return r

    def _prevent_orphan_signature_break(ws, data_start_row, total_row, sig_end_row, final_widths):
        """
        Mencegah blok tanda tangan berdiri sendiri di halaman cetak terakhir Excel (A4 Landscape, fitToWidth=1).
        Jika estimasi sisa tinggi halaman tidak cukup menampung blok TTD secara utuh setelah baris TOTAL,
        sisipkan horizontal page break beberapa baris sebelum akhir tabel agar minimal 2 baris data terakhir
        + baris TOTAL (beserta header kolom ulang `print_title_rows = '4:4'`) ikut turun bersama kolom TTD.
        """
        printable_w_pt = (11.693 - (ws.page_margins.left + ws.page_margins.right)) * 72.0
        printable_h_pt = (8.268 - (ws.page_margins.top + ws.page_margins.bottom)) * 72.0
        total_w_pt = sum(w * 5.25 + 4.0 for w in final_widths)
        scale = min(1.0, printable_w_pt / max(total_w_pt, 1.0))
        # Gunakan faktor keamanan 0.92 agar toleran terhadap variasi DPI Excel Windows/Mac/LibreOffice
        page_h = (printable_h_pt / scale) * 0.92

        def _rh(r_idx):
            h = ws.row_dimensions[r_idx].height
            return float(h) if h is not None else 16.0

        title_h = _rh(4)
        used = sum(_rh(r_idx) for r_idx in range(1, data_start_row))
        page_rows = []
        page_count = 1
        for r_idx in range(data_start_row, total_row + 1):
            rh = _rh(r_idx)
            if used + rh > page_h and page_rows:
                page_count += 1
                used = title_h + rh
                page_rows = [r_idx]
            else:
                used += rh
                page_rows.append(r_idx)

        sig_h = sum(_rh(r_idx) for r_idx in range(total_row + 1, sig_end_row + 1))
        data_count = total_row - data_start_row
        if data_count < 1:
            return

        if used + sig_h > page_h:
            # Blok TTD tidak muat di sisa halaman saat ini -> bawa hingga 2 baris data terakhir + TOTAL ke halaman baru
            max_carry = len(page_rows) - 1
            if max_carry >= 1:
                carry = min(3, max_carry)
                break_after = total_row - carry
                if break_after >= data_start_row:
                    ws.row_breaks.append(Break(id=break_after))
        elif page_count > 1 and len(page_rows) == 1 and data_count >= 3:
            # Baris TOTAL jatuh sendirian di halaman terakhir bersama TTD -> tarik 2 baris data terakhir ikut turun
            break_after = total_row - 3
            if break_after >= data_start_row:
                ws.row_breaks.append(Break(id=break_after))

    # Header ringkas tanpa Status / Kategori / Ringkasan stok
    printed_str = timezone.localtime().strftime('%d/%m/%Y %H:%M')
    filter_parts = [f"Periode: {data['period_label']}"]
    if data['selected_item_label']:
        filter_parts.append(f"Nama Barang: {data['selected_item_label']}")
    elif data['search_query']:
        filter_parts.append(f"Nama Barang: {data['search_query']}")
    if data['allocation_filter']:
        filter_parts.append(f"Alokasi: {data['allocation_filter']}")
    filter_parts.append(f"Dicetak: {printed_str} WIB")
    filter_desc = ' | '.join(filter_parts)

    xls_in_hdr = 'MASUK (PERIODE)' if (data['has_date_filter'] or data['allocation_filter']) else 'TOTAL MASUK'
    xls_out_hdr = 'KELUAR (PERIODE)' if (data['has_date_filter'] or data['allocation_filter']) else 'TOTAL KELUAR'

    # Sheet 1: Daftar Stok Barang Rumah Tangga
    ws1 = wb.active
    ws1.title = 'Stok Barang Rumah Tangga'
    has_item_desc = any((e['obj'].description or '').strip() for e in items)
    hdr1 = ['NO', 'NAMA BARANG', 'KATEGORI', 'SATUAN', 'MIN. STOK', xls_in_hdr, xls_out_hdr, 'STOK AKTUAL', 'STATUS STOK']
    widths1 = [8, 34, 18, 12, 14, 18, 18, 16, 16]
    if has_item_desc:
        hdr1.append('KETERANGAN')
        widths1.append(30)

    final_w1 = _setup_sheet(ws1, 'LAPORAN INVENTARIS BARANG RUMAH TANGGA ASRAMA', filter_desc, hdr1, '065F46', widths1)
    row_num = 5
    sum_in = 0
    sum_out = 0
    for idx, entry in enumerate(items, start=1):
        obj = entry['obj']
        sum_in += entry['total_in']
        sum_out += entry['total_out']
        vals = [
            idx, obj.name, obj.get_category_display() or obj.category, obj.unit,
            obj.min_stock, entry['total_in'], entry['total_out'], entry['current_stock'],
            entry['stock_status'],
        ]
        if has_item_desc:
            vals.append((obj.description or '').strip() or '-')
        for c_idx, val in enumerate(vals, start=1):
            cell = ws1.cell(row=row_num, column=c_idx, value=val)
            cell.font = Font(name='Calibri', size=10, color='0F172A')
            cell.border = border_all
            cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
        _set_data_row_height(ws1, row_num, vals, final_w1)
        row_num += 1

    tot_fill = PatternFill(start_color='ECFDF5', end_color='ECFDF5', fill_type='solid')
    c_tot_lbl = ws1.cell(row=row_num, column=2, value=f'TOTAL ({len(items)} Jenis Barang)')
    c_tot_lbl.font = Font(name='Calibri', size=10, bold=True)
    c_tot_lbl.alignment = Alignment(horizontal='center', vertical='center')
    for col_i, val in ((6, sum_in), (7, sum_out), (8, data['total_actual_stock'])):
        c = ws1.cell(row=row_num, column=col_i, value=val)
        c.font = Font(name='Calibri', size=10, bold=True)
        c.alignment = Alignment(horizontal='center', vertical='center')
    for c_idx in range(1, len(hdr1) + 1):
        ws1.cell(row=row_num, column=c_idx).border = border_all
        ws1.cell(row=row_num, column=c_idx).fill = tot_fill
    ws1.row_dimensions[row_num].height = 20
    sig_end1 = _append_signature_block(ws1, row_num, len(hdr1))
    _prevent_orphan_signature_break(ws1, 5, row_num, sig_end1, final_w1)

    # Sheet 2: Riwayat Pengambilan Barang (Keluar)
    ws2 = wb.create_sheet(title='Riwayat Pengambilan')
    has_out_notes = any((rec.notes or '').strip() for rec in stock_out_list)
    hdr2 = ['NO', 'TANGGAL', 'NAMA BARANG', 'KATEGORI', 'JUMLAH KELUAR', 'SATUAN', 'ALOKASI PENEMPATAN', 'NAMA PENGAMBIL', 'PETUGAS PENCATAT']
    widths2 = [8, 15, 30, 17, 17, 12, 26, 24, 22]
    if has_out_notes:
        hdr2.append('KETERANGAN')
        widths2.append(28)

    final_w2 = _setup_sheet(ws2, 'RIWAYAT PENGAMBILAN BARANG RUMAH TANGGA (KELUAR)', filter_desc, hdr2, '1E3A8A', widths2)
    row_num = 5
    out_qty_sum = 0
    for idx, rec in enumerate(stock_out_list, start=1):
        out_qty_sum += rec.quantity
        recorder = (rec.recorded_by.full_name or rec.recorded_by.username) if rec.recorded_by else '-'
        vals = [
            idx, rec.date.strftime('%d/%m/%Y') if rec.date else '-', rec.item.name,
            rec.item.category, rec.quantity, rec.item.unit,
            rec.allocation or '-', rec.recipient_name or '-', recorder,
        ]
        if has_out_notes:
            vals.append((rec.notes or '').strip() or '-')
        for c_idx, val in enumerate(vals, start=1):
            cell = ws2.cell(row=row_num, column=c_idx, value=val)
            cell.font = Font(name='Calibri', size=10, color='0F172A')
            cell.border = border_all
            cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
        _set_data_row_height(ws2, row_num, vals, final_w2)
        row_num += 1

    tot_fill2 = PatternFill(start_color='EFF6FF', end_color='EFF6FF', fill_type='solid')
    c_out_lbl = ws2.cell(row=row_num, column=3, value=f'TOTAL ({len(stock_out_list)} Transaksi)')
    c_out_lbl.font = Font(name='Calibri', size=10, bold=True)
    c_out_lbl.alignment = Alignment(horizontal='center', vertical='center')
    c_out = ws2.cell(row=row_num, column=5, value=out_qty_sum)
    c_out.font = Font(name='Calibri', size=10, bold=True)
    c_out.alignment = Alignment(horizontal='center', vertical='center')
    for c_idx in range(1, len(hdr2) + 1):
        ws2.cell(row=row_num, column=c_idx).border = border_all
        ws2.cell(row=row_num, column=c_idx).fill = tot_fill2
    ws2.row_dimensions[row_num].height = 20
    sig_end2 = _append_signature_block(ws2, row_num, len(hdr2))
    _prevent_orphan_signature_break(ws2, 5, row_num, sig_end2, final_w2)

    # Sheet 3: Riwayat Barang Masuk
    ws3 = wb.create_sheet(title='Riwayat Barang Masuk')
    has_in_notes = any((rec.notes or '').strip() for rec in stock_in_list)
    hdr3 = ['NO', 'TANGGAL MASUK', 'NAMA BARANG', 'KATEGORI', 'JUMLAH MASUK', 'SATUAN', 'SUMBER / VENDOR', 'PETUGAS PENCATAT']
    widths3 = [8, 17, 32, 17, 17, 12, 28, 22]
    if has_in_notes:
        hdr3.append('KETERANGAN')
        widths3.append(28)

    final_w3 = _setup_sheet(ws3, 'RIWAYAT BARANG RUMAH TANGGA MASUK (RESTOCK)', filter_desc, hdr3, '0F766E', widths3)
    row_num = 5
    in_qty_sum = 0
    for idx, rec in enumerate(stock_in_list, start=1):
        in_qty_sum += rec.quantity
        recorder = (rec.recorded_by.full_name or rec.recorded_by.username) if rec.recorded_by else '-'
        vals = [
            idx, rec.date.strftime('%d/%m/%Y') if rec.date else '-', rec.item.name,
            rec.item.category, rec.quantity, rec.item.unit,
            rec.source_origin or 'Pengadaan Internal', recorder,
        ]
        if has_in_notes:
            vals.append((rec.notes or '').strip() or '-')
        for c_idx, val in enumerate(vals, start=1):
            cell = ws3.cell(row=row_num, column=c_idx, value=val)
            cell.font = Font(name='Calibri', size=10, color='0F172A')
            cell.border = border_all
            cell.alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
        _set_data_row_height(ws3, row_num, vals, final_w3)
        row_num += 1

    tot_fill3 = PatternFill(start_color='F0FDFA', end_color='F0FDFA', fill_type='solid')
    c_in_lbl = ws3.cell(row=row_num, column=3, value=f'TOTAL ({len(stock_in_list)} Transaksi)')
    c_in_lbl.font = Font(name='Calibri', size=10, bold=True)
    c_in_lbl.alignment = Alignment(horizontal='center', vertical='center')
    c_in = ws3.cell(row=row_num, column=5, value=in_qty_sum)
    c_in.font = Font(name='Calibri', size=10, bold=True)
    c_in.alignment = Alignment(horizontal='center', vertical='center')
    for c_idx in range(1, len(hdr3) + 1):
        ws3.cell(row=row_num, column=c_idx).border = border_all
        ws3.cell(row=row_num, column=c_idx).fill = tot_fill3
    ws3.row_dimensions[row_num].height = 20
    sig_end3 = _append_signature_block(ws3, row_num, len(hdr3))
    _prevent_orphan_signature_break(ws3, 5, row_num, sig_end3, final_w3)

    buf = io.BytesIO()
    wb.save(buf)
    today_tag = timezone.localdate().strftime('%Y%m%d')
    response = HttpResponse(
        buf.getvalue(),
        content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    )
    response['Content-Disposition'] = f'attachment; filename="Inventaris_Barang_Rumah_Tangga_{today_tag}.xlsx"'
    return response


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

            stock_msg = ''
            if _is_household_admin(request.user) and 'new_stock' in request.POST:
                raw_new_stock = (request.POST.get('new_stock') or '').strip()
                if raw_new_stock != '':
                    try:
                        parsed_stock = int(raw_new_stock)
                    except (ValueError, TypeError):
                        messages.error(request, 'Gagal: Jumlah stok baru harus berupa angka bulat yang valid.')
                        return redirect('inventory_household')
                    if parsed_stock < 0:
                        messages.error(request, 'Gagal: Jumlah stok baru tidak boleh kurang dari 0.')
                        return redirect('inventory_household')
                    _, old_stock, updated_stock, diff = _apply_household_stock_adjustment(
                        item.pk, parsed_stock, request.user, notes=request.POST.get('adjustment_notes', '')
                    )
                    if diff != 0:
                        stock_msg = f' Stok disesuaikan: {old_stock} -> {updated_stock} {item.unit}.'

            try:
                ChangeStamp.bump('sync')
            except Exception:
                pass
            messages.success(request, f'Foto & informasi produk "{item.name}" berhasil diperbarui!{stock_msg}')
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

            request.session['clear_household_restock_cart'] = True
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
        if not recipient_name:
            recipient_name = (
                (getattr(request.user, 'full_name', '') or '').strip()
                or (request.user.get_full_name() or '').strip()
                or (getattr(request.user, 'username', '') or '').strip()
            )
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

        request.session['clear_household_take_cart'] = True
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
