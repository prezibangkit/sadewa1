import math

CANVAS_WIDTH = 960
CANVAS_HEIGHT = 600


def generate_preset_layout(layout_type, capacity=30, options=None):
    """
    Menghasilkan struktur JSON denah ruang kelas (posisi meja, kursi, podium, papan tulis, pintu)
    secara otomatis sesuai tipe tata letak dan kapasitas kelas.

    Tipe yang didukung:
    - rows_columns: Baris & Kolom (Klasikal)
    - u_shape: Bentuk U
    - double_u_shape: Bentuk U Ganda (Inner & Outer U)
    - groups: Kelompok / Cluster
    - theater: Teater / Auditorium
    - boardroom: Rapat / Konferensi
    """
    options = options or {}
    try:
        cap = max(1, min(300, int(capacity or 30)))
    except (TypeError, ValueError):
        cap = 30

    norm_type = (layout_type or 'rows_columns').strip().lower()
    items = [
        {
            'id': 'board-1',
            'kind': 'whiteboard',
            'label': 'Papan Tulis / Layar',
            'x': 280,
            'y': 18,
            'w': 400,
            'h': 26,
            'rotation': 0,
            'seats': 0,
            'seat_side': 'none',
        },
        {
            'id': 'podium-1',
            'kind': 'podium',
            'label': 'Meja Instruktur',
            'x': 410,
            'y': 64,
            'w': 140,
            'h': 42,
            'rotation': 0,
            'seats': 1,
            'seat_side': 'top',
        },
        {
            'id': 'door-1',
            'kind': 'door',
            'label': 'Pintu',
            'x': 16,
            'y': 520,
            'w': 56,
            'h': 24,
            'rotation': 0,
            'seats': 0,
            'seat_side': 'none',
        },
    ]

    if norm_type == 'u_shape':
        seats_per_desk = max(1, min(4, int(options.get('seats_per_desk', 2) or 2)))
        desk_count = max(3, math.ceil(cap / seats_per_desk))
        # Bagi meja ke 3 sisi: kiri, bawah, kanan
        bottom_count = max(1, round(desk_count * 0.34))
        remaining = max(2, desk_count - bottom_count)
        left_count = math.ceil(remaining / 2)
        right_count = max(1, remaining - left_count)

        # Hitung batas area
        top_y = 148
        bottom_y = 472
        left_x = 128
        right_x = 776

        # Sisi Kiri (vertikal, kursi di kiri/luar)
        side_h = max(1, bottom_y - top_y - 20)
        left_step = side_h / max(1, left_count)
        desk_len = max(46, min(86, int(left_step - 10)))
        desk_idx = 1
        seats_left = cap

        for i in range(left_count):
            s = min(seats_per_desk, max(1, seats_left)) if seats_left > 0 else seats_per_desk
            seats_left -= s
            y = int(top_y + i * left_step + (left_step - desk_len) / 2)
            items.append({
                'id': f'desk-{desk_idx}',
                'kind': 'desk',
                'label': f'L{i + 1}',
                'x': left_x,
                'y': y,
                'w': 42,
                'h': desk_len,
                'rotation': 0,
                'seats': s,
                'seat_side': 'left',
            })
            desk_idx += 1

        # Sisi Bawah (horizontal, kursi di bawah/luar)
        bottom_span = (right_x - (left_x + 56)) - 12
        bottom_step = bottom_span / max(1, bottom_count)
        b_desk_w = max(54, min(104, int(bottom_step - 10)))
        for i in range(bottom_count):
            s = min(seats_per_desk, max(1, seats_left)) if seats_left > 0 else seats_per_desk
            seats_left -= s
            x = int(left_x + 56 + i * bottom_step + (bottom_step - b_desk_w) / 2)
            items.append({
                'id': f'desk-{desk_idx}',
                'kind': 'desk',
                'label': f'B{i + 1}',
                'x': x,
                'y': bottom_y,
                'w': b_desk_w,
                'h': 42,
                'rotation': 0,
                'seats': s,
                'seat_side': 'bottom',
            })
            desk_idx += 1

        # Sisi Kanan (vertikal, kursi di kanan/luar)
        right_step = side_h / max(1, right_count)
        r_desk_len = max(46, min(86, int(right_step - 10)))
        for i in range(right_count):
            s = min(seats_per_desk, max(1, seats_left)) if seats_left > 0 else seats_per_desk
            seats_left -= s
            y = int(top_y + i * right_step + (right_step - r_desk_len) / 2)
            items.append({
                'id': f'desk-{desk_idx}',
                'kind': 'desk',
                'label': f'R{i + 1}',
                'x': right_x,
                'y': y,
                'w': 42,
                'h': r_desk_len,
                'rotation': 0,
                'seats': s,
                'seat_side': 'right',
            })
            desk_idx += 1

    elif norm_type == 'double_u_shape':
        seats_per_desk = max(1, min(4, int(options.get('seats_per_desk', 2) or 2)))
        total_desks = max(6, math.ceil(cap / seats_per_desk))
        outer_desks = max(3, math.ceil(total_desks * 0.6))
        inner_desks = max(3, total_desks - outer_desks)

        desk_idx = 1
        seats_left = cap

        def _build_u(prefix, count, left_x, right_x, top_y, bottom_y):
            nonlocal desk_idx, seats_left
            b_cnt = max(1, round(count * 0.34))
            rem = max(2, count - b_cnt)
            l_cnt = math.ceil(rem / 2)
            r_cnt = max(1, rem - l_cnt)

            side_h = max(1, bottom_y - top_y - 16)
            l_step = side_h / max(1, l_cnt)
            l_len = max(40, min(74, int(l_step - 8)))
            for i in range(l_cnt):
                s = min(seats_per_desk, max(1, seats_left)) if seats_left > 0 else seats_per_desk
                seats_left -= s
                y = int(top_y + i * l_step + (l_step - l_len) / 2)
                items.append({
                    'id': f'desk-{desk_idx}',
                    'kind': 'desk',
                    'label': f'{prefix}L{i + 1}',
                    'x': left_x,
                    'y': y,
                    'w': 38,
                    'h': l_len,
                    'rotation': 0,
                    'seats': s,
                    'seat_side': 'left',
                })
                desk_idx += 1

            b_span = max(80, (right_x - (left_x + 48)) - 10)
            b_step = b_span / max(1, b_cnt)
            b_w = max(44, min(88, int(b_step - 8)))
            for i in range(b_cnt):
                s = min(seats_per_desk, max(1, seats_left)) if seats_left > 0 else seats_per_desk
                seats_left -= s
                x = int(left_x + 48 + i * b_step + (b_step - b_w) / 2)
                items.append({
                    'id': f'desk-{desk_idx}',
                    'kind': 'desk',
                    'label': f'{prefix}B{i + 1}',
                    'x': x,
                    'y': bottom_y,
                    'w': b_w,
                    'h': 38,
                    'rotation': 0,
                    'seats': s,
                    'seat_side': 'bottom',
                })
                desk_idx += 1

            r_step = side_h / max(1, r_cnt)
            r_len = max(40, min(74, int(r_step - 8)))
            for i in range(r_cnt):
                s = min(seats_per_desk, max(1, seats_left)) if seats_left > 0 else seats_per_desk
                seats_left -= s
                y = int(top_y + i * r_step + (r_step - r_len) / 2)
                items.append({
                    'id': f'desk-{desk_idx}',
                    'kind': 'desk',
                    'label': f'{prefix}R{i + 1}',
                    'x': right_x,
                    'y': y,
                    'w': 38,
                    'h': r_len,
                    'rotation': 0,
                    'seats': s,
                    'seat_side': 'right',
                })
                desk_idx += 1

        # Outer U
        _build_u('U1-', outer_desks, left_x=96, right_x=826, top_y=138, bottom_y=500)
        # Inner U
        _build_u('U2-', inner_desks, left_x=236, right_x=686, top_y=186, bottom_y=396)

    elif norm_type == 'groups':
        seats_per_group = max(2, min(10, int(options.get('seats_per_group', 6) or 6)))
        group_count = max(1, math.ceil(cap / seats_per_group))
        cols = min(group_count, max(2, math.ceil(math.sqrt(group_count * 1.4))))
        rows = max(1, math.ceil(group_count / cols))

        area_left = 78
        area_right = 882
        area_top = 148
        area_bottom = 548

        cell_w = (area_right - area_left) / cols
        cell_h = (area_bottom - area_top) / rows
        table_w = max(72, min(116, int(cell_w * 0.56)))
        table_h = max(62, min(92, int(cell_h * 0.50)))

        seats_left = cap
        for idx in range(group_count):
            r = idx // cols
            c = idx % cols
            cx = area_left + c * cell_w + cell_w / 2
            cy = area_top + r * cell_h + cell_h / 2
            s = min(seats_per_group, max(1, seats_left)) if seats_left > 0 else seats_per_group
            seats_left -= s
            items.append({
                'id': f'group-{idx + 1}',
                'kind': 'group_table',
                'label': f'Kelompok {idx + 1}',
                'x': int(cx - table_w / 2),
                'y': int(cy - table_h / 2),
                'w': table_w,
                'h': table_h,
                'rotation': 0,
                'seats': s,
                'seat_side': 'around',
            })

    elif norm_type == 'theater':
        cols = max(4, min(14, int(options.get('cols', 8) or 8)))
        rows = max(1, math.ceil(cap / cols))
        area_left = 96
        area_right = 864
        area_top = 152
        area_bottom = 548
        aisle_gap = 34 if cols >= 4 else 0
        usable_w = (area_right - area_left) - aisle_gap
        step_x = usable_w / cols
        step_y = (area_bottom - area_top) / max(1, rows)
        chair_size = max(24, min(36, int(min(step_x, step_y) * 0.65)))
        mid_col = cols // 2

        seat_num = 1
        for r in range(rows):
            for c in range(cols):
                if seat_num > cap:
                    break
                extra_x = aisle_gap if (aisle_gap and c >= mid_col) else 0
                x = int(area_left + c * step_x + extra_x + (step_x - chair_size) / 2)
                y = int(area_top + r * step_y + (step_y - chair_size) / 2)
                items.append({
                    'id': f'chair-{seat_num}',
                    'kind': 'chair',
                    'label': f'K{seat_num}',
                    'x': x,
                    'y': y,
                    'w': chair_size,
                    'h': chair_size,
                    'rotation': 0,
                    'seats': 1,
                    'seat_side': 'self',
                })
                seat_num += 1

    elif norm_type == 'boardroom':
        # Satu meja konferensi panjang di tengah dengan kursi di sisi kiri, kanan, dan ujung
        table_x = 340
        table_y = 156
        table_w = 280
        table_h = 340
        items.append({
            'id': 'boardroom-1',
            'kind': 'group_table',
            'label': 'Meja Konferensi',
            'x': table_x,
            'y': table_y,
            'w': table_w,
            'h': table_h,
            'rotation': 0,
            'seats': cap,
            'seat_side': 'around',
        })

    else:
        # Default: rows_columns (Baris & Kolom)
        norm_type = 'rows_columns'
        seats_per_desk = max(1, min(4, int(options.get('seats_per_desk', 2) or 2)))
        desk_count = max(1, math.ceil(cap / seats_per_desk))
        default_cols = 4 if desk_count >= 8 else max(2, min(4, desk_count))
        cols = max(1, min(8, int(options.get('cols', default_cols) or default_cols)))
        rows = max(1, math.ceil(desk_count / cols))

        area_left = 78
        area_right = 882
        area_top = 148
        area_bottom = 536

        aisle_gap = 36 if cols >= 2 and cols % 2 == 0 else 0
        usable_w = (area_right - area_left) - aisle_gap
        cell_w = usable_w / cols
        cell_h = (area_bottom - area_top) / max(1, rows)

        desk_w = max(58, min(118, int(cell_w * 0.78)))
        desk_h = max(32, min(46, int(cell_h * 0.42)))
        mid_col = cols // 2

        desk_idx = 1
        seats_left = cap
        for r in range(rows):
            for c in range(cols):
                if desk_idx > desk_count:
                    break
                s = min(seats_per_desk, max(1, seats_left)) if seats_left > 0 else seats_per_desk
                seats_left -= s
                extra_x = aisle_gap if (aisle_gap and c >= mid_col) else 0
                x = int(area_left + c * cell_w + extra_x + (cell_w - desk_w) / 2)
                y = int(area_top + r * cell_h + (cell_h - desk_h) / 2 - 6)
                items.append({
                    'id': f'desk-{desk_idx}',
                    'kind': 'desk',
                    'label': f'M{desk_idx}',
                    'x': x,
                    'y': y,
                    'w': desk_w,
                    'h': desk_h,
                    'rotation': 0,
                    'seats': s,
                    'seat_side': 'bottom',
                })
                desk_idx += 1

    return {
        'canvas_width': CANVAS_WIDTH,
        'canvas_height': CANVAS_HEIGHT,
        'layout_type': norm_type,
        'custom_layout_name': '',
        'grid_size': 10,
        'items': items,
    }


