"""
Pure-Python QR Code generator (ISO/IEC 18004, Byte Mode, ECC Level L, Versions 1..5)
exporting directly to inline SVG.

Why local and zero-dependency?
1. Never leaks the LAN pairing URL/token to third-party QR Code APIs.
2. Requires zero extra pip packages on immutable SteamOS.
"""

from __future__ import annotations

# Capacities for ECC Level L (all using a single Reed-Solomon block):
# version -> (size, data_codewords, ec_codewords, alignment_centers)
_VERSION_SPECS: dict[int, tuple[int, int, int, list[int]]] = {
    1: (21, 19, 7, []),
    2: (25, 34, 10, [6, 18]),
    3: (29, 55, 15, [6, 22]),
    4: (33, 80, 20, [6, 26]),
    5: (37, 108, 26, [6, 30]),
}

# GF(256) lookup tables with primitive polynomial 0x11D
_GF_EXP = [0] * 512
_GF_LOG = [0] * 256


def _init_gf() -> None:
    x = 1
    for i in range(255):
        _GF_EXP[i] = x
        _GF_LOG[x] = i
        x <<= 1
        if x & 0x100:
            x ^= 0x11D
    for i in range(255, 512):
        _GF_EXP[i] = _GF_EXP[i - 255]


_init_gf()


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]


def _rs_generator_poly(degree: int) -> list[int]:
    poly = [1]
    for i in range(degree):
        next_poly = [0] * (len(poly) + 1)
        root = _GF_EXP[i]
        for j, coeff in enumerate(poly):
            next_poly[j] ^= coeff
            next_poly[j + 1] ^= _gf_mul(coeff, root)
        poly = next_poly
    return poly


def _rs_remainder(data: list[int], ec_len: int) -> list[int]:
    gen = _rs_generator_poly(ec_len)
    rem = [0] * ec_len
    for byte in data:
        factor = byte ^ rem.pop(0)
        rem.append(0)
        if factor != 0:
            for i in range(ec_len):
                rem[i] ^= _gf_mul(gen[i + 1], factor)
    return rem


def _pick_version(payload_len: int) -> int:
    for ver, (_, data_cw, _, _) in _VERSION_SPECS.items():
        # 4 bits mode + 8 bits length = 1.5 bytes -> fits payload_len <= data_cw - 2
        if payload_len <= data_cw - 2:
            return ver
    raise ValueError(f"URL too long for QR Version 1..5 ({payload_len} bytes).")


def _encode_data_codewords(payload: bytes, data_cw: int) -> list[int]:
    bits: list[int] = []

    def push_bits(val: int, count: int) -> None:
        for i in range(count - 1, -1, -1):
            bits.append((val >> i) & 1)

    push_bits(0b0100, 4)  # Byte mode
    push_bits(len(payload), 8)
    for b in payload:
        push_bits(b, 8)

    capacity_bits = data_cw * 8
    terminator = min(4, capacity_bits - len(bits))
    push_bits(0, terminator)
    while len(bits) % 8 != 0:
        bits.append(0)

    codewords: list[int] = []
    for i in range(0, len(bits), 8):
        byte_val = 0
        for bit in bits[i : i + 8]:
            byte_val = (byte_val << 1) | bit
        codewords.append(byte_val)

    pad_bytes = [0xEC, 0x11]
    idx = 0
    while len(codewords) < data_cw:
        codewords.append(pad_bytes[idx % 2])
        idx += 1

    return codewords


def _format_bits_level_l(mask_id: int) -> int:
    data = (0b01 << 3) | mask_id  # 01 = ECC Level L
    rem = data << 10
    for i in range(14, 9, -1):
        if (rem >> i) & 1:
            rem ^= 0x537 << (i - 10)
    return ((data << 10) | rem) ^ 0x5412


