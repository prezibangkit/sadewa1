"""
Layanan inti Jadwal Piket Asrama:
- Inisialisasi & pengelolaan skema jadwal bulanan
- Perhitungan offset seimbang & distribusi otomatis jadwal shift ke akun personel
- Integrasi lookup jadwal harian & mingguan untuk menu Presensi Petugas
- Penyusunan konteks matriks bulanan & rekapitulasi beban kerja persis seperti format standar SADEWA
"""

import calendar
import datetime
import math
from collections import deque
from django.db import transaction
from django.utils import timezone

from .models import (
    AttendanceSession,
    DutySchedulePlan,
    DutySchedulePersonnel,
    DutyScheduleEntry,
    SCHEME_PRESETS,
    WORK_SHIFT_CODES,
    default_shift_definitions,
    normalize_allowed_shifts,
)
from .holidays_id import (
    get_holidays_for_month,
    get_day_name_id,
    get_month_name_id,
    get_month_short_id,
)

# Urutan baku kode shift untuk tampilan & kolom Cek
ORDERED_SHIFT_CODES = ['P', 'S', 'M', 'F1', 'F2', 'L']

SHIFT_BADGE_STYLES = {
    'P': {
        'bg': 'bg-sky-100',
        'text': 'text-sky-800',
        'border': 'border-sky-300',
        'solid': 'bg-sky-600 text-white',
        'hex_bg': 'E0F2FE',
        'hex_fg': '075985',
    },
    'S': {
        'bg': 'bg-amber-100',
        'text': 'text-amber-800',
        'border': 'border-amber-300',
        'solid': 'bg-amber-500 text-white',
        'hex_bg': 'FEF3C7',
        'hex_fg': '92400E',
    },
    'M': {
        'bg': 'bg-indigo-100',
        'text': 'text-indigo-800',
        'border': 'border-indigo-300',
        'solid': 'bg-indigo-600 text-white',
        'hex_bg': 'E0E7FF',
        'hex_fg': '3730A3',
    },
    'F1': {
        'bg': 'bg-teal-100',
        'text': 'text-teal-800',
        'border': 'border-teal-300',
        'solid': 'bg-teal-600 text-white',
        'hex_bg': 'CCFBF1',
        'hex_fg': '115E59',
    },
    'F2': {
        'bg': 'bg-purple-100',
        'text': 'text-purple-800',
        'border': 'border-purple-300',
        'solid': 'bg-purple-600 text-white',
        'hex_bg': 'F3E8FF',
        'hex_fg': '6B21A8',
    },
    'L': {
        'bg': 'bg-slate-100',
        'text': 'text-slate-500',
        'border': 'border-slate-200',
        'solid': 'bg-slate-500 text-white',
        'hex_bg': 'F1F5F9',
        'hex_fg': '64748B',
    },
}


def build_default_title(year, month):
    return f"JADWAL SHIFT KERJA BULAN {get_month_name_id(month).upper()} {year}"


def build_scheme_description(preset_key, personnel_count, pattern_str=''):
    preset = SCHEME_PRESETS.get(preset_key)
    if preset:
        desc = preset['description_template'].format(count=personnel_count)
        if preset_key == 'custom' and pattern_str:
            desc = f"{desc} | Pola: {pattern_str}"
        return desc
    return f"Skema Jadwal Piket Asrama | {personnel_count} Personil"


def build_personnel_effective_pattern(plan_pattern, allowed_shifts=None):
    """
    Menyusun pola rotasi efektif untuk satu personel berdasarkan pola rencana (`plan_pattern`)
    dan daftar shift yang diizinkan (`allowed_shifts`, misal ['P'], ['P', 'S'], ['P', 'S', 'M']).

    Prinsip penjadwalan:
    - Jika `allowed_shifts` kosong, personel mengikuti pola rencana apa adanya.
    - Jika seluruh shift kerja pada `plan_pattern` sudah termasuk dalam `allowed_shifts`
      (misal Ari: P, S, M pada pola P,P,S,S,M,M,L,L), pola rencana dipakai langsung.
    - Jika ada pembatasan shift (misal Muslimah: P, atau Koswara: P, S):
      * Ritme hari kerja vs hari libur ('L') tetap mengikuti `plan_pattern` agar beban hari masuk adil.
      * Slot kerja diisi secara merata dan berurutan maju (P -> S -> M -> F1 -> F2) hanya dari
        shift yang diizinkan, sehingga tidak terjadi transisi mundur (misal S -> P tanpa libur).
      * Jika jumlah slot kerja per siklus tidak habis dibagi jumlah shift yang diizinkan
        (misal 3 hari kerja dengan 2 shift P, S), siklus diulang sebanyak K / gcd(W, K) kali
        agar proporsi tiap shift yang diizinkan tetap seimbang sempurna.
    """
    base_pattern = list(plan_pattern) if plan_pattern else ['P', 'P', 'S', 'S', 'M', 'M', 'L', 'L']
    if isinstance(allowed_shifts, str):
        norm = normalize_allowed_shifts(allowed_shifts)
        allowed = norm.split(',') if norm else []
    elif allowed_shifts:
        norm = normalize_allowed_shifts(list(allowed_shifts))
        allowed = norm.split(',') if norm else []
    else:
        allowed = []

    if not allowed:
        return base_pattern

    work_indices = [i for i, code in enumerate(base_pattern) if code != 'L']
    if not work_indices:
        return base_pattern

    plan_work_codes = {base_pattern[i] for i in work_indices}
    allowed_set = set(allowed)
    if plan_work_codes.issubset(allowed_set):
        return base_pattern

    num_work = len(work_indices)
    num_allowed = len(allowed)
    if num_allowed == 1:
        only_code = allowed[0]
        return [only_code if code != 'L' else 'L' for code in base_pattern]

    num_cycles = num_allowed // math.gcd(num_work, num_allowed)
    base_count, rem = divmod(num_work, num_allowed)

    effective = []
    for cyc in range(num_cycles):
        ptr = (cyc * rem) % num_allowed
        extra_indices = {(ptr + t) % num_allowed for t in range(rem)}
        work_slots = []
        for s_idx, code in enumerate(allowed):
            cnt = base_count + (1 if s_idx in extra_indices else 0)
            work_slots.extend([code] * cnt)

        slot_iter = iter(work_slots)
        for code in base_pattern:
            effective.append('L' if code == 'L' else next(slot_iter))

    return effective


def compute_balanced_offsets(num_personnel, cycle_length):
    """
    Menghitung offset rotasi awal yang merata agar cakupan shift harian
    terdistribusi seimbang untuk jumlah personel berapa pun.
    Untuk 8 personel & siklus 8 hari (P,P,S,S,M,M,L,L): offset [0,1,2,3,4,5,6,7]
    menghasilkan tepat 2 Pagi, 2 Siang, 2 Malam, 2 Libur setiap hari.
    """
    if num_personnel <= 0 or cycle_length <= 0:
        return []
    if num_personnel == cycle_length:
        return list(range(cycle_length))
    return [int(round(i * cycle_length / num_personnel)) % cycle_length for i in range(num_personnel)]


