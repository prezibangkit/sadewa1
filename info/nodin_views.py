import base64
import json
import mimetypes
import os
import re

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from access.permissions import can_do, can_view

from .models import NotaDinas, NotaDinasSetting
from .nodin_exporter import (
    generate_nodin_docx_bytes,
    generate_nodin_pdf_bytes,
    get_default_unit_asrama_logo_path,
    get_default_unit_asrama_logo_version,
)
from .nodin_service import (
    DEFAULT_NODIN_PATTERN,
    DEFAULT_NODIN_PLACE,
    DEFAULT_SAMPLE_HEADERS,
    DEFAULT_SAMPLE_ROWS,
    NODIN_DATA_SOURCES,
    extract_place_from_place_date,
    extract_sequence_from_number,
    fetch_nodin_source_data,
    format_nodin_place_date,
    generate_next_nodin_number,
    infer_pattern_from_existing_number,
    parse_date_safe,
)


def _can_access_nodin(user):
    if not user or not user.is_authenticated:
        return False
    return bool(
        user.is_superuser
        or getattr(user, 'role', '') in ['Admin', 'Petugas']
        or can_view(user, 'documents')
    )


def _can_manage_nodin(user):
    if not user or not user.is_authenticated:
        return False
    return bool(
        user.is_superuser
        or getattr(user, 'role', '') in ['Admin', 'Petugas']
        or can_do(user, 'documents', 'add')
        or can_do(user, 'documents', 'edit')
    )


def _safe_filename(text, ext):
    cleaned = re.sub(r'[^A-Za-z0-9._-]+', '_', str(text or 'NODIN')).strip('_')
    if not cleaned:
        cleaned = 'NODIN'
    return f"NODIN_{cleaned}.{ext}"


def _read_uploaded_image_as_data_uri(uploaded_file):
    if not uploaded_file:
        return ''
    try:
        content = uploaded_file.read()
        if not content:
            return ''
        ctype = getattr(uploaded_file, 'content_type', '') or 'image/png'
        if not ctype.startswith('image/'):
            ctype = 'image/png'
        b64 = base64.b64encode(content).decode('ascii')
        return f"data:{ctype};base64,{b64}"
    except Exception:
        return ''


def _safe_int(val, default, min_val, max_val):
    try:
        num = int(round(float(val)))
    except (ValueError, TypeError):
        return default
    return max(min_val, min(max_val, num))


