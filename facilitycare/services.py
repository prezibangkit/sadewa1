import re
from datetime import timedelta
from django.utils import timezone
from .models import (
    FacilityMaintenanceReport,
    FacilityCareActivityItem,
    FacilityCareSetting,
)


DEFAULT_FACILITY_ACTIVITIES = {
    FacilityMaintenanceReport.CATEGORY_AC: [
        {
            'legacy_key': 'routine',
            'title': 'Perawatan Rutin AC (Maintenance Berkala)',
            'badge_text': 'Otomatis Jadwal Berkala',
            'activity_type': FacilityCareActivityItem.TYPE_ROUTINE,
            'placeholder': '',
            'sub_checklist_items': [
                {'key': 'bersihkan_filter_evaporator', 'label': 'Bersihkan filter & evaporator'},
                {'key': 'cek_freon', 'label': 'Cek freon / tekanan refrigeran'},
                {'key': 'saluran_drain', 'label': 'Saluran drain / pembuangan air'},
                {'key': 'kelistrikan', 'label': 'Kelistrikan & koneksi kabel'},
                {'key': 'kebisingan', 'label': 'Tingkat kebisingan & getaran'},
            ],
            'default_checked': True,
            'order': 1,
        },
        {
            'legacy_key': 'repair',
            'title': 'Perbaikan / Penggantian Sparepart / Pengisian Freon',
            'badge_text': '',
            'activity_type': FacilityCareActivityItem.TYPE_DETAIL_TEXTAREA,
            'placeholder': 'Tuliskan rincian suku cadang yang diganti (misal: ganti kapasitor 35uF), penambahan freon R32 (psi), atau perbaikan modul...',
            'sub_checklist_items': [],
            'default_checked': False,
            'order': 2,
        },
        {
            'legacy_key': 'uninstall',
            'title': 'Melepas Unit Lama (Bongkar Unit Rusak / Afkir)',
            'badge_text': '',
            'activity_type': FacilityCareActivityItem.TYPE_DETAIL_TEXTAREA,
            'placeholder': 'Tuliskan alasan pelepasan, merk, tipe unit lama yang dibongkar, dan kondisi unit saat ini...',
            'sub_checklist_items': [],
            'default_checked': False,
            'order': 3,
        },
        {
            'legacy_key': 'install',
            'title': 'Pemasangan Unit Baru',
            'badge_text': '',
            'activity_type': FacilityCareActivityItem.TYPE_DETAIL_TEXTAREA,
            'placeholder': 'Tuliskan merk, kapasitas PK (misal: 1 PK Inverter), nomor seri, serta hasil pengetesan awal unit baru...',
            'sub_checklist_items': [],
            'default_checked': False,
            'order': 4,
        },
    ],
    FacilityMaintenanceReport.CATEGORY_POMPA: [
        {
            'legacy_key': 'routine',
            'title': 'Perawatan Rutin Pompa Air (Maintenance Berkala)',
            'badge_text': 'Otomatis Jadwal Berkala',
            'activity_type': FacilityCareActivityItem.TYPE_ROUTINE,
            'placeholder': '',
            'sub_checklist_items': [
                {'key': 'strainer_filter', 'label': 'Pembersihan strainer/filter saringan & impeller'},
                {'key': 'tekanan_air', 'label': 'Cek tekanan air & pressure switch'},
                {'key': 'saluran_valve', 'label': 'Pemeriksaan pemipaan & cek kebocoran'},
                {'key': 'kelistrikan_panel', 'label': 'Kelistrikan, panel kontrol & otomatis'},
                {'key': 'bearing_pelumasan', 'label': 'Pengecekan bearing, getaran & pelumasan'},
            ],
            'default_checked': True,
            'order': 1,
        },
        {
            'legacy_key': 'repair',
            'title': 'Perbaikan / Penggantian Sparepart Pompa Air',
            'badge_text': '',
            'activity_type': FacilityCareActivityItem.TYPE_DETAIL_TEXTAREA,
            'placeholder': 'Tuliskan sparepart yang diganti (misal: seal mekanik, pressure switch, kapasitor pompa, bearing baru), atau perbaikan kelistrikan...',
            'sub_checklist_items': [],
            'default_checked': False,
            'order': 2,
        },
        {
            'legacy_key': 'uninstall',
            'title': 'Melepas Unit Pompa Lama (Bongkar Unit Rusak)',
            'badge_text': '',
            'activity_type': FacilityCareActivityItem.TYPE_DETAIL_TEXTAREA,
            'placeholder': 'Tuliskan merk, daya watt/HP unit lama yang dibongkar, serta penyebab pembongkaran...',
            'sub_checklist_items': [],
            'default_checked': False,
            'order': 3,
        },
        {
            'legacy_key': 'install',
            'title': 'Pemasangan Unit Pompa Baru',
            'badge_text': '',
            'activity_type': FacilityCareActivityItem.TYPE_DETAIL_TEXTAREA,
            'placeholder': 'Tuliskan merk pompa baru, tipe, daya, debit aliran air, serta hasil uji coba semburan air...',
            'sub_checklist_items': [],
            'default_checked': False,
            'order': 4,
        },
    ],
    FacilityMaintenanceReport.CATEGORY_LISTRIK: [
        {
            'legacy_key': 'routine',
            'title': 'Perawatan Rutin Kelistrikan (Maintenance Berkala)',
            'badge_text': 'Otomatis Jadwal Berkala',
            'activity_type': FacilityCareActivityItem.TYPE_ROUTINE,
            'placeholder': '',
            'sub_checklist_items': [
                {'key': 'panel_mcb', 'label': 'Cek panel MCB & baut terminal kabel'},
                {'key': 'tegangan_beban', 'label': 'Cek tegangan (Volt) & beban fase'},
                {'key': 'grounding', 'label': 'Cek grounding & sistem pentanahan'},
                {'key': 'lampu_saklar_stopkontak', 'label': 'Cek lampu, saklar & stop kontak'},
                {'key': 'pembersihan_panel', 'label': 'Pembersihan debu & box panel'},
            ],
            'default_checked': True,
            'order': 1,
        },
        {
            'legacy_key': 'repair',
            'title': 'Perbaikan / Penggantian Sparepart Kelistrikan',
            'badge_text': '',
            'activity_type': FacilityCareActivityItem.TYPE_DETAIL_TEXTAREA,
            'placeholder': 'Tuliskan komponen yang diganti (misal: ganti MCB Schneider 16A, ganti saklar ganda, perbaikan kabel korsleting, ganti fitting & lampu LED)...',
            'sub_checklist_items': [],
            'default_checked': False,
            'order': 2,
        },
        {
            'legacy_key': 'uninstall',
            'title': 'Melepas Unit / Komponen Lama (Bongkar Komponen Rusak)',
            'badge_text': '',
            'activity_type': FacilityCareActivityItem.TYPE_DETAIL_TEXTAREA,
            'placeholder': 'Tuliskan komponen instalasi yang dilepas/dibongkar dari panel atau kamar asrama...',
            'sub_checklist_items': [],
            'default_checked': False,
            'order': 3,
        },
        {
            'legacy_key': 'install',
            'title': 'Pemasangan Unit / Komponen Baru',
            'badge_text': '',
            'activity_type': FacilityCareActivityItem.TYPE_DETAIL_TEXTAREA,
            'placeholder': 'Tuliskan rincian jalur baru, merk MCB/saklar baru, tipe lampu, dan hasil uji beban...',
            'sub_checklist_items': [],
            'default_checked': False,
            'order': 4,
        },
    ],
}