def compute_balanced_offsets_for_personnel(
    personnel_list,
    plan_pattern,
    year=None,
    month=None,
    avoid_morning=False,
    holidays_map=None,
):
    """
    Menghitung offset rotasi awal untuk daftar personel dengan memperhitungkan
    pembatasan shift masing-masing personel (`allowed_shifts`).
    - Jika seluruh personel memiliki pola efektif yang sama, menggunakan perhitungan
      matematis standar `compute_balanced_offsets` agar hasil identik dan tepat merata.
    - Jika terdapat personel dengan pembatasan shift berbeda-beda (misal Muslimah: P,
      Koswara: P,S, Ari: P,S,M), algoritma greedy menempatkan personel paling terbatas
      terlebih dahulu lalu memilih offset yang meminimalkan ketimpangan jumlah petugas
      per shift pada setiap tanggal di bulan tersebut.
    """
    if not personnel_list:
        return []

    eff_patterns = [
        build_personnel_effective_pattern(plan_pattern, p.get_allowed_shifts_list())
        for p in personnel_list
    ]

    unique_patterns = {tuple(ep) for ep in eff_patterns}
    if len(unique_patterns) == 1:
        return compute_balanced_offsets(len(personnel_list), len(eff_patterns[0]))

    if year and month:
        _, num_days = calendar.monthrange(year, month)
        dates = [datetime.date(year, month, d) for d in range(1, num_days + 1)]
    else:
        num_days = max(len(ep) for ep in eff_patterns)
        dates = None

    holidays_map = holidays_map or {}
    daily_counts = [{} for _ in range(num_days)]

    # Urutkan penempatan dari personel paling sedikit pilihan shiftnya ke paling fleksibel
    placement_order = sorted(
        range(len(personnel_list)),
        key=lambda idx: (
            len({c for c in eff_patterns[idx] if c != 'L'}),
            len(eff_patterns[idx]),
            idx,
        ),
    )

    offsets = [0] * len(personnel_list)
    for idx in placement_order:
        ep = eff_patterns[idx]
        ep_len = len(ep)
        best_offset = 0
        best_score = None
        best_seq = None

        for cand_off in range(ep_len):
            seq = []
            score = 0
            for d_idx in range(num_days):
                raw_code = ep[(cand_off + d_idx) % ep_len]
                if dates is not None:
                    code = _resolve_shift_code_for_date(raw_code, dates[d_idx], holidays_map, avoid_morning)
                else:
                    code = raw_code
                seq.append(code)
                cur = daily_counts[d_idx].get(code, 0)
                weight = 1 if code == 'L' else 2
                # Delta kuadrat (cur + 1)^2 - cur^2 = 2*cur + 1: lebih memprioritaskan hari yg masih kosong/sedikit
                score += weight * (2 * cur + 1)

            if best_score is None or score < best_score:
                best_score = score
                best_offset = cand_off
                best_seq = seq

        offsets[idx] = best_offset
        for d_idx, code in enumerate(best_seq):
            daily_counts[d_idx][code] = daily_counts[d_idx].get(code, 0) + 1

    return offsets


def get_prev_month(year, month):
    if month == 1:
        return year - 1, 12
    return year, month - 1


def get_next_month(year, month):
    if month == 12:
        return year + 1, 1
    return year, month + 1


def _infer_continue_offset_for_officer(officer_id, year, month, pattern, allowed_shifts=None):
    """
    Mencoba melanjutkan posisi siklus rotasi dari akhir bulan sebelumnya
    agar transisi antar bulan mulus bagi personel yang sama.
    """
    if not pattern:
        return None
    prev_y, prev_m = get_prev_month(year, month)
    _, prev_last_day = calendar.monthrange(prev_y, prev_m)
    prev_plan = DutySchedulePlan.objects.filter(year=prev_y, month=prev_m).first()
    if not prev_plan:
        return None

    prev_person = DutySchedulePersonnel.objects.filter(plan=prev_plan, officer_id=officer_id).first()
    if not prev_person:
        return None

    prev_eff = build_personnel_effective_pattern(prev_plan.get_pattern_list(), prev_person.get_allowed_shifts_list())
    cur_eff = build_personnel_effective_pattern(pattern, allowed_shifts)

    # Jika pola efektifnya sama, cukup hitung offset matematis langsung dari bulan sebelumnya
    if prev_eff == cur_eff and cur_eff:
        return (prev_person.rotation_offset + prev_last_day) % len(cur_eff)

    # Jika pola berbeda, cocokkan 2 hari terakhir bulan lalu dengan pola efektif baru
    last_date = datetime.date(prev_y, prev_m, prev_last_day)
    prev_entries = list(
        DutyScheduleEntry.objects.filter(
            plan=prev_plan,
            officer_id=officer_id,
            work_date__gte=last_date - datetime.timedelta(days=2),
            work_date__lte=last_date,
        ).order_by('work_date').values_list('shift_code', flat=True)
    )
    if prev_entries and cur_eff:
        last_code = prev_entries[-1]
        for idx, code in enumerate(cur_eff):
            if code == last_code:
                return (idx + 1) % len(cur_eff)
    return None


def _resolve_shift_code_for_date(raw_code, work_date, holidays_map, avoid_morning_on_weekdays=False):
    """
    Menerapkan aturan 'Hindari Shift Pagi (P) selain Sabtu, Minggu, dan Tanggal Merah'.
    Jika aturan aktif dan tanggal merupakan hari kerja biasa (Senin–Jumat bukan tanggal merah),
    maka shift 'P' diubah otomatis menjadi 'L' (tidak ada piket Pagi).
    Pada hari Sabtu, Minggu, dan Tanggal Merah (Libur Nasional / Cuti Bersama), shift 'P' tetap aktif.
    """
    if avoid_morning_on_weekdays and raw_code == 'P':
        is_weekend = work_date.weekday() >= 5
        is_holiday = work_date in holidays_map
        if not is_weekend and not is_holiday:
            return 'L'
    return raw_code