def _parse_nodin_payload(request, existing=None):
    """Mengekstrak seluruh field surat Nota Dinas yang dapat diedit dari POST request."""
    setting = NotaDinasSetting.get_settings()
    letter_date = parse_date_safe(request.POST.get('letter_date'), default=timezone.localdate())

    nomor_surat = (request.POST.get('nomor_surat') or '').strip()
    if not nomor_surat:
        nomor_surat, seq_num, _ = generate_next_nodin_number(letter_date=letter_date)
    else:
        seq_num = extract_sequence_from_number(nomor_surat, pattern=setting.number_pattern)
        if not seq_num:
            seq_num = existing.sequence_number if existing else 1

    # Parse JSON tabel dinamis
    raw_headers = request.POST.get('table_headers_json', '')
    raw_rows = request.POST.get('table_rows_json', '')
    try:
        parsed_headers = json.loads(raw_headers) if raw_headers else []
        if not isinstance(parsed_headers, list):
            parsed_headers = []
    except (ValueError, TypeError):
        parsed_headers = []

    try:
        parsed_rows = json.loads(raw_rows) if raw_rows else []
        if not isinstance(parsed_rows, list):
            parsed_rows = []
    except (ValueError, TypeError):
        parsed_rows = []

    headers = [str(h if h is not None else '') for h in parsed_headers]
    rows = []
    for r in parsed_rows:
        if isinstance(r, list):
            rows.append([str(c if c is not None else '') for c in r])

    # TTD Kepala Unit
    sig_type = (request.POST.get('head_signature_type') or 'official').strip().lower()
    if sig_type not in ('official', 'direct', 'upload', 'none'):
        sig_type = 'official'

    sig_data = (request.POST.get('head_unit_signature') or '').strip()
    sig_upload_file = request.FILES.get('head_signature_file')
    if sig_upload_file:
        uploaded_uri = _read_uploaded_image_as_data_uri(sig_upload_file)
        if uploaded_uri:
            sig_data = uploaded_uri
            if sig_type == 'official':
                sig_type = 'upload'
    elif not sig_data and existing and sig_type == existing.head_signature_type:
        sig_data = existing.head_unit_signature

    # Logo Kop kustom
    if request.POST.get('show_kop_logo_present') == '1':
        show_kop_logo = request.POST.get('show_kop_logo') in ('1', 'true', 'True', 'on', 'yes')
    else:
        show_kop_logo = request.POST.get('show_kop_logo', '1') in ('1', 'true', 'True', 'on', 'yes')
    custom_kop_logo = (request.POST.get('custom_kop_logo') or '').strip()
    kop_upload = request.FILES.get('custom_kop_logo_file')
    if kop_upload:
        kop_uri = _read_uploaded_image_as_data_uri(kop_upload)
        if kop_uri:
            custom_kop_logo = kop_uri
    elif request.POST.get('clear_custom_kop_logo') == '1':
        custom_kop_logo = ''
    elif not custom_kop_logo and existing:
        custom_kop_logo = existing.custom_kop_logo

    # Tempat & Tanggal Surat Terbit (tampil di atas Kanit Asrama, otomatis mengikuti Tgl Surat)
    default_place = (existing.letter_place if existing else setting.default_letter_place) or DEFAULT_NODIN_PLACE
    raw_place_date = (request.POST.get('letter_place_date') or '').strip()
    raw_place = (request.POST.get('letter_place') or '').strip()
    if raw_place_date:
        letter_place = extract_place_from_place_date(raw_place_date, fallback=raw_place or default_place)
        letter_place_date = raw_place_date
    else:
        letter_place = raw_place or default_place
        letter_place_date = format_nodin_place_date(letter_place, letter_date)

    return {
        'nomor_surat': nomor_surat,
        'sequence_number': int(seq_num or 1),
        'letter_date': letter_date,
        'letter_place': letter_place[:100],
        'letter_place_date': letter_place_date[:150],
        'letter_title': request.POST.get('letter_title', 'N  O  T  A    –    D  I  N  A  S').strip(),
        'nomor_label': request.POST.get('nomor_label', 'Nomor').strip(),
        'kepada_label': request.POST.get('kepada_label', 'Kepada Yth.').strip(),
        'kepada': request.POST.get('kepada', '').strip(),
        'dari_label': request.POST.get('dari_label', 'Dari').strip(),
        'dari': request.POST.get('dari', '').strip(),
        'perihal_label': request.POST.get('perihal_label', 'Perihal').strip(),
        'perihal': request.POST.get('perihal', '').strip(),
        'opening_text': request.POST.get('opening_text', '').strip(),
        'table_headers': headers,
        'table_rows': rows,
        'closing_text': request.POST.get('closing_text', '').strip(),
        'source_module': (request.POST.get('source_module') or 'manual').strip()[:60],
        'show_kop_logo': show_kop_logo,
        'custom_kop_logo': custom_kop_logo,
        'kop_logo_width': _safe_int(request.POST.get('kop_logo_width'), existing.kop_logo_width if existing else setting.default_kop_logo_width, 60, 680),
        'kop_logo_offset_x': _safe_int(request.POST.get('kop_logo_offset_x'), existing.kop_logo_offset_x if existing else setting.default_kop_logo_offset_x, -350, 350),
        'kop_logo_offset_y': _safe_int(request.POST.get('kop_logo_offset_y'), existing.kop_logo_offset_y if existing else setting.default_kop_logo_offset_y, -150, 350),
        'head_unit_title': request.POST.get('head_unit_title', 'Kanit Asrama').strip(),
        'head_unit_name': request.POST.get('head_unit_name', 'ADE SUGANDI, S.Ap').strip(),
        'head_unit_nip': request.POST.get('head_unit_nip', 'NIP. 197112021991031001').strip(),
        'head_signature_type': sig_type,
        'head_unit_signature': sig_data,
        'sig_width': _safe_int(request.POST.get('sig_width'), existing.sig_width if existing else setting.default_sig_width, 50, 420),
        'sig_offset_x': _safe_int(request.POST.get('sig_offset_x'), existing.sig_offset_x if existing else setting.default_sig_offset_x, -450, 260),
        'sig_offset_y': _safe_int(request.POST.get('sig_offset_y'), existing.sig_offset_y if existing else setting.default_sig_offset_y, -220, 220),
        'sign_block_offset_x': _safe_int(request.POST.get('sign_block_offset_x'), existing.sign_block_offset_x if existing else setting.default_sign_block_offset_x, -450, 120),
        'sign_block_offset_y': _safe_int(request.POST.get('sign_block_offset_y'), existing.sign_block_offset_y if existing else setting.default_sign_block_offset_y, -350, 350),
        'tembusan_label': request.POST.get('tembusan_label', 'Tembusan  :').strip(),
        'tembusan': request.POST.get('tembusan', '').strip(),
        'tembusan_width': _safe_int(request.POST.get('tembusan_width'), existing.tembusan_width if existing else setting.default_tembusan_width, 180, 708),
        'tembusan_offset_x': _safe_int(request.POST.get('tembusan_offset_x'), existing.tembusan_offset_x if existing else setting.default_tembusan_offset_x, -80, 520),
        'tembusan_offset_y': _safe_int(request.POST.get('tembusan_offset_y'), existing.tembusan_offset_y if existing else setting.default_tembusan_offset_y, -450, 350),
    }