def _mask_bit(mask_id: int, r: int, c: int) -> bool:
    if mask_id == 0:
        return (r + c) % 2 == 0
    if mask_id == 1:
        return r % 2 == 0
    if mask_id == 2:
        return c % 3 == 0
    if mask_id == 3:
        return (r + c) % 3 == 0
    if mask_id == 4:
        return (r // 2 + c // 3) % 2 == 0
    if mask_id == 5:
        return (r * c) % 2 + (r * c) % 3 == 0
    if mask_id == 6:
        return ((r * c) % 2 + (r * c) % 3) % 2 == 0
    return ((r + c) % 2 + (r * c) % 3) % 2 == 0


def build_qr_matrix(text: str) -> list[list[bool]]:
    payload = text.encode("utf-8")
    ver = _pick_version(len(payload))
    size, data_cw, ec_cw, align_centers = _VERSION_SPECS[ver]

    data_bytes = _encode_data_codewords(payload, data_cw)
    ec_bytes = _rs_remainder(data_bytes, ec_cw)
    all_codewords = data_bytes + ec_bytes

    bit_stream: list[int] = []
    for cw in all_codewords:
        for i in range(7, -1, -1):
            bit_stream.append((cw >> i) & 1)
    if ver >= 2:
        bit_stream.extend([0] * 7)

    modules = [[False] * size for _ in range(size)]
    is_func = [[False] * size for _ in range(size)]

    def set_func(r: int, c: int, dark: bool) -> None:
        if 0 <= r < size and 0 <= c < size:
            modules[r][c] = dark
            is_func[r][c] = True

    def place_finder(top: int, left: int) -> None:
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                rr, cc = top + dr, left + dc
                if 0 <= rr < size and 0 <= cc < size:
                    in_outer = 0 <= dr <= 6 and 0 <= dc <= 6
                    on_border = dr in (0, 6) or dc in (0, 6)
                    in_core = 2 <= dr <= 4 and 2 <= dc <= 4
                    set_func(rr, cc, in_outer and (on_border or in_core))

    place_finder(0, 0)
    place_finder(0, size - 7)
    place_finder(size - 7, 0)

    # Timing patterns
    for i in range(8, size - 8):
        set_func(6, i, i % 2 == 0)
        set_func(i, 6, i % 2 == 0)

    # Alignment patterns
    for ar in align_centers:
        for ac in align_centers:
            if (ar == 6 and ac == 6) or (ar == 6 and ac == size - 7) or (ar == size - 7 and ac == 6):
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    dark = max(abs(dr), abs(dc)) in (0, 2)
                    set_func(ar + dr, ac + dc, dark)

    # Dark module + Format Info area reservation
    set_func(size - 8, 8, True)
    for i in range(9):
        if i != 6:
            if not is_func[8][i]:
                set_func(8, i, False)
            if not is_func[i][8]:
                set_func(i, 8, False)
    for i in range(8):
        set_func(8, size - 1 - i, False)
    for i in range(7):
        set_func(size - 1 - i, 8, False)

    # Zig-zag data bit placement
    bit_idx = 0
    upward = True
    col = size - 1
    while col > 0:
        if col == 6:
            col -= 1
        row_iter = range(size - 1, -1, -1) if upward else range(size)
        for row in row_iter:
            for dc in (0, -1):
                cc = col + dc
                if not is_func[row][cc]:
                    dark = bool(bit_stream[bit_idx]) if bit_idx < len(bit_stream) else False
                    modules[row][cc] = dark
                    bit_idx += 1
        upward = not upward
        col -= 2

    # Evaluate mask with lowest run/block penalty score
    best_mask = 0
    best_grid = modules
    best_score = 10**9

    for mask_id in range(8):
        candidate = [row[:] for row in modules]
        for r in range(size):
            for c in range(size):
                if not is_func[r][c] and _mask_bit(mask_id, r, c):
                    candidate[r][c] = not candidate[r][c]
        _write_format_bits(candidate, size, mask_id)
        score = _penalty_score(candidate, size)
        if score < best_score:
            best_score = score
            best_mask = mask_id
            best_grid = candidate

    _write_format_bits(best_grid, size, best_mask)
    return best_grid


def _write_format_bits(grid: list[list[bool]], size: int, mask_id: int) -> None:
    fmt = _format_bits_level_l(mask_id)

    def bit(i: int) -> bool:
        return bool((fmt >> i) & 1)

    top_left_coords = [
        (8, 0), (8, 1), (8, 2), (8, 3), (8, 4), (8, 5), (8, 7), (8, 8),
        (7, 8), (5, 8), (4, 8), (3, 8), (2, 8), (1, 8), (0, 8),
    ]
    for idx, (r, c) in enumerate(top_left_coords):
        grid[r][c] = bit(14 - idx)

    for i in range(7):
        grid[size - 1 - i][8] = bit(14 - i)
    for i in range(8):
        grid[8][size - 8 + i] = bit(7 - i)


def _penalty_score(grid: list[list[bool]], size: int) -> int:
    penalty = 0
    # Rule 1: 5+ consecutive same-color modules in a row/column
    for r in range(size):
        run_len = 1
        for c in range(1, size):
            if grid[r][c] == grid[r][c - 1]:
                run_len += 1
                if run_len == 5:
                    penalty += 3
                elif run_len > 5:
                    penalty += 1
            else:
                run_len = 1
    for c in range(size):
        run_len = 1
        for r in range(1, size):
            if grid[r][c] == grid[r - 1][c]:
                run_len += 1
                if run_len == 5:
                    penalty += 3
                elif run_len > 5:
                    penalty += 1
            else:
                run_len = 1
    # Rule 2: 2x2 same-color blocks
    for r in range(size - 1):
        for c in range(size - 1):
            val = grid[r][c]
            if grid[r][c + 1] == val and grid[r + 1][c] == val and grid[r + 1][c + 1] == val:
                penalty += 3
    return penalty


def generate_qr_svg_parts(text: str, quiet_zone: int = 4) -> tuple[str, int]:
    """
    Returns (svg_path_d, viewbox_size) so React can render a native <svg> DOM element
    directly without relying on <img src="data:image/svg+xml..." /> (immune to Steam CEF CSP).
    """
    matrix = build_qr_matrix(text)
    size = len(matrix)
    total = size + quiet_zone * 2

    rects: list[str] = []
    for r, row in enumerate(matrix):
        for c, dark in enumerate(row):
            if dark:
                rects.append(f"M{c + quiet_zone},{r + quiet_zone}h1v1h-1z")

    return "".join(rects), total


def generate_qr_svg_data_uri(text: str, quiet_zone: int = 4) -> str:
    """
    Generates an SVG data URI ('data:image/svg+xml;utf8,...') ready for <img src=... />
    in Decky Loader's React UI, with high contrast for Deck or TV screens.
    """
    from urllib.parse import quote

    path_d, total = generate_qr_svg_parts(text, quiet_zone=quiet_zone)
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total} {total}" '
        f'shape-rendering="crispEdges">'
        f'<rect width="{total}" height="{total}" fill="#ffffff" rx="1.5"/>'
        f'<path d="{path_d}" fill="#0e141b"/>'
        f"</svg>"
    )
    return "data:image/svg+xml;utf8," + quote(svg)