def resolve_daily_shift_quotas(plan, num_personnel, pattern=None):
    """
    Menentukan target jumlah personel per hari untuk tiap kode shift kerja jika Admin
    mengaktifkan pengaturan jumlah personel per shift (`plan.shift_quotas`).
    Mengembalikan dict kosong `{}` jika tidak ada kuota yang diatur (mode pola rotasi standar).
    """
    if not plan:
        return {}
    explicit = plan.get_shift_quotas()
    if not explicit:
        return {}

    pattern = pattern or plan.get_pattern_list()
    pat_len = max(len(pattern), 1)
    plan_work_codes = [c for c in WORK_SHIFT_CODES if c in pattern]

    resolved = {}
    for code in WORK_SHIFT_CODES:
        if code in explicit:
            resolved[code] = max(0, int(explicit[code]))

    # Untuk shift aktif pada pola yang dibiarkan kosong (Auto), estimasikan secara proporsional
    # dari sisa kapasitas personel agar pengaturan parsial (misal hanya mengubah Malam = 1) tetap lengkap.
    explicit_sum = sum(resolved.values())
    remaining_cap = max(0, num_personnel - explicit_sum)
    auto_codes = [c for c in plan_work_codes if c not in resolved]
    if auto_codes:
        raw_auto = {}
        for code in auto_codes:
            est = int(round(num_personnel * pattern.count(code) / pat_len))
            raw_auto[code] = max(0, est)
        auto_sum = sum(raw_auto.values())
        if auto_sum > remaining_cap and auto_sum > 0:
            # Skalakan agar tidak melebihi jumlah personel yang tersedia
            scaled = {}
            used = 0
            for idx, code in enumerate(auto_codes):
                if idx == len(auto_codes) - 1:
                    val = max(0, remaining_cap - used)
                else:
                    val = int(round(raw_auto[code] * remaining_cap / auto_sum))
                    val = min(val, max(0, remaining_cap - used))
                scaled[code] = val
                used += val
            raw_auto = scaled
        for code, val in raw_auto.items():
            resolved[code] = val

    # Kembalikan dalam urutan baku WORK_SHIFT_CODES
    return {code: resolved[code] for code in WORK_SHIFT_CODES if code in resolved}


def _extract_pattern_rhythm(pattern):
    """
    Mengekstrak ritme kerja-libur dari pola rotasi rencana (misal P,P,S,S,M,M,L,L ->
    maks 6 hari kerja berturut-turut, blok shift 2 hari, libur 2 hari berturut-turut).
    """
    if not pattern:
        return 6, 2, 2

    max_work_run = 0
    cur_work = 0
    off_runs = []
    cur_off = 0
    same_runs = []
    cur_code = None
    cur_same = 0

    for code in pattern:
        if code == 'L':
            if cur_work > max_work_run:
                max_work_run = cur_work
            cur_work = 0
            cur_off += 1
            if cur_same > 0:
                same_runs.append(cur_same)
                cur_same = 0
                cur_code = None
        else:
            cur_work += 1
            if cur_off > 0:
                off_runs.append(cur_off)
                cur_off = 0
            if code == cur_code:
                cur_same += 1
            else:
                if cur_same > 0:
                    same_runs.append(cur_same)
                cur_code = code
                cur_same = 1

    if cur_work > max_work_run:
        max_work_run = cur_work
    if cur_off > 0:
        off_runs.append(cur_off)
    if cur_same > 0:
        same_runs.append(cur_same)

    max_consec_work = max(1, max_work_run or 6)
    target_same_shift = max(1, int(round(sum(same_runs) / len(same_runs)))) if same_runs else 2
    target_consec_off = max(1, int(round(sum(off_runs) / len(off_runs)))) if off_runs else 2
    return max_consec_work, target_same_shift, target_consec_off


def _solve_daily_min_cost_flow(num_people, shift_codes, shift_caps, eligible_edges):
    """
    Menyelesaikan penugasan harian optimal (Min-Cost Max-Flow menggunakan Successive Shortest Path / SPFA):
    - Menjamin jumlah maksimum kuota shift harian terpenuhi selama ada personel yang memenuhi `allowed_shifts`.
    - Meminimalkan biaya ergonomis & ketimpangan beban kerja antar personel.
    `eligible_edges`: list of tuples (person_idx, shift_idx, cost).
    Mengembalikan dict {person_idx: shift_code}.
    """
    num_shifts = len(shift_codes)
    if num_people <= 0 or num_shifts <= 0 or sum(shift_caps) <= 0:
        return {}

    src = 0
    person_offset = 1
    shift_offset = 1 + num_people
    sink = 1 + num_people + num_shifts
    n_nodes = sink + 1

    # Representasi adjacency list: [to, rev_idx, cap, cost]
    graph = [[] for _ in range(n_nodes)]

    def add_edge(u, v, cap, cost):
        graph[u].append([v, len(graph[v]), cap, cost])
        graph[v].append([u, len(graph[u]) - 1, 0, -cost])

    for p_idx in range(num_people):
        add_edge(src, person_offset + p_idx, 1, 0)

    for s_idx, cap in enumerate(shift_caps):
        if cap > 0:
            add_edge(shift_offset + s_idx, sink, cap, 0)

    person_shift_edges = []
    for p_idx, s_idx, cost in eligible_edges:
        if shift_caps[s_idx] <= 0:
            continue
        u = person_offset + p_idx
        v = shift_offset + s_idx
        edge_pos = len(graph[u])
        add_edge(u, v, 1, cost)
        person_shift_edges.append((p_idx, s_idx, u, edge_pos))

    inf = 10**15
    while True:
        dist = [inf] * n_nodes
        parent_node = [-1] * n_nodes
        parent_edge = [-1] * n_nodes
        in_queue = [False] * n_nodes

        dist[src] = 0
        q = deque([src])
        in_queue[src] = True

        while q:
            u = q.popleft()
            in_queue[u] = False
            du = dist[u]
            for e_idx, (v, _rev, cap, cost) in enumerate(graph[u]):
                if cap > 0 and du + cost < dist[v]:
                    dist[v] = du + cost
                    parent_node[v] = u
                    parent_edge[v] = e_idx
                    if not in_queue[v]:
                        q.append(v)
                        in_queue[v] = True

        if dist[sink] == inf:
            break

        # Augment 1 unit flow
        curr = sink
        while curr != src:
            prev = parent_node[curr]
            e_idx = parent_edge[curr]
            rev_idx = graph[prev][e_idx][1]
            graph[prev][e_idx][2] -= 1
            graph[curr][rev_idx][2] += 1
            curr = prev

    assignments = {}
    for p_idx, s_idx, u, edge_pos in person_shift_edges:
        if graph[u][edge_pos][2] == 0:
            assignments[p_idx] = shift_codes[s_idx]
    return assignments


def _seed_prev_month_states(personnel_list, year, month):
    """
    Mengambil riwayat 7 hari terakhir bulan sebelumnya untuk menginisialisasi status
    transisi shift (agar tidak terjadi shift Malam -> Pagi di pergantian bulan).
    """
    states = {
        p.officer_id: {
            'prev_shift': None,
            'consec_work': 0,
            'consec_off': 0,
            'consec_same': 0,
            'total_work': 0,
            'shift_counts': {c: 0 for c in WORK_SHIFT_CODES},
        }
        for p in personnel_list
    }
    prev_y, prev_m = get_prev_month(year, month)
    _, prev_last_day = calendar.monthrange(prev_y, prev_m)
    prev_plan = DutySchedulePlan.objects.filter(year=prev_y, month=prev_m).first()
    if not prev_plan:
        return states

    end_dt = datetime.date(prev_y, prev_m, prev_last_day)
    start_dt = end_dt - datetime.timedelta(days=6)
    officer_ids = [p.officer_id for p in personnel_list]
    prev_entries = DutyScheduleEntry.objects.filter(
        plan=prev_plan,
        officer_id__in=officer_ids,
        work_date__gte=start_dt,
        work_date__lte=end_dt,
    ).order_by('work_date')

    by_officer = {}
    for e in prev_entries:
        by_officer.setdefault(e.officer_id, []).append(e.shift_code)

    for oid, seq in by_officer.items():
        st = states[oid]
        for code in seq:
            if code == 'L':
                st['consec_work'] = 0
                st['consec_off'] += 1
                st['consec_same'] = 0
            else:
                st['consec_off'] = 0
                st['consec_work'] += 1
                if st['prev_shift'] == code:
                    st['consec_same'] += 1
                else:
                    st['consec_same'] = 1
            st['prev_shift'] = code
    return states