def _save_last_nodin_template(payload, clear_custom_kop=False):
    """
    Menyimpan perubahan terakhir dari editor NODIN sebagai template bawaan
    sehingga perubahan template tetap tersimpan saat membuat surat baru berikutnya,
    sementara tanggal surat & nomor surat tetap terisi otomatis.
    """
    setting = NotaDinasSetting.get_settings()
    setting.default_letter_title = payload.get('letter_title', setting.default_letter_title)
    setting.default_nomor_label = payload.get('nomor_label', setting.default_nomor_label)
    setting.default_kepada_label = payload.get('kepada_label', setting.default_kepada_label)
    setting.default_kepada = payload.get('kepada', setting.default_kepada)
    setting.default_dari_label = payload.get('dari_label', setting.default_dari_label)
    setting.default_dari = payload.get('dari', setting.default_dari)
    setting.default_perihal_label = payload.get('perihal_label', setting.default_perihal_label)
    setting.default_perihal = payload.get('perihal', setting.default_perihal)
    setting.default_opening_text = payload.get('opening_text', '')
    setting.default_table_headers = list(payload.get('table_headers') or [])
    setting.default_table_rows = [list(r) for r in (payload.get('table_rows') or [])]
    setting.default_closing_text = payload.get('closing_text', '')

    setting.default_show_kop_logo = bool(payload.get('show_kop_logo', True))
    custom_kop = (payload.get('custom_kop_logo') or '').strip()
    if custom_kop:
        setting.default_kop_logo = custom_kop
    elif clear_custom_kop:
        setting.default_kop_logo = ''
    setting.default_kop_logo_width = payload.get('kop_logo_width', setting.default_kop_logo_width)
    setting.default_kop_logo_offset_x = payload.get('kop_logo_offset_x', setting.default_kop_logo_offset_x)
    setting.default_kop_logo_offset_y = payload.get('kop_logo_offset_y', setting.default_kop_logo_offset_y)

    letter_place = (payload.get('letter_place') or '').strip()
    if letter_place:
        setting.default_letter_place = letter_place[:100]

    setting.default_head_title = payload.get('head_unit_title', setting.default_head_title)
    setting.default_head_name = payload.get('head_unit_name', setting.default_head_name)
    setting.default_head_nip = payload.get('head_unit_nip', setting.default_head_nip)

    sig_type = payload.get('head_signature_type', 'official')
    setting.default_head_signature_type = sig_type
    sig_data = (payload.get('head_unit_signature') or '').strip()
    if sig_type in ('direct', 'upload') and sig_data:
        setting.default_template_signature = sig_data
    setting.default_sig_width = payload.get('sig_width', setting.default_sig_width)
    setting.default_sig_offset_x = payload.get('sig_offset_x', setting.default_sig_offset_x)
    setting.default_sig_offset_y = payload.get('sig_offset_y', setting.default_sig_offset_y)
    setting.default_sign_block_offset_x = payload.get('sign_block_offset_x', setting.default_sign_block_offset_x)
    setting.default_sign_block_offset_y = payload.get('sign_block_offset_y', setting.default_sign_block_offset_y)

    setting.default_tembusan_label = payload.get('tembusan_label', setting.default_tembusan_label)
    setting.default_tembusan = payload.get('tembusan', '')
    setting.default_tembusan_width = payload.get('tembusan_width', setting.default_tembusan_width)
    setting.default_tembusan_offset_x = payload.get('tembusan_offset_x', setting.default_tembusan_offset_x)
    setting.default_tembusan_offset_y = payload.get('tembusan_offset_y', setting.default_tembusan_offset_y)
    setting.has_custom_template = True
    setting.save()
    return setting


def _get_default_static_kop_logo_url():
    version = get_default_unit_asrama_logo_version()
    return f"{reverse('nodin_default_kop_logo')}?v={version}"


@login_required
def nodin_default_kop_logo_view(request):
    """
    Menyajikan file logo kop default langsung dari static/image/logo_unit_asrama.png
    dengan header no-cache agar penggantian file logo langsung tampil tanpa tertahan
    cache WhiteNoise (max-age 1 tahun) maupun folder staticfiles lama.
    """
    if not _can_access_nodin(request.user):
        return HttpResponseForbidden('Anda tidak memiliki hak akses ke dokumen Nota Dinas.')
    path = get_default_unit_asrama_logo_path()
    if not path or not os.path.exists(path):
        return HttpResponse(status=404)
    content_type, _ = mimetypes.guess_type(path)
    with open(path, 'rb') as f:
        data = f.read()
    response = HttpResponse(data, content_type=content_type or 'image/png')
    response['Cache-Control'] = 'no-cache, must-revalidate'
    return response