def count_layout_seats(layout_config):
    """Menghitung total kursi peserta (tidak termasuk meja instruktur/podium) pada layout JSON."""
    if not isinstance(layout_config, dict):
        return 0
    total = 0
    for item in layout_config.get('items', []) or []:
        if not isinstance(item, dict):
            continue
        kind = str(item.get('kind', '')).lower()
        if kind in ('whiteboard', 'door', 'podium'):
            continue
        try:
            seats = max(0, int(item.get('seats', 0) or 0))
        except (TypeError, ValueError):
            seats = 0
        total += seats
    return total


def sanitize_layout_config(raw_config, fallback_type='rows_columns', fallback_capacity=30):
    """Memvalidasi dan membersihkan payload JSON denah sebelum disimpan ke database."""
    if not isinstance(raw_config, dict):
        return generate_preset_layout(fallback_type, fallback_capacity)

    allowed_kinds = {'desk', 'group_table', 'chair', 'podium', 'whiteboard', 'door'}
    allowed_sides = {'top', 'bottom', 'left', 'right', 'around', 'self', 'none'}

    try:
        cw = max(400, min(2000, int(raw_config.get('canvas_width', CANVAS_WIDTH) or CANVAS_WIDTH)))
    except (TypeError, ValueError):
        cw = CANVAS_WIDTH
    try:
        ch = max(300, min(1400, int(raw_config.get('canvas_height', CANVAS_HEIGHT) or CANVAS_HEIGHT)))
    except (TypeError, ValueError):
        ch = CANVAS_HEIGHT

    layout_type = str(raw_config.get('layout_type', fallback_type) or fallback_type).strip().lower()
    if layout_type not in ('rows_columns', 'u_shape', 'double_u_shape', 'groups', 'theater', 'boardroom', 'custom'):
        layout_type = 'custom'

    custom_layout_name = str(raw_config.get('custom_layout_name') or '').strip()[:80]
    if layout_type != 'custom':
        custom_layout_name = ''

    clean_items = []
    raw_items = raw_config.get('items', [])
    if isinstance(raw_items, list):
        for idx, item in enumerate(raw_items[:300]):
            if not isinstance(item, dict):
                continue
            kind = str(item.get('kind', 'desk')).strip().lower()
            if kind not in allowed_kinds:
                kind = 'desk'
            seat_side = str(item.get('seat_side', 'bottom')).strip().lower()
            if seat_side not in allowed_sides:
                seat_side = 'bottom'
            try:
                x = max(0, min(cw - 20, int(round(float(item.get('x', 40))))))
                y = max(0, min(ch - 20, int(round(float(item.get('y', 40))))))
                w = max(20, min(600, int(round(float(item.get('w', 70))))))
                h = max(18, min(500, int(round(float(item.get('h', 40))))))
                rotation = int(round(float(item.get('rotation', 0)))) % 360
                seats = max(0, min(60, int(item.get('seats', 0) or 0)))
            except (TypeError, ValueError):
                continue

            item_id = str(item.get('id') or f'{kind}-{idx + 1}')[:40]
            label = str(item.get('label') or '')[:40]
            clean_items.append({
                'id': item_id,
                'kind': kind,
                'label': label,
                'x': x,
                'y': y,
                'w': w,
                'h': h,
                'rotation': rotation,
                'seats': seats,
                'seat_side': seat_side,
            })

    return {
        'canvas_width': cw,
        'canvas_height': ch,
        'layout_type': layout_type,
        'custom_layout_name': custom_layout_name,
        'grid_size': max(5, min(40, int(raw_config.get('grid_size', 10) or 10))),
        'items': clean_items,
    }