def ensure_default_facility_activities(category=None):
    """
    Menginisialisasi kegiatan bawaan per kategori (AC, Pompa Air, Listrik) satu kali.
    Jika Admin telah mengubah atau menghapus kegiatan pada suatu kategori,
    perubahan tersebut dihormati dan tidak dibuat ulang secara otomatis.
    """
    setting = FacilityCareSetting.get_setting()
    init_map = dict(setting.initialized_categories) if isinstance(setting.initialized_categories, dict) else {}
    cats = [category] if category else list(DEFAULT_FACILITY_ACTIVITIES.keys())

    changed = False
    for cat in cats:
        if cat not in DEFAULT_FACILITY_ACTIVITIES:
            continue
        if not init_map.get(cat):
            if not FacilityCareActivityItem.objects.filter(category=cat).exists():
                FacilityCareActivityItem.objects.bulk_create([
                    FacilityCareActivityItem(category=cat, is_active=True, **item_data)
                    for item_data in DEFAULT_FACILITY_ACTIVITIES[cat]
                ])
            init_map[cat] = True
            changed = True

    if changed:
        setting.initialized_categories = init_map
        setting.save(update_fields=['initialized_categories', 'updated_at'])


def get_active_facility_activities(category):
    ensure_default_facility_activities(category)
    return list(
        FacilityCareActivityItem.objects.filter(category=category, is_active=True)
        .order_by('order', 'id')
    )