@login_required
def nodin_list_view(request):
    """
    Halaman Utama Menu NODIN (Nota Dinas) di bawah Arsip Dokumen, SK & SOP Asrama:
    - Editor interaktif sesuai template resmi (setiap kata/kalimat, tabel, dan TTD dapat diubah)
    - Tarik data otomatis dari berbagai menu operasional
    - Penomoran otomatis sesuai pola yang ada
    - Export langsung ke PDF / DOCX dan arsip daftar NODIN
    """
    if not _can_access_nodin(request.user):
        messages.error(request, 'Anda tidak memiliki hak akses ke menu Nota Dinas (NODIN).')
        return redirect('dashboard')

    setting = NotaDinasSetting.get_settings()
    today = timezone.localdate()
    can_manage = _can_manage_nodin(request.user)

    edit_id = request.GET.get('edit')
    duplicate_id = request.GET.get('duplicate')
    editing_nodin = None

    next_number, next_seq, active_pattern = generate_next_nodin_number(letter_date=today)

    if edit_id:
        editing_nodin = get_object_or_404(NotaDinas, pk=edit_id)
        edit_place = (editing_nodin.letter_place or setting.default_letter_place or DEFAULT_NODIN_PLACE).strip()
        edit_place_date = (editing_nodin.letter_place_date or '').strip() or format_nodin_place_date(edit_place, editing_nodin.letter_date)
        draft = {
            'id': editing_nodin.id,
            'nomor_surat': editing_nodin.nomor_surat,
            'letter_date': editing_nodin.letter_date.strftime('%Y-%m-%d'),
            'letter_place': edit_place,
            'letter_place_date': edit_place_date,
            'letter_title': editing_nodin.letter_title,
            'nomor_label': editing_nodin.nomor_label,
            'kepada_label': editing_nodin.kepada_label,
            'kepada': editing_nodin.kepada,
            'dari_label': editing_nodin.dari_label,
            'dari': editing_nodin.dari,
            'perihal_label': editing_nodin.perihal_label,
            'perihal': editing_nodin.perihal,
            'opening_text': editing_nodin.opening_text,
            'table_headers': editing_nodin.table_headers or list(DEFAULT_SAMPLE_HEADERS),
            'table_rows': editing_nodin.table_rows if editing_nodin.table_rows is not None else [],
            'closing_text': editing_nodin.closing_text,
            'source_module': editing_nodin.source_module or 'manual',
            'show_kop_logo': editing_nodin.show_kop_logo,
            'custom_kop_logo': editing_nodin.custom_kop_logo,
            'kop_logo_width': editing_nodin.kop_logo_width,
            'kop_logo_offset_x': editing_nodin.kop_logo_offset_x,
            'kop_logo_offset_y': editing_nodin.kop_logo_offset_y,
            'head_unit_title': editing_nodin.head_unit_title,
            'head_unit_name': editing_nodin.head_unit_name,
            'head_unit_nip': editing_nodin.head_unit_nip,
            'head_signature_type': editing_nodin.head_signature_type,
            'head_unit_signature': editing_nodin.head_unit_signature,
            'sig_width': editing_nodin.sig_width,
            'sig_offset_x': editing_nodin.sig_offset_x,
            'sig_offset_y': editing_nodin.sig_offset_y,
            'sign_block_offset_x': editing_nodin.sign_block_offset_x,
            'sign_block_offset_y': editing_nodin.sign_block_offset_y,
            'tembusan_label': editing_nodin.tembusan_label,
            'tembusan': editing_nodin.tembusan,
            'tembusan_width': editing_nodin.tembusan_width,
            'tembusan_offset_x': editing_nodin.tembusan_offset_x,
            'tembusan_offset_y': editing_nodin.tembusan_offset_y,
        }
    elif duplicate_id:
        src = get_object_or_404(NotaDinas, pk=duplicate_id)
        dup_place = (src.letter_place or setting.default_letter_place or DEFAULT_NODIN_PLACE).strip()
        draft = {
            'id': '',
            'nomor_surat': next_number,
            'letter_date': today.strftime('%Y-%m-%d'),
            'letter_place': dup_place,
            'letter_place_date': format_nodin_place_date(dup_place, today),
            'letter_title': src.letter_title,
            'nomor_label': src.nomor_label,
            'kepada_label': src.kepada_label,
            'kepada': src.kepada,
            'dari_label': src.dari_label,
            'dari': src.dari,
            'perihal_label': src.perihal_label,
            'perihal': src.perihal,
            'opening_text': src.opening_text,
            'table_headers': src.table_headers or list(DEFAULT_SAMPLE_HEADERS),
            'table_rows': src.table_rows or [],
            'closing_text': src.closing_text,
            'source_module': src.source_module or 'manual',
            'show_kop_logo': src.show_kop_logo,
            'custom_kop_logo': src.custom_kop_logo,
            'kop_logo_width': src.kop_logo_width,
            'kop_logo_offset_x': src.kop_logo_offset_x,
            'kop_logo_offset_y': src.kop_logo_offset_y,
            'head_unit_title': src.head_unit_title,
            'head_unit_name': src.head_unit_name,
            'head_unit_nip': src.head_unit_nip,
            'head_signature_type': src.head_signature_type,
            'head_unit_signature': src.head_unit_signature,
            'sig_width': src.sig_width,
            'sig_offset_x': src.sig_offset_x,
            'sig_offset_y': src.sig_offset_y,
            'sign_block_offset_x': src.sign_block_offset_x,
            'sign_block_offset_y': src.sign_block_offset_y,
            'tembusan_label': src.tembusan_label,
            'tembusan': src.tembusan,
            'tembusan_width': src.tembusan_width,
            'tembusan_offset_x': src.tembusan_offset_x,
            'tembusan_offset_y': src.tembusan_offset_y,
        }
    else:
        draft_place = (setting.default_letter_place or DEFAULT_NODIN_PLACE).strip()
        draft_sig_type = setting.default_head_signature_type or 'official'
        draft_sig_data = (
            (setting.default_template_signature or setting.default_head_signature or '')
            if draft_sig_type in ('direct', 'upload')
            else ''
        )
        draft_headers = (
            list(setting.default_table_headers)
            if setting.default_table_headers
            else list(DEFAULT_SAMPLE_HEADERS)
        )
        draft_rows = (
            [list(r) for r in setting.default_table_rows]
            if setting.has_custom_template
            else [list(r) for r in DEFAULT_SAMPLE_ROWS]
        )
        draft = {
            'id': '',
            'nomor_surat': next_number,
            'letter_date': today.strftime('%Y-%m-%d'),
            'letter_place': draft_place,
            'letter_place_date': format_nodin_place_date(draft_place, today),
            'letter_title': setting.default_letter_title if setting.has_custom_template else (setting.default_letter_title or 'N  O  T  A    –    D  I  N  A  S'),
            'nomor_label': setting.default_nomor_label if setting.has_custom_template else (setting.default_nomor_label or 'Nomor'),
            'kepada_label': setting.default_kepada_label if setting.has_custom_template else (setting.default_kepada_label or 'Kepada Yth.'),
            'kepada': setting.default_kepada,
            'dari_label': setting.default_dari_label if setting.has_custom_template else (setting.default_dari_label or 'Dari'),
            'dari': setting.default_dari,
            'perihal_label': setting.default_perihal_label if setting.has_custom_template else (setting.default_perihal_label or 'Perihal'),
            'perihal': setting.default_perihal if setting.has_custom_template else (setting.default_perihal or 'Laporan Kebutuhan'),
            'opening_text': setting.default_opening_text if setting.has_custom_template else (setting.default_opening_text or 'Dalam rangka mendukung lancarnya pelaksanaan diklat, adapun kebutuhan Asrama yang harus segera dipenuhi sebagai berikut:'),
            'table_headers': draft_headers,
            'table_rows': draft_rows,
            'closing_text': setting.default_closing_text if setting.has_custom_template else (setting.default_closing_text or 'Terimakasih atas bantuan dan dukungannya.'),
            'source_module': 'manual',
            'show_kop_logo': setting.default_show_kop_logo,
            'custom_kop_logo': '',
            'kop_logo_width': setting.default_kop_logo_width or 380,
            'kop_logo_offset_x': setting.default_kop_logo_offset_x or 0,
            'kop_logo_offset_y': setting.default_kop_logo_offset_y or 0,
            'head_unit_title': setting.default_head_title,
            'head_unit_name': setting.default_head_name,
            'head_unit_nip': setting.default_head_nip,
            'head_signature_type': draft_sig_type,
            'head_unit_signature': draft_sig_data,
            'sig_width': setting.default_sig_width or 165,
            'sig_offset_x': setting.default_sig_offset_x or 0,
            'sig_offset_y': setting.default_sig_offset_y or 0,
            'sign_block_offset_x': setting.default_sign_block_offset_x or 0,
            'sign_block_offset_y': setting.default_sign_block_offset_y or 0,
            'tembusan_label': setting.default_tembusan_label if setting.has_custom_template else (setting.default_tembusan_label or 'Tembusan  :'),
            'tembusan': setting.default_tembusan,
            'tembusan_width': setting.default_tembusan_width or 420,
            'tembusan_offset_x': setting.default_tembusan_offset_x or 0,
            'tembusan_offset_y': setting.default_tembusan_offset_y or 0,
        }

    nodin_records = NotaDinas.objects.select_related('created_by').all()[:100]

    return render(request, 'info/nodin.html', {
        'setting': setting,
        'active_pattern': active_pattern,
        'next_number': next_number,
        'next_seq': next_seq,
        'draft': draft,
        'draft_headers_json': json.dumps(draft['table_headers']),
        'draft_rows_json': json.dumps(draft['table_rows']),
        'editing_nodin': editing_nodin,
        'nodin_records': nodin_records,
        'data_sources': NODIN_DATA_SOURCES,
        'data_sources_json': json.dumps(NODIN_DATA_SOURCES),
        'can_manage_nodin': can_manage,
        'default_static_kop_logo_url': _get_default_static_kop_logo_url(),
        'today': today,
    })


