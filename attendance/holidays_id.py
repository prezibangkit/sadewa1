"""
Kalender Hari Libur Nasional Indonesia (Tanggal Merah) & Nama Hari/Bulan Indonesia.
Mendukung:
1. Hari Libur Nasional Tetap (otomatis berlaku untuk seluruh tahun)
2. Hari Libur Nasional Bergerak (SKB 3 Menteri Indonesia 2024–2030)
3. Perhitungan algoritmik Paskah/Wafat/Kenaikan Yesus Kristus & kalender Hijriah
   sebagai fallback otomatis untuk tahun di luar tabel eksplisit (2031+).
4. Penggabungan dengan data kustom DutyHoliday dari database (Admin dapat menambah/ubah/nonaktifkan).
"""

import calendar
import datetime

INDONESIAN_MONTHS = {
    1: 'Januari',
    2: 'Februari',
    3: 'Maret',
    4: 'April',
    5: 'Mei',
    6: 'Juni',
    7: 'Juli',
    8: 'Agustus',
    9: 'September',
    10: 'Oktober',
    11: 'November',
    12: 'Desember',
}

INDONESIAN_MONTHS_SHORT = {
    1: 'Jan',
    2: 'Feb',
    3: 'Mar',
    4: 'Apr',
    5: 'Mei',
    6: 'Jun',
    7: 'Jul',
    8: 'Agu',
    9: 'Sep',
    10: 'Okt',
    11: 'Nov',
    12: 'Des',
}

INDONESIAN_DAYS = {
    0: 'Senin',
    1: 'Selasa',
    2: 'Rabu',
    3: 'Kamis',
    4: 'Jumat',
    5: 'Sabtu',
    6: 'Minggu',
}

# Hari Libur Nasional Tetap Indonesia (berlaku otomatis setiap tahun)
FIXED_NATIONAL_HOLIDAYS = {
    (1, 1): 'Tahun Baru Masehi',
    (5, 1): 'Hari Buruh Internasional',
    (6, 1): 'Hari Lahir Pancasila',
    (8, 17): 'Hari Kemerdekaan RI',
    (12, 25): 'Hari Raya Natal',
}