def _distribute_by_shift_quotas(
    plan,
    personnel_list,
    pattern,
    existing_map,
    overwrite_manual=True,
    continue_from_prev=False,
    avoid_morning=False,
    holidays_map=None,
):
    """
    Mendistribusikan jadwal bulanan berdasarkan target jumlah personel per shift (`plan.shift_quotas`),
    dengan tetap mematuhi `allowed_shifts` masing-masing personel, aturan `avoid_morning_on_weekdays`,
    ergonomi transisi shift, serta keadilan jumlah hari masuk & libur.
    """
    _, num_days = calendar.monthrange(plan.year, plan.month)
    holidays_map = holidays_map or {}
    base_quotas = resolve_daily_shift_quotas(plan, len(personnel_list), pattern)
    max_consec_work, target_same_shift, target_consec_off = _extract_pattern_rhythm(pattern)

    if continue_from_prev:
        states = _seed_prev_month_states(personnel_list, plan.year, plan.month)
    else:
        states = {
            p.officer_id: {
                'prev_shift': None,
                'consec_work': 0,
                'consec_off': 0,
                'consec_same': 0,
                'total_work': 0,
                'shift_counts': {c: 0 for c in WORK_SHIFT_CODES},
            }
            for p in personnel_list
        }

    # Daftar shift yang diizinkan untuk tiap personel (kosong = boleh semua shift aktif pada kuota)
    active_quota_codes = [c for c in WORK_SHIFT_CODES if base_quotas.get(c, 0) > 0]
    allowed_sets = []
    for p in personnel_list:
        explicit_allowed = p.get_allowed_shifts_list()
        if explicit_allowed:
            allowed_sets.append(set(explicit_allowed))
        else:
            allowed_sets.append(set(active_quota_codes) or set(WORK_SHIFT_CODES))

    shift_order_idx = {c: i for i, c in enumerate(WORK_SHIFT_CODES)}
    forward_next = {'P': 'S', 'S': 'M'}

    to_create = []
    to_update = []

    for day in range(1, num_days + 1):
        work_date = datetime.date(plan.year, plan.month, day)
        is_weekend = work_date.weekday() >= 5
        is_holiday = work_date in holidays_map

        # Tentukan kuota harian (menghormati avoid_morning_on_weekdays)
        day_quotas = dict(base_quotas)
        if avoid_morning and not is_weekend and not is_holiday and 'P' in day_quotas:
            day_quotas['P'] = 0

        # Kunci sel manual jika overwrite_manual=False
        day_assigned = {}
        remaining_quotas = dict(day_quotas)
        free_indices = []
        for idx, p in enumerate(personnel_list):
            ex = existing_map.get((p.officer_id, work_date))
            if ex and not overwrite_manual and ex.is_manual_override:
                day_assigned[idx] = ex.shift_code
                if ex.shift_code in remaining_quotas and remaining_quotas[ex.shift_code] > 0:
                    remaining_quotas[ex.shift_code] -= 1
            else:
                free_indices.append(idx)

        shift_codes = [c for c in WORK_SHIFT_CODES if remaining_quotas.get(c, 0) > 0]
        shift_caps = [remaining_quotas[c] for c in shift_codes]

        if free_indices and shift_codes:
            eligible_edges = []
            for local_p_idx, p_idx in enumerate(free_indices):
                p = personnel_list[p_idx]
                st = states[p.officer_id]
                prev = st['prev_shift']
                c_work = st['consec_work']
                c_off = st['consec_off']
                c_same = st['consec_same']
                tot_work = st['total_work']
                p_allowed = allowed_sets[p_idx]

                for s_idx, s_code in enumerate(shift_codes):
                    if s_code not in p_allowed:
                        continue

                    cost = 1000

                    # 1. Penalti transisi shift berbahaya / terlalu mepet
                    if prev in ('M', 'F2') and s_code in ('P', 'F1'):
                        cost += 20000
                    elif (
                        (prev == 'M' and s_code == 'S')
                        or (prev == 'S' and s_code in ('P', 'F1'))
                        or (prev == 'F1' and s_code in ('P', 'F1'))
                        or (prev == 'F2' and s_code in ('S', 'F2'))
                    ):
                        cost += 8000

                    # 2. Ritme kerja maksimal & istirahat berturut-turut
                    if c_work >= max_consec_work:
                        cost += 3000 + 800 * (c_work - max_consec_work)
                    if prev == 'L' and 0 < c_off < target_consec_off:
                        cost += 350

                    # 3. Pemerataan total hari kerja bulanan antar personel
                    cost += 250 * tot_work

                    # 4. Pemerataan jenis shift untuk personel ini
                    cost += 75 * st['shift_counts'].get(s_code, 0)

                    # 5. Kesinambungan blok shift (misal P,P -> S,S -> M,M) & rotasi maju
                    if prev == s_code:
                        if c_same < target_same_shift:
                            cost -= 180
                        else:
                            cost += 120 * (c_same - target_same_shift + 1)
                    elif prev in forward_next and forward_next[prev] == s_code and c_same >= target_same_shift:
                        cost -= 60

                    # 6. Tie-breaker deterministik agar penyebaran awal merata
                    cost += (p_idx * 7 + day * 3 + shift_order_idx.get(s_code, 0)) % 11

                    eligible_edges.append((local_p_idx, s_idx, cost))

            matched = _solve_daily_min_cost_flow(len(free_indices), shift_codes, shift_caps, eligible_edges)
            for local_p_idx, s_code in matched.items():
                day_assigned[free_indices[local_p_idx]] = s_code

        # Perbarui state & simpan entri harian
        for idx, p in enumerate(personnel_list):
            shift_code = day_assigned.get(idx, 'L')
            st = states[p.officer_id]
            if shift_code == 'L':
                st['consec_work'] = 0
                st['consec_off'] += 1
                st['consec_same'] = 0
            else:
                st['consec_off'] = 0
                st['consec_work'] += 1
                st['total_work'] += 1
                st['shift_counts'][shift_code] = st['shift_counts'].get(shift_code, 0) + 1
                if st['prev_shift'] == shift_code:
                    st['consec_same'] += 1
                else:
                    st['consec_same'] = 1
            st['prev_shift'] = shift_code

            existing = existing_map.get((p.officer_id, work_date))
            if existing:
                if not overwrite_manual and existing.is_manual_override:
                    if existing.personnel_id != p.id:
                        existing.personnel = p
                        to_update.append(existing)
                    continue
                if (
                    existing.shift_code != shift_code
                    or existing.is_manual_override
                    or existing.personnel_id != p.id
                ):
                    existing.personnel = p
                    existing.shift_code = shift_code
                    existing.is_manual_override = False
                    to_update.append(existing)
            else:
                to_create.append(
                    DutyScheduleEntry(
                        plan=plan,
                        personnel=p,
                        officer_id=p.officer_id,
                        work_date=work_date,
                        shift_code=shift_code,
                        is_manual_override=False,
                    )
                )

    if to_create:
        DutyScheduleEntry.objects.bulk_create(to_create, batch_size=500)
    if to_update:
        DutyScheduleEntry.objects.bulk_update(
            to_update, ['personnel', 'shift_code', 'is_manual_override'], batch_size=500
        )

    return len(personnel_list) * num_days