@login_required
def nodin_save_view(request):
    """Menyimpan Nota Dinas baru atau perubahan draft NODIN ke database."""
    if not _can_manage_nodin(request.user):
        return HttpResponseForbidden('Anda tidak memiliki hak akses untuk menyimpan Nota Dinas.')
    if request.method != 'POST':
        return redirect('nodin_list')

    nodin_id = (request.POST.get('nodin_id') or '').strip()
    existing = get_object_or_404(NotaDinas, pk=nodin_id) if nodin_id else None
    payload = _parse_nodin_payload(request, existing=existing)

    # Validasi nomor unik
    dup_qs = NotaDinas.objects.filter(nomor_surat=payload['nomor_surat'])
    if existing:
        dup_qs = dup_qs.exclude(pk=existing.pk)
    if dup_qs.exists():
        messages.error(
            request,
            f"Nomor surat '{payload['nomor_surat']}' sudah digunakan. Silakan gunakan tombol Nomor Otomatis atau ubah nomor surat."
        )
        return redirect(f"/informasi/dokumen/nodin/?edit={existing.id}" if existing else 'nodin_list')

    if existing:
        for k, v in payload.items():
            setattr(existing, k, v)
        existing.save()
        saved_obj = existing
        messages.success(request, f"Nota Dinas '{saved_obj.nomor_surat}' berhasil diperbarui!")
    else:
        saved_obj = NotaDinas.objects.create(created_by=request.user, **payload)
        messages.success(request, f"Nota Dinas '{saved_obj.nomor_surat}' berhasil disimpan ke arsip!")

    # Simpan perubahan terakhir sebagai template bawaan agar tetap tersimpan
    _save_last_nodin_template(
        payload,
        clear_custom_kop=(request.POST.get('clear_custom_kop_logo') == '1'),
    )

    # Jika pengguna memilih simpan pola nomor dari surat ini sebagai pola default berikutnya
    if request.POST.get('sync_pattern') == '1':
        setting = NotaDinasSetting.get_settings()
        inferred = infer_pattern_from_existing_number(saved_obj.nomor_surat, fallback_pattern=setting.number_pattern)
        if inferred:
            setting.number_pattern = inferred
            setting.save(update_fields=['number_pattern', 'updated_at'])

    return redirect(f"/informasi/dokumen/nodin/?edit={saved_obj.id}")


