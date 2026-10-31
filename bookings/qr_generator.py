"""
Generator QR Code (ISO/IEC 18004) murni menggunakan Python & Pillow (tanpa dependensi eksternal/internet).
Digunakan untuk membuat gambar PNG QR Code tautan khusus peserta Diklat Training Officer (TO).
"""
from io import BytesIO
from PIL import Image


# Tabel kapasitas Version 1..6 (Error Correction Level L = 01)
# (version, size, total_data_codewords, ec_codewords_per_block, num_blocks, alignment_coords)
QR_VERSIONS_L = [
    (1, 21, 19, 7, 1, []),
    (2, 25, 34, 10, 1, [6, 18]),
    (3, 29, 55, 15, 1, [6, 22]),
    (4, 33, 80, 20, 1, [6, 26]),
    (5, 37, 108, 26, 1, [6, 30]),
    (6, 41, 136, 18, 2, [6, 34]),
]


def _gf_init():
    exp = [0] * 512
    log = [0] * 256
    x = 1
    for i in range(255):
        exp[i] = x
        log[x] = i
        x <<= 1
        if x & 0x100:
            x ^= 0x11D
    for i in range(255, 512):
        exp[i] = exp[i - 255]
    return exp, log


GF_EXP, GF_LOG = _gf_init()


def _gf_mul(a, b):
    if a == 0 or b == 0:
        return 0
    return GF_EXP[GF_LOG[a] + GF_LOG[b]]


def _rs_generator_poly(degree):
    g = [1]
    for i in range(degree):
        nxt = [0] * (len(g) + 1)
        factor = GF_EXP[i]
        for j, coeff in enumerate(g):
            nxt[j] ^= coeff
            nxt[j + 1] ^= _gf_mul(coeff, factor)
        g = nxt
    return g


def _rs_encode(data_bytes, ec_len):
    gen = _rs_generator_poly(ec_len)
    reg = [0] * ec_len
    for b in data_bytes:
        factor = b ^ reg[0]
        reg = reg[1:] + [0]
        if factor != 0:
            for i in range(ec_len):
                reg[i] ^= _gf_mul(gen[i + 1], factor)
    return reg


def _encode_data_codewords(payload_bytes, total_data_cw):
    bits = []

    def add_bits(val, length):
        for i in range(length - 1, -1, -1):
            bits.append((val >> i) & 1)

    # Mode indicator: Byte mode (0100)
    add_bits(0b0100, 4)
    # Character count indicator (8 bits untuk Version 1..9)
    add_bits(len(payload_bytes), 8)
    for b in payload_bytes:
        add_bits(b, 8)

    max_bits = total_data_cw * 8
    terminator_len = min(4, max_bits - len(bits))
    add_bits(0, terminator_len)

    while len(bits) % 8 != 0:
        bits.append(0)

    codewords = []
    for i in range(0, len(bits), 8):
        byte_val = 0
        for bit in bits[i:i + 8]:
            byte_val = (byte_val << 1) | bit
        codewords.append(byte_val)

    pad_bytes = [0xEC, 0x11]
    pad_idx = 0
    while len(codewords) < total_data_cw:
        codewords.append(pad_bytes[pad_idx % 2])
        pad_idx += 1

    return codewords


def _compute_format_bits(ec_level_bits, mask_id):
    data = (ec_level_bits << 3) | mask_id
    rem = data << 10
    for i in range(14, 9, -1):
        if (rem >> i) & 1:
            rem ^= (0x537 << (i - 10))
    return ((data << 10) | rem) ^ 0x5412