@transaction.atomic
def distribute_schedule_entries(plan, overwrite_manual=True, rebalance_offsets=False, continue_from_prev=False):
    """
    Mendistribusikan jadwal piket otomatis ke seluruh akun personel dalam `plan`
    untuk seluruh hari pada bulan & tahun `plan`.
    - Jika `plan.shift_quotas` diatur, distribusi mematuhi target jumlah personel per shift
      serta pembatasan `allowed_shifts` masing-masing personel.
    - Jika `plan.shift_quotas` kosong, distribusi mengikuti pola rotasi & offset per personel.
    """
    personnel_list = list(plan.personnel.select_related('officer').order_by('order', 'id'))
    pattern = plan.get_pattern_list()
    _, num_days = calendar.monthrange(plan.year, plan.month)
    avoid_morning = bool(getattr(plan, 'avoid_morning_on_weekdays', False))
    holidays_map = get_holidays_for_month(plan.year, plan.month) if avoid_morning else {}

    if not personnel_list:
        DutyScheduleEntry.objects.filter(plan=plan).delete()
        return 0

    # Ambil entri eksisting agar bisa mempertahankan override manual jika diminta
    existing_map = {
        (e.officer_id, e.work_date): e
        for e in DutyScheduleEntry.objects.filter(plan=plan)
    }

    # Hapus entri untuk officer yang tidak lagi terdaftar di plan ini
    active_officer_ids = {p.officer_id for p in personnel_list}
    DutyScheduleEntry.objects.filter(plan=plan).exclude(officer_id__in=active_officer_ids).delete()

    # Mode Kuota Jumlah Personel per Shift
    if plan.has_shift_quotas():
        return _distribute_by_shift_quotas(
            plan=plan,
            personnel_list=personnel_list,
            pattern=pattern,
            existing_map=existing_map,
            overwrite_manual=overwrite_manual,
            continue_from_prev=continue_from_prev,
            avoid_morning=avoid_morning,
            holidays_map=holidays_map,
        )

    if rebalance_offsets:
        offsets = compute_balanced_offsets_for_personnel(
            personnel_list,
            pattern,
            year=plan.year,
            month=plan.month,
            avoid_morning=avoid_morning,
            holidays_map=holidays_map,
        )
        for p, off in zip(personnel_list, offsets):
            if p.rotation_offset != off:
                p.rotation_offset = off
                p.save(update_fields=['rotation_offset'])
    elif continue_from_prev:
        for p in personnel_list:
            cont_off = _infer_continue_offset_for_officer(
                p.officer_id,
                plan.year,
                plan.month,
                pattern,
                allowed_shifts=p.get_allowed_shifts_list(),
            )
            if cont_off is not None and p.rotation_offset != cont_off:
                p.rotation_offset = cont_off
                p.save(update_fields=['rotation_offset'])

    to_create = []
    to_update = []
    for p in personnel_list:
        eff_pattern = build_personnel_effective_pattern(pattern, p.get_allowed_shifts_list())
        eff_len = len(eff_pattern)
        offset = int(p.rotation_offset or 0) % eff_len
        for day in range(1, num_days + 1):
            work_date = datetime.date(plan.year, plan.month, day)
            raw_code = eff_pattern[(offset + (day - 1)) % eff_len]
            shift_code = _resolve_shift_code_for_date(raw_code, work_date, holidays_map, avoid_morning)
            existing = existing_map.get((p.officer_id, work_date))
            if existing:
                if not overwrite_manual and existing.is_manual_override:
                    # Tetap pastikan FK personnel sinkron
                    if existing.personnel_id != p.id:
                        existing.personnel = p
                        to_update.append(existing)
                    continue
                if (
                    existing.shift_code != shift_code
                    or existing.is_manual_override
                    or existing.personnel_id != p.id
                ):
                    existing.personnel = p
                    existing.shift_code = shift_code
                    existing.is_manual_override = False
                    to_update.append(existing)
            else:
                to_create.append(
                    DutyScheduleEntry(
                        plan=plan,
                        personnel=p,
                        officer_id=p.officer_id,
                        work_date=work_date,
                        shift_code=shift_code,
                        is_manual_override=False,
                    )
                )

    if to_create:
        DutyScheduleEntry.objects.bulk_create(to_create, batch_size=500)
    if to_update:
        DutyScheduleEntry.objects.bulk_update(
            to_update, ['personnel', 'shift_code', 'is_manual_override'], batch_size=500
        )

    return len(personnel_list) * num_days


@transaction.atomic
def sync_personnel_schedule(plan, personnel_obj):
    """
    Membuat / memperbarui distribusi jadwal untuk satu personel tertentu
    (misal saat Admin menambahkan personel baru, mengubah offset, atau mengubah shift yang dilaksanakan).
    Jika skema menggunakan kuota jumlah personel per shift, seluruh matriks disesuaikan ulang
    (dengan mempertahankan override manual) agar kuota harian setiap shift tetap terpenuhi.
    """
    if plan.has_shift_quotas():
        distribute_schedule_entries(plan, overwrite_manual=False)
        return

    pattern = plan.get_pattern_list()
    eff_pattern = build_personnel_effective_pattern(pattern, personnel_obj.get_allowed_shifts_list())
    eff_len = len(eff_pattern)
    _, num_days = calendar.monthrange(plan.year, plan.month)
    offset = int(personnel_obj.rotation_offset or 0) % eff_len
    avoid_morning = bool(getattr(plan, 'avoid_morning_on_weekdays', False))
    holidays_map = get_holidays_for_month(plan.year, plan.month) if avoid_morning else {}

    existing_map = {
        e.work_date: e
        for e in DutyScheduleEntry.objects.filter(plan=plan, officer_id=personnel_obj.officer_id)
    }

    to_create = []
    to_update = []
    for day in range(1, num_days + 1):
        work_date = datetime.date(plan.year, plan.month, day)
        raw_code = eff_pattern[(offset + (day - 1)) % eff_len]
        shift_code = _resolve_shift_code_for_date(raw_code, work_date, holidays_map, avoid_morning)
        ex = existing_map.get(work_date)
        if ex:
            ex.personnel = personnel_obj
            ex.shift_code = shift_code
            ex.is_manual_override = False
            to_update.append(ex)
        else:
            to_create.append(
                DutyScheduleEntry(
                    plan=plan,
                    personnel=personnel_obj,
                    officer_id=personnel_obj.officer_id,
                    work_date=work_date,
                    shift_code=shift_code,
                    is_manual_override=False,
                )
            )
    if to_create:
        DutyScheduleEntry.objects.bulk_create(to_create, batch_size=100)
    if to_update:
        DutyScheduleEntry.objects.bulk_update(to_update, ['personnel', 'shift_code', 'is_manual_override'], batch_size=100)