@login_required
def nodin_export_draft_view(request):
    """
    Mengekspor langsung isi editor NODIN saat ini (beserta seluruh kata/kalimat, tabel, dan TTD yang baru diedit)
    ke format PDF atau DOCX. Opsional dapat langsung menyimpan ke arsip jika save_before_export=1.
    """
    if not _can_access_nodin(request.user):
        return HttpResponseForbidden('Anda tidak memiliki hak akses untuk mengekspor Nota Dinas.')
    if request.method != 'POST':
        return redirect('nodin_list')

    export_fmt = (request.POST.get('export_format') or 'pdf').strip().lower()
    if export_fmt not in ('pdf', 'docx'):
        export_fmt = 'pdf'

    nodin_id = (request.POST.get('nodin_id') or '').strip()
    existing = NotaDinas.objects.filter(pk=nodin_id).first() if nodin_id else None
    payload = _parse_nodin_payload(request, existing=existing)

    # Simpan perubahan template terakhir bagi pengelola NODIN agar tetap tersimpan saat export
    if _can_manage_nodin(request.user):
        _save_last_nodin_template(
            payload,
            clear_custom_kop=(request.POST.get('clear_custom_kop_logo') == '1'),
        )

    # Opsional simpan sebelum export jika user mencentang & punya izin
    if request.POST.get('save_before_export') == '1' and _can_manage_nodin(request.user):
        dup_qs = NotaDinas.objects.filter(nomor_surat=payload['nomor_surat'])
        if existing:
            dup_qs = dup_qs.exclude(pk=existing.pk)
        if not dup_qs.exists():
            if existing:
                for k, v in payload.items():
                    setattr(existing, k, v)
                existing.save()
            else:
                NotaDinas.objects.create(created_by=request.user, **payload)

    if export_fmt == 'docx':
        content_bytes = generate_nodin_docx_bytes(payload)
        filename = _safe_filename(payload['nomor_surat'], 'docx')
        response = HttpResponse(
            content_bytes,
            content_type='application/vnd.openxmlformats-officedocument.wordprocessingml.document'
        )
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        return response

    content_bytes = generate_nodin_pdf_bytes(payload)
    filename = _safe_filename(payload['nomor_surat'], 'pdf')
    response = HttpResponse(content_bytes, content_type='application/pdf')
    disposition = 'attachment' if request.POST.get('download') == '1' else 'inline'
    response['Content-Disposition'] = f'{disposition}; filename="{filename}"'
    return response