def _mask_Bit(mask_id, r, c):
    if mask_id == 0:
        return (r + c) % 2 == 0
    if mask_id == 1:
        return r % 2 == 0
    if mask_id == 2:
        return c % 3 == 0
    if mask_id == 3:
        return (r + c) % 3 == 0
    if mask_id == 4:
        return ((r // 2) + (c // 3)) % 2 == 0
    if mask_id == 5:
        return ((r * c) % 2 + (r * c) % 3) == 0
    if mask_id == 6:
        return (((r * c) % 2 + (r * c) % 3) % 2) == 0
    return (((r + c) % 2 + (r * c) % 3) % 2) == 0


def build_qr_matrix(text):
    payload = text.encode('utf-8')
    selected = None
    for spec in QR_VERSIONS_L:
        ver, size, total_data_cw, ec_cw, num_blocks, align_coords = spec
        if len(payload) + 2 <= total_data_cw:
            selected = spec
            break
    if selected is None:
        selected = QR_VERSIONS_L[-1]
        payload = payload[:selected[2] - 2]

    ver, size, total_data_cw, ec_cw, num_blocks, align_coords = selected
    data_cw = _encode_data_codewords(payload, total_data_cw)

    if num_blocks == 1:
        ec_bytes = _rs_encode(data_cw, ec_cw)
        final_codewords = data_cw + ec_bytes
    else:
        block_size = total_data_cw // num_blocks
        blocks_data = []
        blocks_ec = []
        for b_idx in range(num_blocks):
            chunk = data_cw[b_idx * block_size:(b_idx + 1) * block_size]
            blocks_data.append(chunk)
            blocks_ec.append(_rs_encode(chunk, ec_cw))
        final_codewords = []
        for i in range(block_size):
            for b_idx in range(num_blocks):
                final_codewords.append(blocks_data[b_idx][i])
        for i in range(ec_cw):
            for b_idx in range(num_blocks):
                final_codewords.append(blocks_ec[b_idx][i])

    matrix = [[0] * size for _ in range(size)]
    is_func = [[False] * size for _ in range(size)]

    def set_func(r, c, val):
        if 0 <= r < size and 0 <= c < size:
            matrix[r][c] = 1 if val else 0
            is_func[r][c] = True

    def place_finder(top_r, left_c):
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = top_r + dr, left_c + dc
                if 0 <= r < size and 0 <= c < size:
                    if 0 <= dr <= 6 and 0 <= dc <= 6:
                        on_border = (dr in (0, 6) or dc in (0, 6))
                        in_center = (2 <= dr <= 4 and 2 <= dc <= 4)
                        set_func(r, c, on_border or in_center)
                    else:
                        set_func(r, c, False)

    place_finder(0, 0)
    place_finder(0, size - 7)
    place_finder(size - 7, 0)

    # Timing patterns
    for i in range(8, size - 8):
        set_func(6, i, i % 2 == 0)
        set_func(i, 6, i % 2 == 0)

    # Alignment patterns
    for ar in align_coords:
        for ac in align_coords:
            if is_func[ar][ac]:
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    dist = max(abs(dr), abs(dc))
                    set_func(ar + dr, ac + dc, dist in (0, 2))

    # Dark module & Reserve format info areas
    set_func(size - 8, 8, True)
    for i in range(9):
        if i != 6:
            if not is_func[8][i]:
                set_func(8, i, False)
            if not is_func[i][8]:
                set_func(i, 8, False)
    for i in range(8):
        if not is_func[8][size - 1 - i]:
            set_func(8, size - 1 - i, False)
    for i in range(7):
        if not is_func[size - 1 - i][8]:
            set_func(size - 1 - i, 8, False)

    # Bit stream dari final_codewords
    bit_stream = []
    for cw in final_codewords:
        for i in range(7, -1, -1):
            bit_stream.append((cw >> i) & 1)

    bit_idx = 0
    upward = True
    col = size - 1
    while col > 0:
        if col == 6:
            col -= 1
        row_iter = range(size - 1, -1, -1) if upward else range(size)
        for r in row_iter:
            for dc in (0, -1):
                c = col + dc
                if not is_func[r][c]:
                    bit = bit_stream[bit_idx] if bit_idx < len(bit_stream) else 0
                    bit_idx += 1
                    matrix[r][c] = bit
        upward = not upward
        col -= 2

    # Gunakan Mask 0 dan tulis Format Info (EC Level L = 0b01)
    mask_id = 0
    for r in range(size):
        for c in range(size):
            if not is_func[r][c] and _mask_Bit(mask_id, r, c):
                matrix[r][c] ^= 1

    fmt = _compute_format_bits(0b01, mask_id)
    # Tulis bit format info ke sekitar finder
    fmt_bits = [(fmt >> i) & 1 for i in range(15)]  # bit 0..14

    # Top-left horizontal (bit 14..8) & vertical (bit 7..0)
    tl_horiz_cols = [0, 1, 2, 3, 4, 5, 7, 8]
    for idx, c in enumerate(tl_horiz_cols):
        matrix[8][c] = fmt_bits[14 - idx]

    tl_vert_rows = [7, 5, 4, 3, 2, 1, 0]
    for idx, r in enumerate(tl_vert_rows):
        matrix[r][8] = fmt_bits[6 - idx]

    # Bottom-left vertical (bit 14..8)
    for i in range(7):
        matrix[size - 1 - i][8] = fmt_bits[14 - i]

    # Top-right horizontal (bit 7..0)
    for i in range(8):
        matrix[8][size - 8 + i] = fmt_bits[7 - i]

    return matrix


def generate_qr_png_bytes(text, box_size=8, border=4):
    matrix = build_qr_matrix(text)
    size = len(matrix)
    total_modules = size + border * 2
    img_px = total_modules * box_size

    img = Image.new('RGB', (img_px, img_px), color=(255, 255, 255))
    pixels = img.load()

    for r in range(size):
        for c in range(size):
            if matrix[r][c]:
                y0 = (r + border) * box_size
                x0 = (c + border) * box_size
                for dy in range(box_size):
                    for dx in range(box_size):
                        pixels[x0 + dx, y0 + dy] = (15, 23, 42)

    buf = BytesIO()
    img.save(buf, format='PNG')
    return buf.getvalue()