def parse_sub_checklist_lines(raw_text):
    """Mengubah teks per-baris menjadi daftar objek {key, label} untuk sub-checklist Perawatan Rutin."""
    if not raw_text:
        return []
    if isinstance(raw_text, list):
        result = []
        for entry in raw_text:
            if isinstance(entry, dict) and entry.get('label'):
                lbl = str(entry['label']).strip()
                k = str(entry.get('key') or '').strip() or re.sub(r'[^a-z0-9]+', '_', lbl.lower()).strip('_')
                if lbl and k:
                    result.append({'key': k[:80], 'label': lbl[:200]})
            elif isinstance(entry, str) and entry.strip():
                lbl = entry.strip()
                k = re.sub(r'[^a-z0-9]+', '_', lbl.lower()).strip('_')
                if k:
                    result.append({'key': k[:80], 'label': lbl[:200]})
        return result

    lines = [ln.strip() for ln in str(raw_text).splitlines() if ln.strip()]
    items = []
    seen = set()
    for idx, lbl in enumerate(lines, 1):
        base_k = re.sub(r'[^a-z0-9]+', '_', lbl.lower()).strip('_') or f"item_{idx}"
        k = base_k[:80]
        c = 1
        while k in seen:
            k = f"{base_k[:70]}_{c}"
            c += 1
        seen.add(k)
        items.append({'key': k, 'label': lbl[:200]})
    return items


def format_sub_checklist_lines(sub_items):
    if not isinstance(sub_items, list):
        return ''
    lines = []
    for entry in sub_items:
        if isinstance(entry, dict) and entry.get('label'):
            lines.append(str(entry['label']).strip())
        elif isinstance(entry, str) and entry.strip():
            lines.append(entry.strip())
    return '\n'.join(lines)


def get_default_next_date_str(category, base_date=None):
    if base_date is None:
        base_date = timezone.localdate()
    days = 30 if category == FacilityMaintenanceReport.CATEGORY_POMPA else 90
    return (base_date + timedelta(days=days)).strftime('%Y-%m-%d')


def get_activity_state_for_form(report, item, base_date=None):
    """
    Mengambil state isian untuk 1 item kegiatan pada form (saat GET):
    - Jika report belum ada, gunakan nilai bawaan item (mis. default_checked=True untuk item Rutin).
    - Jika report sudah ada, baca dari report.activities_data[str(item.id)] atau fallback ke field legacy.
    """
    if base_date is None:
        base_date = timezone.localdate()
    default_next_str = get_default_next_date_str(item.category, base_date=base_date)
    sub_items = list(item.sub_checklist_items or [])
    sub_labels_text = format_sub_checklist_lines(sub_items)

    if not report:
        default_subs = [s['key'] for s in sub_items] if (item.activity_type == FacilityCareActivityItem.TYPE_ROUTINE and item.default_checked) else []
        return {
            'item': item,
            'checked': bool(item.default_checked),
            'detail': '',
            'sub_checklist': default_subs,
            'next_date_str': default_next_str,
            'sub_items': sub_items,
            'sub_labels_text': sub_labels_text,
        }

    act_data = report.activities_data if isinstance(report.activities_data, dict) else {}
    entry = act_data.get(str(item.id))

    if isinstance(entry, dict):
        checked = bool(entry.get('checked', False))
        detail = str(entry.get('detail', '') or '')
        sub_list = list(entry.get('sub_checklist') or [])
        next_d = str(entry.get('next_date') or '') or (
            report.next_maintenance_date.strftime('%Y-%m-%d')
            if (item.legacy_key == 'routine' and report.next_maintenance_date)
            else default_next_str
        )
    elif item.legacy_key == 'routine':
        checked = bool(report.is_routine_maintenance)
        detail = ''
        sub_list = list(report.routine_checklist or [])
        next_d = report.next_maintenance_date.strftime('%Y-%m-%d') if report.next_maintenance_date else default_next_str
    elif item.legacy_key == 'repair':
        checked = bool(report.is_repair_replace)
        detail = report.repair_detail or ''
        sub_list = []
        next_d = default_next_str
    elif item.legacy_key == 'uninstall':
        checked = bool(report.is_uninstall)
        detail = report.uninstall_detail or ''
        sub_list = []
        next_d = default_next_str
    elif item.legacy_key == 'install':
        checked = bool(report.is_install)
        detail = report.install_detail or ''
        sub_list = []
        next_d = default_next_str
    else:
        checked = False
        detail = ''
        sub_list = []
        next_d = default_next_str

    return {
        'item': item,
        'checked': checked,
        'detail': detail,
        'sub_checklist': sub_list,
        'next_date_str': next_d,
        'sub_items': sub_items,
        'sub_labels_text': sub_labels_text,
    }