@login_required
def nodin_pdf_view(request, pk):
    """Unduh / pratinjau PDF Nota Dinas tersimpan."""
    if not _can_access_nodin(request.user):
        return HttpResponseForbidden('Anda tidak memiliki hak akses ke dokumen Nota Dinas.')
    nodin = get_object_or_404(NotaDinas, pk=pk)
    pdf_bytes = generate_nodin_pdf_bytes(nodin)
    filename = _safe_filename(nodin.nomor_surat, 'pdf')
    response = HttpResponse(pdf_bytes, content_type='application/pdf')
    disposition = 'attachment' if request.GET.get('download') == '1' else 'inline'
    response['Content-Disposition'] = f'{disposition}; filename="{filename}"'
    return response


@login_required
def nodin_docx_view(request, pk):
    """Unduh dokumen Word (.docx) Nota Dinas tersimpan."""
    if not _can_access_nodin(request.user):
        return HttpResponseForbidden('Anda tidak memiliki hak akses ke dokumen Nota Dinas.')
    nodin = get_object_or_404(NotaDinas, pk=pk)
    docx_bytes = generate_nodin_docx_bytes(nodin)
    filename = _safe_filename(nodin.nomor_surat, 'docx')
    response = HttpResponse(
        docx_bytes,
        content_type='application/vnd.openxmlformats-officedocument.wordprocessingml.document'
    )
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response


@login_required
def nodin_delete_view(request, pk):
    """Hapus arsip Nota Dinas."""
    if not _can_manage_nodin(request.user):
        return HttpResponseForbidden('Anda tidak memiliki hak akses untuk menghapus Nota Dinas.')
    nodin = get_object_or_404(NotaDinas, pk=pk)
    if request.method == 'POST':
        nomor = nodin.nomor_surat
        nodin.delete()
        messages.success(request, f"Nota Dinas '{nomor}' berhasil dihapus dari arsip.")
    return redirect('nodin_list')