@transaction.atomic
def copy_plan_from_previous_month(target_year, target_month, user=None, continue_rotation=True):
    """
    Menyalin skema jadwal dan daftar personel (beserta pengaturan shift per personel)
    dari bulan sebelumnya ke bulan target, lalu otomatis mendistribusikan jadwalnya.
    """
    prev_y, prev_m = get_prev_month(target_year, target_month)
    prev_plan = DutySchedulePlan.objects.filter(year=prev_y, month=prev_m).first()
    if not prev_plan:
        return None, 'Jadwal bulan sebelumnya tidak ditemukan.'

    prev_personnel = list(prev_plan.personnel.select_related('officer').order_by('order', 'id'))
    if not prev_personnel:
        return None, 'Jadwal bulan sebelumnya belum memiliki daftar personel.'

    plan, _ = DutySchedulePlan.objects.update_or_create(
        year=target_year,
        month=target_month,
        defaults={
            'title': build_default_title(target_year, target_month),
            'scheme_preset': prev_plan.scheme_preset,
            'scheme_description': build_scheme_description(
                prev_plan.scheme_preset, len(prev_personnel), prev_plan.rotation_pattern
            ),
            'rotation_pattern': prev_plan.rotation_pattern,
            'shift_definitions': prev_plan.get_shift_definitions(),
            'enforce_attendance': prev_plan.enforce_attendance,
            'avoid_morning_on_weekdays': prev_plan.avoid_morning_on_weekdays,
            'shift_quotas': prev_plan.get_shift_quotas(),
            'updated_by': user,
        },
    )

    # Ganti personel target dengan personel dari bulan sebelumnya
    plan.personnel.all().delete()
    pattern = plan.get_pattern_list()
    for idx, pp in enumerate(prev_personnel):
        if continue_rotation:
            cont_off = _infer_continue_offset_for_officer(
                pp.officer_id,
                target_year,
                target_month,
                pattern,
                allowed_shifts=pp.get_allowed_shifts_list(),
            )
            offset = cont_off if cont_off is not None else pp.rotation_offset
        else:
            offset = pp.rotation_offset
        DutySchedulePersonnel.objects.create(
            plan=plan,
            officer=pp.officer,
            display_name=pp.display_name,
            order=idx,
            rotation_offset=offset,
            allowed_shifts=pp.allowed_shifts,
        )

    distribute_schedule_entries(plan, overwrite_manual=True, continue_from_prev=continue_rotation)
    return plan, None


def get_officer_schedule_for_date(user, target_date=None):
    """
    Mengambil jadwal piket terdistribusi untuk akun `user` pada `target_date` (default hari ini).
    Digunakan langsung oleh halaman Presensi Petugas untuk menyinkronkan shift otomatis.
    """
    if not user or not getattr(user, 'is_authenticated', False):
        return None

    target_date = target_date or timezone.localdate()
    entry = (
        DutyScheduleEntry.objects.select_related('plan', 'personnel')
        .filter(officer=user, work_date=target_date)
        .first()
    )
    if not entry:
        return None

    plan = entry.plan
    defs = plan.get_shift_definitions()
    code = entry.shift_code
    shift_info = defs.get(code, default_shift_definitions().get(code, {}))
    attendance_shift = (shift_info.get('attendance_shift') or '').strip()
    is_off_duty = (code == 'L' or not attendance_shift)

    return {
        'entry': entry,
        'plan': plan,
        'work_date': target_date,
        'shift_code': code,
        'shift_name': shift_info.get('name', code),
        'shift_time': shift_info.get('time', '-'),
        'shift_hours': shift_info.get('hours', 0),
        'attendance_shift': attendance_shift,
        'is_off_duty': is_off_duty,
        'enforce_attendance': bool(plan.enforce_attendance),
        'badge': SHIFT_BADGE_STYLES.get(code, SHIFT_BADGE_STYLES['L']),
    }


def get_officer_upcoming_schedule(user, start_date=None, days=7):
    """
    Mengambil jadwal piket terdistribusi akun `user` untuk `days` hari ke depan (termasuk start_date).
    """
    if not user or not getattr(user, 'is_authenticated', False):
        return []

    start_date = start_date or timezone.localdate()
    end_date = start_date + datetime.timedelta(days=days - 1)

    entries = {
        e.work_date: e
        for e in DutyScheduleEntry.objects.select_related('plan').filter(
            officer=user,
            work_date__gte=start_date,
            work_date__lte=end_date,
        )
    }
    if not entries:
        return []

    # Kumpulkan hari libur untuk bulan-bulan yang tercakup
    months_needed = {(start_date + datetime.timedelta(days=i)).year * 100 + (start_date + datetime.timedelta(days=i)).month for i in range(days)}
    holidays = {}
    for ym in months_needed:
        y, m = divmod(ym, 100)
        holidays.update(get_holidays_for_month(y, m))

    # Cek status presensi yang sudah diisi
    att_map = {
        a.work_date: a
        for a in AttendanceSession.objects.filter(
            officer=user,
            work_date__gte=start_date,
            work_date__lte=end_date,
        )
    }

    items = []
    for i in range(days):
        dt = start_date + datetime.timedelta(days=i)
        e = entries.get(dt)
        if not e:
            continue
        defs = e.plan.get_shift_definitions()
        info = defs.get(e.shift_code, default_shift_definitions().get(e.shift_code, {}))
        hol = holidays.get(dt)
        att = att_map.get(dt)
        items.append({
            'date': dt,
            'day_name': get_day_name_id(dt),
            'is_today': dt == start_date,
            'is_weekend': dt.weekday() >= 5,
            'holiday_name': hol['name'] if hol else '',
            'shift_code': e.shift_code,
            'shift_name': info.get('name', e.shift_code),
            'shift_time': info.get('time', '-'),
            'is_off_duty': e.shift_code == 'L',
            'badge': SHIFT_BADGE_STYLES.get(e.shift_code, SHIFT_BADGE_STYLES['L']),
            'attendance': att,
        })
    return items