# Hari Libur Nasional Bergerak Indonesia (2024 - 2030)
MOVING_NATIONAL_HOLIDAYS = {
    2024: {
        (2, 8): 'Isra Mikraj Nabi Muhammad SAW',
        (2, 10): 'Tahun Baru Imlek 2575 Kongzili',
        (3, 11): 'Hari Suci Nyepi (Tahun Baru Saka 1946)',
        (3, 29): 'Wafat Yesus Kristus',
        (3, 31): 'Kebangkitan Yesus Kristus (Paskah)',
        (4, 10): 'Hari Raya Idul Fitri 1445 H',
        (4, 11): 'Hari Raya Idul Fitri 1445 H',
        (5, 9): 'Kenaikan Yesus Kristus',
        (5, 23): 'Hari Raya Waisak 2568 BE',
        (6, 17): 'Hari Raya Idul Adha 1445 H',
        (7, 7): 'Tahun Baru Islam 1446 H',
        (9, 16): 'Maulid Nabi Muhammad SAW',
    },
    2025: {
        (1, 27): 'Isra Mikraj Nabi Muhammad SAW',
        (1, 29): 'Tahun Baru Imlek 2576 Kongzili',
        (3, 29): 'Hari Suci Nyepi (Tahun Baru Saka 1947)',
        (3, 31): 'Hari Raya Idul Fitri 1446 H',
        (4, 1): 'Hari Raya Idul Fitri 1446 H',
        (4, 18): 'Wafat Yesus Kristus',
        (4, 20): 'Kebangkitan Yesus Kristus (Paskah)',
        (5, 12): 'Hari Raya Waisak 2569 BE',
        (5, 29): 'Kenaikan Yesus Kristus',
        (6, 6): 'Hari Raya Idul Adha 1446 H',
        (6, 27): 'Tahun Baru Islam 1447 H',
        (9, 5): 'Maulid Nabi Muhammad SAW',
    },
    2026: {
        (1, 16): 'Isra Mikraj Nabi Muhammad SAW',
        (2, 17): 'Tahun Baru Imlek 2577 Kongzili',
        (3, 19): 'Hari Suci Nyepi (Tahun Baru Saka 1948)',
        (3, 21): 'Hari Raya Idul Fitri 1447 H',
        (3, 22): 'Hari Raya Idul Fitri 1447 H',
        (4, 3): 'Wafat Yesus Kristus',
        (4, 5): 'Kebangkitan Yesus Kristus (Paskah)',
        (5, 14): 'Kenaikan Yesus Kristus',
        (5, 27): 'Hari Raya Idul Adha 1447 H',
        (5, 31): 'Hari Raya Waisak 2570 BE',
        (6, 16): 'Tahun Baru Islam 1448 H',
        (8, 25): 'Maulid Nabi Muhammad SAW',
    },
    2027: {
        (1, 5): 'Isra Mikraj Nabi Muhammad SAW',
        (2, 6): 'Tahun Baru Imlek 2578 Kongzili',
        (3, 9): 'Hari Suci Nyepi (Tahun Baru Saka 1949)',
        (3, 10): 'Hari Raya Idul Fitri 1448 H',
        (3, 11): 'Hari Raya Idul Fitri 1448 H',
        (3, 26): 'Wafat Yesus Kristus',
        (3, 28): 'Kebangkitan Yesus Kristus (Paskah)',
        (5, 6): 'Kenaikan Yesus Kristus',
        (5, 17): 'Hari Raya Idul Adha 1448 H',
        (5, 20): 'Hari Raya Waisak 2571 BE',
        (6, 6): 'Tahun Baru Islam 1449 H',
        (8, 15): 'Maulid Nabi Muhammad SAW',
        (12, 26): 'Isra Mikraj Nabi Muhammad SAW (1449 H)',
    },
    2028: {
        (1, 26): 'Tahun Baru Imlek 2579 Kongzili',
        (2, 27): 'Hari Raya Idul Fitri 1449 H',
        (2, 28): 'Hari Raya Idul Fitri 1449 H',
        (3, 27): 'Hari Suci Nyepi (Tahun Baru Saka 1950)',
        (4, 14): 'Wafat Yesus Kristus',
        (4, 16): 'Kebangkitan Yesus Kristus (Paskah)',
        (5, 5): 'Hari Raya Idul Adha 1449 H',
        (5, 9): 'Hari Raya Waisak 2572 BE',
        (5, 25): 'Kenaikan Yesus Kristus',
        (5, 25): 'Tahun Baru Islam 1450 H & Kenaikan Yesus Kristus',
        (8, 3): 'Maulid Nabi Muhammad SAW',
        (12, 14): 'Isra Mikraj Nabi Muhammad SAW',
    },
    2029: {
        (2, 13): 'Tahun Baru Imlek 2580 Kongzili',
        (2, 15): 'Hari Raya Idul Fitri 1450 H',
        (2, 16): 'Hari Raya Idul Fitri 1450 H',
        (3, 16): 'Hari Suci Nyepi (Tahun Baru Saka 1951)',
        (3, 30): 'Wafat Yesus Kristus',
        (4, 1): 'Kebangkitan Yesus Kristus (Paskah)',
        (4, 24): 'Hari Raya Idul Adha 1450 H',
        (5, 10): 'Kenaikan Yesus Kristus',
        (5, 14): 'Tahun Baru Islam 1451 H',
        (5, 27): 'Hari Raya Waisak 2573 BE',
        (7, 24): 'Maulid Nabi Muhammad SAW',
        (12, 4): 'Isra Mikraj Nabi Muhammad SAW',
    },
    2030: {
        (2, 3): 'Tahun Baru Imlek 2581 Kongzili',
        (2, 4): 'Hari Raya Idul Fitri 1451 H',
        (2, 5): 'Hari Raya Idul Fitri 1451 H',
        (3, 5): 'Hari Suci Nyepi (Tahun Baru Saka 1952)',
        (4, 13): 'Hari Raya Idul Adha 1451 H',
        (4, 19): 'Wafat Yesus Kristus',
        (4, 21): 'Kebangkitan Yesus Kristus (Paskah)',
        (5, 4): 'Tahun Baru Islam 1452 H',
        (5, 17): 'Hari Raya Waisak 2574 BE',
        (5, 30): 'Kenaikan Yesus Kristus',
        (7, 13): 'Maulid Nabi Muhammad SAW',
        (11, 23): 'Isra Mikraj Nabi Muhammad SAW',
    },
}


def _gregorian_easter(year):
    """Menghitung tanggal Paskah Gregorian (algoritma Meeus/Jones/Butcher)."""
    a = year % 19
    b = year // 100
    c = year % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return datetime.date(year, month, day)


def _islamic_to_gregorian(hy, hm, hd):
    """Konversi aproksimasi kalender Hijriah tabular ke Gregorian (fallback untuk tahun > 2030)."""
    jd = (
        int((11 * hy + 3) / 30)
        + 354 * hy
        + 30 * hm
        - int((hm - 1) / 2)
        + hd
        + 1948440
        - 385
    )
    # Konversi Julian Day ke Gregorian
    l = jd + 68569
    n = (4 * l) // 146097
    l = l - (146097 * n + 3) // 4
    i = (4000 * (l + 1)) // 1461001
    l = l - (1461 * i) // 4 + 31
    j = (80 * l) // 2447
    d = l - (2447 * j) // 80
    l = j // 11
    m = j + 2 - 12 * l
    y = 100 * (n - 49) + i + l
    return datetime.date(y, m, d)