def get_category_form_activities(category, report=None, base_date=None):
    items = get_active_facility_activities(category)
    return [
        {'index': idx, **get_activity_state_for_form(report, item, base_date=base_date)}
        for idx, item in enumerate(items, 1)
    ]


def get_report_activity_rows(report):
    """
    Menghasilkan daftar baris kegiatan untuk PDF & tampilan ringkasan berdasarkan item aktif kategori terkait.
    """
    items = get_active_facility_activities(report.category)
    act_data = report.activities_data if isinstance(report.activities_data, dict) else {}
    rows = []

    for idx, item in enumerate(items, 1):
        entry = act_data.get(str(item.id)) if isinstance(act_data.get(str(item.id)), dict) else None
        if entry is not None:
            checked = bool(entry.get('checked', False))
            detail = str(entry.get('detail', '') or '')
            sub_list = list(entry.get('sub_checklist') or [])
            next_date = entry.get('next_date') or (report.next_maintenance_date if item.legacy_key == 'routine' else None)
        elif item.legacy_key == 'routine':
            checked = bool(report.is_routine_maintenance)
            detail = ''
            sub_list = list(report.routine_checklist or [])
            next_date = report.next_maintenance_date
        elif item.legacy_key == 'repair':
            checked = bool(report.is_repair_replace)
            detail = report.repair_detail or ''
            sub_list = []
            next_date = None
        elif item.legacy_key == 'uninstall':
            checked = bool(report.is_uninstall)
            detail = report.uninstall_detail or ''
            sub_list = []
            next_date = None
        elif item.legacy_key == 'install':
            checked = bool(report.is_install)
            detail = report.install_detail or ''
            sub_list = []
            next_date = None
        else:
            checked = False
            detail = ''
            sub_list = []
            next_date = None

        sub_label_map = {
            s['key']: s['label']
            for s in (item.sub_checklist_items or [])
            if isinstance(s, dict) and s.get('key')
        }
        rows.append({
            'index': idx,
            'item': item,
            'checked': checked,
            'detail': detail,
            'sub_checklist': sub_list,
            'sub_label_map': sub_label_map,
            'next_date': next_date,
        })

    return rows


def get_report_activity_badges(report):
    """Menghasilkan daftar badge ringkas kegiatan yang dilaksanakan untuk tabel Riwayat."""
    rows = get_report_activity_rows(report)
    badges = []
    for row in rows:
        if not row['checked']:
            continue
        it = row['item']
        badges.append({
            'title': it.title,
            'activity_type': it.activity_type,
            'legacy_key': it.legacy_key,
        })
    return badges


def regenerate_today_facility_care_pdfs(category=None):
    from .pdf_generator import save_facility_care_pdf_file
    today = timezone.localdate()
    qs = FacilityMaintenanceReport.objects.filter(check_date=today).select_related('officer', 'building')
    if category:
        qs = qs.filter(category=category)
    for rep in qs:
        try:
            save_facility_care_pdf_file(rep)
        except Exception as e:
            print("Gagal regenerate PDF Perawatan Fasilitas:", e)
