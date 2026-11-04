from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.http import JsonResponse
from django.db import transaction
from django.db.models import Sum, Q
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
    InventoryItem, HouseholdItem, HouseholdStockIn, HouseholdStockOut,
    OvertimeReport, NeedReport
)
from rooms.models import Room, Building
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


@login_required
def inventory_rooms_view(request):
    """
    Submenu: Daftar Inventaris Ruangan.
    Menampilkan dan mengelola data inventaris barang per kamar/gedung asrama.
    """
    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'add':
            item_name = request.POST.get('item_name', '').strip()
            room_id = request.POST.get('room_id', '').strip()
            try:
                quantity = int(request.POST.get('quantity', 1) or 1)
            except (ValueError, TypeError):
                quantity = 1
            condition = request.POST.get('condition', 'Baik')
            notes = request.POST.get('notes', '').strip()

            room = Room.objects.filter(pk=room_id).first() if room_id else None
            if item_name:
                InventoryItem.objects.create(
                    item_name=item_name,
                    room=room,
                    quantity=max(1, quantity),
                    condition=condition,
                    notes=notes
                )
                messages.success(request, f'Inventaris ruangan "{item_name}" berhasil ditambahkan.')
            else:
                messages.error(request, 'Gagal: Nama barang inventaris wajib diisi.')
            return redirect('inventory_rooms')

        elif action == 'edit':
            item_id = request.POST.get('item_id')
            item = get_object_or_404(InventoryItem, pk=item_id)
            item.item_name = request.POST.get('item_name', item.item_name).strip()
            room_id = request.POST.get('room_id', '').strip()
            item.room = Room.objects.filter(pk=room_id).first() if room_id else None
            try:
                item.quantity = max(1, int(request.POST.get('quantity', item.quantity) or 1))
            except (ValueError, TypeError):
                pass
            item.condition = request.POST.get('condition', item.condition)
            item.notes = request.POST.get('notes', '').strip()
            item.save()
            messages.success(request, f'Inventaris "{item.item_name}" berhasil diperbarui.')
            return redirect('inventory_rooms')

    # Filter parameters
    q = request.POST.get('q') if request.method == 'POST' else request.GET.get('q', '').strip()
    building_id = request.GET.get('building')
    room_id = request.GET.get('room')
    condition = request.GET.get('condition', '')

    # Filter items hanya dari gedung aktif (visible) atau barang tanpa ruangan
    items_qs = InventoryItem.objects.select_related('room', 'room__building').filter(
        Q(room__isnull=True) | Q(room__building__visible=True)
    )

    if q:
        items_qs = items_qs.filter(Q(item_name__icontains=q) | Q(notes__icontains=q))
    if building_id:
        items_qs = items_qs.filter(room__building_id=building_id)
    if room_id:
        items_qs = items_qs.filter(room_id=room_id)
    if condition:
        items_qs = items_qs.filter(condition=condition)

    # Summary Statistics (Hanya dari gedung aktif / visible)
    visible_items_all = InventoryItem.objects.filter(
        Q(room__isnull=True) | Q(room__building__visible=True)
    )
    total_items = visible_items_all.count()
    total_qty = visible_items_all.aggregate(total=Sum('quantity'))['total'] or 0
    total_good = visible_items_all.filter(condition='Baik').aggregate(total=Sum('quantity'))['total'] or 0
    total_damaged = total_qty - total_good
    total_rooms = visible_items_all.filter(room__isnull=False).values('room').distinct().count()

    buildings = Building.objects.filter(visible=True).order_by('order', 'name')
    rooms = Room.objects.filter(building__visible=True).select_related('building').order_by('building__order', 'number')

    context = {
        'items': items_qs,
        'buildings': buildings,
        'rooms': rooms,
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
    Hapus inventaris ruangan.
    """
    if request.method == 'POST':
        item = get_object_or_404(InventoryItem, pk=pk)
        name = item.item_name
        item.delete()
        messages.success(request, f'Inventaris "{name}" berhasil dihapus.')
    return redirect('inventory_rooms')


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

        enriched_items.append({
            'obj': item,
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

        if mode == 'new':
            categories = request.POST.getlist('new_category[]') or request.POST.getlist('new_category') or request.POST.getlist('category')
            units = request.POST.getlist('new_unit[]') or request.POST.getlist('new_unit') or request.POST.getlist('unit')
            min_stocks = request.POST.getlist('new_min_stock[]') or request.POST.getlist('new_min_stock') or request.POST.getlist('min_stock')
            descriptions = request.POST.getlist('new_description[]') or request.POST.getlist('new_description') or request.POST.getlist('description')
            quantities = request.POST.getlist('new_quantity[]') or request.POST.getlist('new_quantity') or request.POST.getlist('quantity')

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
                rows_to_save.append((name, cat, unit, min_s, desc, qty))

            if not rows_to_save:
                messages.error(request, 'Gagal: Silakan isi minimal satu nama barang baru.')
                return redirect('inventory_household')

            created_count = 0
            with transaction.atomic():
                for name, cat, unit, min_s, desc, qty in rows_to_save:
                    item, created = HouseholdItem.objects.get_or_create(
                        name=name,
                        defaults={
                            'category': cat,
                            'unit': unit,
                            'min_stock': min_s,
                            'description': desc
                        }
                    )
                    if not created:
                        item.category = cat
                        item.unit = unit
                        item.min_stock = min_s
                        if desc:
                            item.description = desc
                        item.save()
                    else:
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
                name, _, unit, _, _, qty = rows_to_save[0]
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


@login_required
def need_report_view(request):
    """
    Laporan Kebutuhan Pengadaan Sarana & Prasarana.
    """
    if request.method == 'POST':
        name = request.POST.get('item_name')
        qty = request.POST.get('quantity', 1)
        urgency = request.POST.get('urgency', 'Biasa')
        reason = request.POST.get('reason')

        NeedReport.objects.create(
            officer=request.user,
            item_name=name,
            quantity=qty,
            urgency=urgency,
            reason=reason
        )
        messages.success(request, 'Laporan kebutuhan berhasil dikirim!')
        return redirect('need_reports')

    reports = NeedReport.objects.all()
    return render(request, 'info/needs.html', {'reports': reports})