def build_schedule_matrix_context(plan, year, month, current_user=None):
    """
    Menyusun seluruh struktur data untuk halaman Jadwal Piket Asrama maupun Export Excel/PDF:
    - Daftar personel berurutan
    - Daftar baris harian (Tanggal, Hari, sel per personel, Cek P/S/M/F1/F2/L, Keterangan & Tanggal Merah)
    - Footer total per kolom personel
    - Rekapitulasi beban kerja personil (termasuk status pada setiap Hari Libur Nasional di bulan itu)
    - Ringkasan pribadi akun yang sedang login (Jadwal Saya)
    """
    today = timezone.localdate()
    _, num_days = calendar.monthrange(year, month)
    month_name = get_month_name_id(month)
    month_short = get_month_short_id(month)
    holidays_map = get_holidays_for_month(year, month)

    shift_defs = plan.get_shift_definitions() if plan else default_shift_definitions()
    pattern_list = plan.get_pattern_list() if plan else ['P', 'P', 'S', 'S', 'M', 'M', 'L', 'L']
    plan_work_codes = [c for c in WORK_SHIFT_CODES if c in pattern_list] or ['P', 'S', 'M']
    shift_quotas = plan.get_shift_quotas() if plan else {}
    has_shift_quotas = bool(shift_quotas)
    personnel_list = (
        list(plan.personnel.select_related('officer').order_by('order', 'id'))
        if plan
        else []
    )
    resolved_shift_quotas = resolve_daily_shift_quotas(plan, len(personnel_list), pattern_list) if has_shift_quotas else {}
    for p in personnel_list:
        explicit_shifts = p.get_allowed_shifts_list()
        p.allowed_shifts_list = explicit_shifts
        p.effective_allowed_shifts = explicit_shifts if explicit_shifts else list(plan_work_codes)
        p.has_custom_shifts = bool(explicit_shifts)
        p.effective_pattern_list = build_personnel_effective_pattern(pattern_list, explicit_shifts)
        p.effective_pattern_str = ','.join(p.effective_pattern_list)

    entries_map = {}
    used_codes = set(pattern_list)
    for p in personnel_list:
        used_codes.update(p.allowed_shifts_list)
    for q_code, q_val in resolved_shift_quotas.items():
        if q_val > 0:
            used_codes.add(q_code)
    if plan:
        for e in DutyScheduleEntry.objects.filter(plan=plan):
            entries_map[(e.officer_id, e.work_date)] = e
            used_codes.add(e.shift_code)

    # Tentukan kode shift aktif yang tampil pada kolom Cek & Footer (selalu sertakan P, S, M, L; tambahkan F1/F2 jika digunakan)
    active_work_codes = ['P', 'S', 'M']
    if 'F1' in used_codes:
        active_work_codes.append('F1')
    if 'F2' in used_codes:
        active_work_codes.append('F2')
    active_all_codes = active_work_codes + ['L']

    # Data presensi aktual bulan ini untuk indikator realisasi
    start_dt = datetime.date(year, month, 1)
    end_dt = datetime.date(year, month, num_days)
    officer_ids = [p.officer_id for p in personnel_list]
    attendance_map = {}
    if officer_ids:
        for att in AttendanceSession.objects.filter(
            officer_id__in=officer_ids,
            work_date__gte=start_dt,
            work_date__lte=end_dt,
        ):
            attendance_map[(att.officer_id, att.work_date)] = att

    # Daftar hari libur nasional/cuti bersama bulan ini (untuk kolom Status Tanggal Merah pada Rekap Beban Kerja)
    holiday_list = []
    for dt, h_info in holidays_map.items():
        short_label = f"{dt.day} {month_short}"
        holiday_list.append({
            'date': dt,
            'day_num': dt.day,
            'day_name': get_day_name_id(dt),
            'short_label': short_label,
            'name': h_info['name'],
            'category': h_info['category'],
            'source': h_info['source'],
            'id': h_info.get('id'),
        })

    # Inisialisasi counter per personel
    per_person_stats = {
        p.officer_id: {
            'personnel': p,
            'counts': {c: 0 for c in active_all_codes},
            'total_work_days': 0,
            'total_off_days': 0,
            'estimated_hours': 0,
            'scheduled_until_today': 0,
            'attended_count': 0,
            'holiday_statuses': [],
        }
        for p in personnel_list
    }

    rows = []
    for day in range(1, num_days + 1):
        dt = datetime.date(year, month, day)
        day_name = get_day_name_id(dt)
        is_weekend = dt.weekday() >= 5
        hol_info = holidays_map.get(dt)
        is_holiday = hol_info is not None

        if is_holiday:
            cat_label = 'Libur Nasional'
            if hol_info['category'] == 'cuti_bersama':
                cat_label = 'Cuti Bersama'
            elif hol_info['category'] == 'lokal':
                cat_label = 'Libur Asrama'
            keterangan = f"{cat_label} ({hol_info['name']})"
        elif is_weekend:
            keterangan = 'Akhir Pekan'
        else:
            keterangan = ''

        row_counts = {c: 0 for c in active_all_codes}
        cells = []
        for p in personnel_list:
            entry = entries_map.get((p.officer_id, dt))
            code = entry.shift_code if entry else 'L'
            if code not in row_counts:
                row_counts[code] = 0
            row_counts[code] += 1

            st = per_person_stats[p.officer_id]
            st['counts'][code] = st['counts'].get(code, 0) + 1
            hours = int(shift_defs.get(code, {}).get('hours', 0) or 0)
            if code == 'L':
                st['total_off_days'] += 1
            else:
                st['total_work_days'] += 1
                st['estimated_hours'] += hours

            att = attendance_map.get((p.officer_id, dt))
            has_attended = bool(att and att.departure_at)
            has_completed = bool(att and att.return_at)
            if code != 'L' and dt <= today:
                st['scheduled_until_today'] += 1
                if has_attended:
                    st['attended_count'] += 1

            cells.append({
                'personnel_id': p.id,
                'officer_id': p.officer_id,
                'officer_name': p.label_name,
                'is_current_user': bool(current_user and p.officer_id == current_user.id),
                'shift_code': code,
                'shift_name': shift_defs.get(code, {}).get('name', code),
                'shift_time': shift_defs.get(code, {}).get('time', '-'),
                'is_manual': bool(entry and entry.is_manual_override),
                'badge': SHIFT_BADGE_STYLES.get(code, SHIFT_BADGE_STYLES['L']),
                'has_attended': has_attended,
                'has_completed': has_completed,
                'attendance_shift': att.shift if att else '',
            })

        avoid_morning = bool(plan and getattr(plan, 'avoid_morning_on_weekdays', False))
        count_cells = []
        for c in active_all_codes:
            actual_val = row_counts.get(c, 0)
            target_val = None
            if has_shift_quotas and c in resolved_shift_quotas:
                target_val = 0 if (avoid_morning and c == 'P' and not is_weekend and not is_holiday) else resolved_shift_quotas[c]
            count_cells.append({
                'code': c,
                'count': actual_val,
                'target': target_val,
                'is_understaffed': bool(target_val is not None and actual_val < target_val),
            })

        rows.append({
            'date': dt,
            'date_iso': dt.isoformat(),
            'day_num': day,
            'day_name': day_name,
            'is_today': dt == today,
            'is_weekend': is_weekend,
            'is_holiday': is_holiday,
            'holiday_name': hol_info['name'] if hol_info else '',
            'holiday_category': hol_info['category'] if hol_info else '',
            'keterangan': keterangan,
            'cells': cells,
            'counts': row_counts,
            'count_list': [row_counts.get(c, 0) for c in active_all_codes],
            'count_cells': count_cells,
        })

    # Status per personel pada setiap Hari Libur Nasional di bulan ini
    for p in personnel_list:
        st = per_person_stats[p.officer_id]
        for h in holiday_list:
            entry = entries_map.get((p.officer_id, h['date']))
            code = entry.shift_code if entry else 'L'
            status_text = 'Libur' if code == 'L' else f'Masuk ({code})'
            st['holiday_statuses'].append({
                'date': h['date'],
                'short_label': h['short_label'],
                'holiday_name': h['name'],
                'shift_code': code,
                'status_text': status_text,
                'is_off': code == 'L',
            })

    # Susun baris footer per kolom (persis seperti CSV)
    footer_rows = []
    label_map = {
        'P': 'Total Shift Pagi (P)',
        'S': 'Total Shift Siang (S)',
        'M': 'Total Shift Malam (M)',
        'F1': 'Total Full time 1 (F1)',
        'F2': 'Total Full time 2 (F2)',
    }
    for code in active_work_codes:
        footer_rows.append({
            'key': f'shift_{code}',
            'label': label_map.get(code, f'Total Shift {code}'),
            'values': [per_person_stats[p.officer_id]['counts'].get(code, 0) for p in personnel_list],
            'row_class': 'bg-slate-50',
        })
    footer_rows.append({
        'key': 'total_work',
        'label': 'Total Hari Masuk',
        'values': [per_person_stats[p.officer_id]['total_work_days'] for p in personnel_list],
        'row_class': 'bg-blue-50/70 font-bold text-blue-900',
    })
    footer_rows.append({
        'key': 'total_off',
        'label': 'Total Hari Libur (L)',
        'values': [per_person_stats[p.officer_id]['total_off_days'] for p in personnel_list],
        'row_class': 'bg-slate-100/80 text-slate-700',
    })

    # Susun tabel Rekapitulasi Beban Kerja Personil
    workload_rows = []
    grand_totals = {
        'counts': {c: 0 for c in active_work_codes},
        'total_work_days': 0,
        'total_off_days': 0,
        'estimated_hours': 0,
        'scheduled_until_today': 0,
        'attended_count': 0,
    }
    for idx, p in enumerate(personnel_list, 1):
        st = per_person_stats[p.officer_id]
        work_counts_list = [st['counts'].get(c, 0) for c in active_work_codes]
        for c in active_work_codes:
            grand_totals['counts'][c] += st['counts'].get(c, 0)
        grand_totals['total_work_days'] += st['total_work_days']
        grand_totals['total_off_days'] += st['total_off_days']
        grand_totals['estimated_hours'] += st['estimated_hours']
        grand_totals['scheduled_until_today'] += st['scheduled_until_today']
        grand_totals['attended_count'] += st['attended_count']

        workload_rows.append({
            'no': idx,
            'personnel': p,
            'officer': p.officer,
            'name': p.label_name,
            'username': p.officer.username,
            'role': p.officer.role,
            'allowed_shifts_list': p.allowed_shifts_list,
            'effective_allowed_shifts': p.effective_allowed_shifts,
            'allowed_shifts_display': p.allowed_shifts_display,
            'is_current_user': bool(current_user and p.officer_id == current_user.id),
            'counts': st['counts'],
            'work_counts_list': work_counts_list,
            'total_work_days': st['total_work_days'],
            'total_off_days': st['total_off_days'],
            'estimated_hours': st['estimated_hours'],
            'holiday_statuses': st['holiday_statuses'],
            'scheduled_until_today': st['scheduled_until_today'],
            'attended_count': st['attended_count'],
        })
    grand_totals['work_counts_list'] = [grand_totals['counts'].get(c, 0) for c in active_work_codes]

    # Ringkasan jadwal milik user yang sedang login
    my_summary = None
    if current_user and current_user.id in per_person_stats:
        st = per_person_stats[current_user.id]
        my_today_entry = entries_map.get((current_user.id, today)) if (year == today.year and month == today.month) else None
        my_summary = {
            'personnel': st['personnel'],
            'counts': st['counts'],
            'total_work_days': st['total_work_days'],
            'total_off_days': st['total_off_days'],
            'estimated_hours': st['estimated_hours'],
            'attended_count': st['attended_count'],
            'scheduled_until_today': st['scheduled_until_today'],
            'today_code': my_today_entry.shift_code if my_today_entry else None,
            'today_info': shift_defs.get(my_today_entry.shift_code, {}) if my_today_entry else None,
        }

    # Daftar legend kode shift
    shift_legend = []
    for code in active_all_codes:
        info = shift_defs.get(code, {})
        shift_legend.append({
            'code': code,
            'name': info.get('name', code),
            'time': info.get('time', '-'),
            'hours': info.get('hours', 0),
            'badge': SHIFT_BADGE_STYLES.get(code, SHIFT_BADGE_STYLES['L']),
        })

    plan_title = (plan.title if plan and plan.title else build_default_title(year, month))
    if plan and plan.scheme_description:
        plan_subtitle = plan.scheme_description
    else:
        preset_key = plan.scheme_preset if plan else '3_shift_6_2'
        plan_subtitle = build_scheme_description(preset_key, len(personnel_list), ','.join(pattern_list))

    return {
        'plan': plan,
        'year': year,
        'month': month,
        'month_name': month_name,
        'month_short': month_short,
        'num_days': num_days,
        'today': today,
        'plan_title': plan_title,
        'plan_subtitle': plan_subtitle,
        'pattern_list': pattern_list,
        'pattern_str': ','.join(pattern_list),
        'plan_work_codes': plan_work_codes,
        'work_shift_codes': list(WORK_SHIFT_CODES),
        'shift_quotas': shift_quotas,
        'has_shift_quotas': has_shift_quotas,
        'shift_quotas_display': plan.get_shift_quotas_display() if plan else '',
        'resolved_shift_quotas': resolved_shift_quotas,
        'quota_total_per_day': sum(resolved_shift_quotas.values()),
        'active_code_headers': [
            {
                'code': c,
                'target': resolved_shift_quotas.get(c) if (has_shift_quotas and c in resolved_shift_quotas) else None,
            }
            for c in active_all_codes
        ],
        'shift_defs': shift_defs,
        'active_work_codes': active_work_codes,
        'active_all_codes': active_all_codes,
        'shift_legend': shift_legend,
        'personnel_list': personnel_list,
        'rows': rows,
        'footer_rows': footer_rows,
        'holiday_list': holiday_list,
        'workload_rows': workload_rows,
        'grand_totals': grand_totals,
        'my_summary': my_summary,
    }