@login_required
def nodin_settings_save_view(request):
    """Menyimpan pengaturan default pola nomor, Kop Logo, dan TTD Kepala Unit untuk NODIN."""
    if not _can_manage_nodin(request.user):
        return HttpResponseForbidden('Anda tidak memiliki hak akses mengubah pengaturan Nota Dinas.')
    if request.method == 'POST':
        setting = NotaDinasSetting.get_settings()
        pattern = (request.POST.get('number_pattern') or '').strip()
        if pattern:
            setting.number_pattern = pattern
        else:
            setting.number_pattern = DEFAULT_NODIN_PATTERN

        setting.default_letter_place = (request.POST.get('default_letter_place') or setting.default_letter_place or DEFAULT_NODIN_PLACE).strip()[:100]
        setting.default_kepada = (request.POST.get('default_kepada') or setting.default_kepada).strip()
        setting.default_dari = (request.POST.get('default_dari') or setting.default_dari).strip()
        setting.default_head_title = (request.POST.get('default_head_title') or setting.default_head_title).strip()
        setting.default_head_name = (request.POST.get('default_head_name') or setting.default_head_name).strip()
        setting.default_head_nip = (request.POST.get('default_head_nip') or setting.default_head_nip).strip()
        setting.default_tembusan = (request.POST.get('default_tembusan') or '').strip()

        sig_type = (request.POST.get('default_head_signature_type') or setting.default_head_signature_type).strip().lower()
        if sig_type in ('official', 'direct', 'upload', 'none'):
            setting.default_head_signature_type = sig_type

        sig_upload = request.FILES.get('default_head_signature_file')
        if sig_upload:
            uri = _read_uploaded_image_as_data_uri(sig_upload)
            if uri:
                setting.default_head_signature = uri
        elif request.POST.get('reset_default_signature') == '1':
            setting.default_head_signature = ''
            setting.default_template_signature = ''
            setting.default_head_signature_type = 'official'

        kop_upload = request.FILES.get('default_kop_logo_file')
        if kop_upload:
            uri = _read_uploaded_image_as_data_uri(kop_upload)
            if uri:
                setting.default_kop_logo = uri
        elif request.POST.get('reset_default_kop_logo') == '1':
            setting.default_kop_logo = ''

        if request.POST.get('reset_template_default') == '1':
            if not kop_upload:
                setting.default_kop_logo = ''
            setting.default_show_kop_logo = True
            setting.default_kop_logo_width = 380
            setting.default_kop_logo_offset_x = 0
            setting.default_kop_logo_offset_y = 0
            setting.default_letter_title = 'N  O  T  A    –    D  I  N  A  S'
            setting.default_nomor_label = 'Nomor'
            setting.default_kepada_label = 'Kepada Yth.'
            setting.default_dari_label = 'Dari'
            setting.default_perihal_label = 'Perihal'
            setting.default_perihal = 'Laporan Kebutuhan'
            setting.default_opening_text = 'Dalam rangka mendukung lancarnya pelaksanaan diklat, adapun kebutuhan Asrama yang harus segera dipenuhi sebagai berikut:'
            setting.default_table_headers = []
            setting.default_table_rows = []
            setting.default_closing_text = 'Terimakasih atas bantuan dan dukungannya.'
            setting.default_sig_width = 165
            setting.default_sig_offset_x = 0
            setting.default_sig_offset_y = 0
            setting.default_sign_block_offset_x = 0
            setting.default_sign_block_offset_y = 0
            setting.default_tembusan_label = 'Tembusan  :'
            setting.default_tembusan_width = 420
            setting.default_tembusan_offset_x = 0
            setting.default_tembusan_offset_y = 0
            setting.default_template_signature = ''
            setting.default_head_signature_type = 'official'
            setting.has_custom_template = False

        setting.save()
        messages.success(request, 'Pengaturan pola nomor & default Nota Dinas berhasil disimpan!')
    return redirect('nodin_list')


@login_required
def nodin_api_save_template(request):
    """API JSON untuk menyimpan perubahan template NODIN terakhir secara otomatis / manual."""
    if not _can_manage_nodin(request.user):
        return JsonResponse({'error': 'Forbidden'}, status=403)
    if request.method != 'POST':
        return JsonResponse({'error': 'Method not allowed'}, status=405)

    nodin_id = (request.POST.get('nodin_id') or '').strip()
    existing = NotaDinas.objects.filter(pk=nodin_id).first() if nodin_id else None
    payload = _parse_nodin_payload(request, existing=existing)
    setting = _save_last_nodin_template(
        payload,
        clear_custom_kop=(request.POST.get('clear_custom_kop_logo') == '1'),
    )
    return JsonResponse({
        'status': 'ok',
        'default_letter_place': setting.default_letter_place,
        'updated_at': timezone.localtime(setting.updated_at).strftime('%H:%M:%S'),
    })


@login_required
def nodin_api_next_number(request):
    """API JSON untuk menghitung nomor NODIN otomatis berdasarkan tanggal surat dan/atau pola nomor."""
    if not _can_access_nodin(request.user):
        return JsonResponse({'error': 'Forbidden'}, status=403)
    letter_date = parse_date_safe(request.GET.get('date'), default=timezone.localdate())
    custom_pattern = (request.GET.get('pattern') or '').strip()
    nomor, seq, used_pattern = generate_next_nodin_number(
        letter_date=letter_date,
        custom_pattern=custom_pattern or None,
    )
    return JsonResponse({
        'nomor_surat': nomor,
        'sequence_number': seq,
        'pattern': used_pattern,
        'date': letter_date.strftime('%Y-%m-%d'),
    })


@login_required
def nodin_api_source_data(request):
    """API JSON untuk mengambil daftar data dari menu operasional SADEWA ke editor NODIN."""
    if not _can_access_nodin(request.user):
        return JsonResponse({'error': 'Forbidden'}, status=403)
    source_key = (request.GET.get('source') or '').strip()
    search = request.GET.get('search', '')
    status_filter = request.GET.get('status', '')
    date_from = request.GET.get('date_from', '')
    date_to = request.GET.get('date_to', '')

    data = fetch_nodin_source_data(
        source_key=source_key,
        search=search,
        status_filter=status_filter,
        date_from=date_from,
        date_to=date_to,
    )
    if data is None:
        return JsonResponse({'error': 'Sumber data tidak dikenali.'}, status=400)
    return JsonResponse(data)