def get_builtin_holidays_for_year(year):
    """
    Mengembalikan dict {datetime.date: {'name': str, 'category': 'nasional', 'source': 'auto'}}
    untuk satu tahun penuh kalender Indonesia.
    """
    result = {}

    # 1. Fixed national holidays
    for (m, d), name in FIXED_NATIONAL_HOLIDAYS.items():
        dt = datetime.date(year, m, d)
        result[dt] = {'name': name, 'category': 'nasional', 'source': 'auto'}

    # 2. Moving national holidays
    if year in MOVING_NATIONAL_HOLIDAYS:
        for (m, d), name in MOVING_NATIONAL_HOLIDAYS[year].items():
            dt = datetime.date(year, m, d)
            if dt in result and name not in result[dt]['name']:
                result[dt]['name'] = f"{result[dt]['name']} & {name}"
            else:
                result[dt] = {'name': name, 'category': 'nasional', 'source': 'auto'}
    else:
        # Algorithmic fallback untuk tahun selain 2024-2030 (Paskah & Hari Besar Islam)
        try:
            easter = _gregorian_easter(year)
            good_friday = easter - datetime.timedelta(days=2)
            ascension = easter + datetime.timedelta(days=39)
            for dt, name in (
                (good_friday, 'Wafat Yesus Kristus'),
                (easter, 'Kebangkitan Yesus Kristus (Paskah)'),
                (ascension, 'Kenaikan Yesus Kristus'),
            ):
                if dt.year == year:
                    result.setdefault(dt, {'name': name, 'category': 'nasional', 'source': 'auto'})

            # Perkiraan tahun Hijriah yang bersinggungan dengan tahun Masehi ini
            approx_hy = int((year - 622) * 33 / 32)
            hijri_events = [
                (1, 1, 'Tahun Baru Islam'),
                (3, 12, 'Maulid Nabi Muhammad SAW'),
                (7, 27, 'Isra Mikraj Nabi Muhammad SAW'),
                (10, 1, 'Hari Raya Idul Fitri'),
                (10, 2, 'Hari Raya Idul Fitri'),
                (12, 10, 'Hari Raya Idul Adha'),
            ]
            for hy in (approx_hy - 1, approx_hy, approx_hy + 1):
                for hm, hd, label in hijri_events:
                    try:
                        dt = _islamic_to_gregorian(hy, hm, hd)
                        if dt.year == year:
                            full_label = f"{label} {hy} H"
                            if dt in result and label not in result[dt]['name']:
                                result[dt]['name'] = f"{result[dt]['name']} & {full_label}"
                            else:
                                result[dt] = {'name': full_label, 'category': 'nasional', 'source': 'auto'}
                    except Exception:
                        continue
        except Exception:
            pass

    return result


def get_holidays_for_month(year, month):
    """
    Mengembalikan dict {datetime.date: {'name': str, 'category': str, 'source': 'auto'|'custom', 'id': int|None, 'is_active': bool}}
    untuk bulan & tahun tertentu, menggabungkan libur nasional otomatis dan data DutyHoliday di DB.
    """
    from .models import DutyHoliday

    year_holidays = get_builtin_holidays_for_year(year)
    month_holidays = {}
    for dt, info in year_holidays.items():
        if dt.month == month:
            month_holidays[dt] = {
                'name': info['name'],
                'category': info['category'],
                'source': 'auto',
                'id': None,
                'is_active': True,
            }

    # Gabungkan dengan kustomisasi Admin di DB
    _, last_day = calendar.monthrange(year, month)
    start_dt = datetime.date(year, month, 1)
    end_dt = datetime.date(year, month, last_day)
    custom_qs = DutyHoliday.objects.filter(holiday_date__gte=start_dt, holiday_date__lte=end_dt)
    for h in custom_qs:
        if not h.is_active:
            month_holidays.pop(h.holiday_date, None)
        else:
            month_holidays[h.holiday_date] = {
                'name': h.name,
                'category': h.category,
                'source': 'custom',
                'id': h.id,
                'is_active': True,
            }

    return dict(sorted(month_holidays.items()))


def get_day_name_id(dt):
    return INDONESIAN_DAYS.get(dt.weekday(), '')


def get_month_name_id(month):
    return INDONESIAN_MONTHS.get(int(month), '')


def get_month_short_id(month):
    return INDONESIAN_MONTHS_SHORT.get(int(month), '')
