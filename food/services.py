from django.db.models import Prefetch

from .models import FoodQCCategory, FoodQCItem, FoodQCSetting


DEFAULT_QC_CATEGORIES = [
    {
        'name': 'SENSORY & ORGANOLEPTIK',
        'items': [
            ('Warna', 'Warna cerah alami, tidak kusam, tidak gosong.', 'item_1_1'),
            ('Tata saji / Presentasi', 'Rapi, menarik, tidak berantakan.', 'item_1_2'),
            ('Aroma (Bau)', 'Harum khas masakan, tidak langu.', 'item_1_3'),
            ('Cita rasa (rasa)', 'Seimbang (asin, manis, gurih pas).', 'item_1_4'),
            ('Tekstur (Konsistensi)', 'Matang sempurna, tekstur pas.', 'item_1_5'),
        ],
    },
    {
        'name': 'FISIK & HIGIENE',
        'items': [
            ('Kebersihan produk', 'Bebas dari benda asing.', 'item_2_1'),
            ('Suhu Produk', 'Makanan hangat, disajikan kondisi hangat.', 'item_2_2'),
            ('Porsi / Berat', 'Akurasi porsi, berat atau volume sesuai kebutuhan.', 'item_2_3'),
        ],
    },
    {
        'name': 'PENGEMASAN',
        'items': [
            ('Wadah (Kemasan Primer)', 'Bersih, utuh, tidak rusak, food-grade.', 'item_3_1'),
            ('Penutupan (Segel / Tutup)', 'Tertutup rapat, kedap udara, tidak bocor/tumpah.', 'item_3_2'),
            ('Pelabelan Informasi', 'Lengkap (nama produk, tgl produksi, expired date).', 'item_3_3'),
        ],
    },
]


def to_roman(number):
    """Konversi bilangan bulat positif menjadi angka Romawi (I, II, III, IV, ...)."""
    try:
        n = int(number)
    except (TypeError, ValueError):
        return str(number)
    if n <= 0:
        return str(n)

    numerals = [
        (1000, 'M'), (900, 'CM'), (500, 'D'), (400, 'CD'),
        (100, 'C'), (90, 'XC'), (50, 'L'), (40, 'XL'),
        (10, 'X'), (9, 'IX'), (5, 'V'), (4, 'IV'), (1, 'I'),
    ]
    parts = []
    for val, sym in numerals:
        while n >= val:
            parts.append(sym)
            n -= val
    return ''.join(parts)


def ensure_default_qc_items():
    """
    Pastikan kategori dan poin inspeksi standar QC Permakanan terisi satu kali saja.
    Jika Admin mengubah atau menghapus seluruh data, master bawaan tidak dibuat ulang otomatis.
    """
    setting = FoodQCSetting.get_settings()
    if setting.qc_items_initialized:
        return

    if not FoodQCCategory.objects.exists():
        for cat_idx, cat_def in enumerate(DEFAULT_QC_CATEGORIES, start=1):
            category = FoodQCCategory.objects.create(
                name=cat_def['name'],
                order=cat_idx * 10,
                is_active=True,
            )
            for item_idx, (item_name, target, legacy_field) in enumerate(cat_def['items'], start=1):
                FoodQCItem.objects.create(
                    category=category,
                    name=item_name,
                    target=target,
                    order=item_idx * 10,
                    is_active=True,
                    legacy_field=legacy_field,
                )

    setting.qc_items_initialized = True
    setting.save(update_fields=['qc_items_initialized', 'updated_at'])


def get_active_qc_categories():
    """Mengambil kategori aktif beserta poin inspeksi aktif terurut."""
    ensure_default_qc_items()
    return FoodQCCategory.objects.filter(is_active=True).prefetch_related(
        Prefetch(
            'items',
            queryset=FoodQCItem.objects.filter(is_active=True).order_by('order', 'id'),
            to_attr='active_items',
        )
    ).order_by('order', 'id')


def build_structured_qc_items(inspection=None):
    """
    Membentuk struktur kategori & poin inspeksi QC secara dinamis dari database,
    sekaligus mengisi status ('L'/'G') & catatan dari qc_items_data atau field legacy.
    """
    categories = get_active_qc_categories()
    saved_data = inspection.qc_items_data if (inspection and isinstance(inspection.qc_items_data, dict)) else {}

    structured = []
    for cat_idx, cat in enumerate(categories, start=1):
        cat_items = []
        active_items = getattr(cat, 'active_items', None)
        if active_items is None:
            active_items = list(cat.items.filter(is_active=True).order_by('order', 'id'))

        for item_idx, item in enumerate(active_items, start=1):
            status_val = 'L'
            notes_val = ''

            entry = saved_data.get(str(item.id))
            if isinstance(entry, dict):
                status_val = entry.get('status') or 'L'
                notes_val = entry.get('notes') or ''
            elif inspection and item.legacy_field and hasattr(inspection, f'{item.legacy_field}_status'):
                status_val = getattr(inspection, f'{item.legacy_field}_status', 'L') or 'L'
                notes_val = getattr(inspection, f'{item.legacy_field}_notes', '') or ''

            if status_val not in ('L', 'G'):
                status_val = 'L'

            cat_items.append({
                'id': item.id,
                'category_id': cat.id,
                'no': f'{cat_idx}.{item_idx}',
                'name': item.name,
                'target': item.target,
                'order': item.order,
                'status': status_val,
                'notes': notes_val,
                'field': item.legacy_field or f'qc_item_{item.id}',
                'legacy_field': item.legacy_field,
            })

        structured.append({
            'id': cat.id,
            'category_num': to_roman(cat_idx),
            'category_name': cat.name,
            'order': cat.order,
            'items': cat_items,
        })

    return structured


def apply_qc_checklist_post(inspection_obj, post_data):
    """
    Menyimpan hasil checklist inspeksi QC dari POST form dinamis (qc_item_<id>_status/_notes)
    maupun payload legacy (item_1_1_status/_notes) agar 100% kompatibel.
    """
    ensure_default_qc_items()
    qc_items_data = dict(inspection_obj.qc_items_data or {}) if isinstance(inspection_obj.qc_items_data, dict) else {}

    active_items = FoodQCItem.objects.filter(
        is_active=True,
        category__is_active=True,
    ).select_related('category').order_by('category__order', 'category__id', 'order', 'id')

    for item in active_items:
        dyn_status_key = f'qc_item_{item.id}_status'
        dyn_notes_key = f'qc_item_{item.id}_notes'
        leg_status_key = f'{item.legacy_field}_status' if item.legacy_field else ''
        leg_notes_key = f'{item.legacy_field}_notes' if item.legacy_field else ''

        if dyn_status_key in post_data or dyn_notes_key in post_data:
            raw_status = post_data.get(dyn_status_key, 'L')
            raw_notes = post_data.get(dyn_notes_key, '')
        elif leg_status_key and (leg_status_key in post_data or leg_notes_key in post_data):
            raw_status = post_data.get(leg_status_key, 'L')
            raw_notes = post_data.get(leg_notes_key, '')
        else:
            raw_status = 'L'
            raw_notes = ''

        status_val = 'G' if raw_status == 'G' else 'L'
        notes_val = (raw_notes or '').strip()

        qc_items_data[str(item.id)] = {
            'status': status_val,
            'notes': notes_val,
        }

        if item.legacy_field and hasattr(inspection_obj, f'{item.legacy_field}_status'):
            setattr(inspection_obj, f'{item.legacy_field}_status', status_val)
            setattr(inspection_obj, f'{item.legacy_field}_notes', notes_val)

    inspection_obj.qc_items_data = qc_items_data
