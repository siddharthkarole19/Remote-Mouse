"""Pure-Python QR Code generator (Byte mode, ECC Level M, Versions 1-6)."""

from __future__ import annotations

# (data_codewords, ecc_per_block, num_blocks, alignment_positions)
_VERSION_SPECS: dict[int, tuple[int, int, int, list[int]]] = {
    1: (16, 10, 1, []),
    2: (28, 16, 1, [6, 18]),
    3: (44, 26, 1, [6, 22]),
    4: (64, 18, 2, [6, 26]),
    5: (86, 24, 2, [6, 30]),
    6: (108, 16, 4, [6, 34]),
}

# GF(256) log/exp tables with primitive polynomial 0x11D
_GF_EXP = [0] * 512
_GF_LOG = [0] * 256
_x = 1
for _i in range(255):
    _GF_EXP[_i] = _x
    _GF_LOG[_x] = _i
    _x <<= 1
    if _x & 0x100:
        _x ^= 0x11D
for _i in range(255, 512):
    _GF_EXP[_i] = _GF_EXP[_i - 255]


def _gf_mul(a: int, b: int) -> int:
    if a == 0 or b == 0:
        return 0
    return _GF_EXP[_GF_LOG[a] + _GF_LOG[b]]


def _rs_generator_poly(degree: int) -> list[int]:
    poly = [1]
    for i in range(degree):
        # Multiply poly by (x - alpha^i) in GF(256)
        root = _GF_EXP[i]
        nxt = [0] * (len(poly) + 1)
        for j, coeff in enumerate(poly):
            nxt[j] ^= coeff
            nxt[j + 1] ^= _gf_mul(coeff, root)
        poly = nxt
    return poly


def _rs_encode(data: list[int], ecc_count: int) -> list[int]:
    gen = _rs_generator_poly(ecc_count)
    res = data + [0] * ecc_count
    for i in range(len(data)):
        factor = res[i]
        if factor != 0:
            for j in range(1, len(gen)):
                res[i + j] ^= _gf_mul(gen[j], factor)
    return res[len(data) :]


def _select_version(byte_len: int) -> int:
    # Byte mode header: 4 bits mode + 8 bits count = 12 bits; plus 4-bit terminator = 16 bits
    for version, (data_cw, _, _, _) in _VERSION_SPECS.items():
        if byte_len + 2 <= data_cw:
            return version
    raise ValueError(f"Payload too long ({byte_len} bytes) for QR versions 1-6")


def _encode_data_bits(payload: bytes, version: int) -> list[int]:
    data_cw, ecc_per_block, num_blocks, _ = _VERSION_SPECS[version]
    bits: list[int] = []

    def push_bits(val: int, count: int) -> None:
        for shift in range(count - 1, -1, -1):
            bits.append((val >> shift) & 1)

    # Mode 0100 (Byte), char count (8 bits for V1-V9)
    push_bits(0b0100, 4)
    push_bits(len(payload), 8)
    for b in payload:
        push_bits(b, 8)

    total_data_bits = data_cw * 8
    terminator = min(4, total_data_bits - len(bits))
    push_bits(0, terminator)
    while len(bits) % 8 != 0:
        bits.append(0)

    pad_bytes = (0xEC, 0x11)
    pad_idx = 0
    while len(bits) < total_data_bits:
        push_bits(pad_bytes[pad_idx % 2], 8)
        pad_idx += 1

    codewords = [
        int("".join(str(b) for b in bits[i : i + 8]), 2)
        for i in range(0, len(bits), 8)
    ]

    # Split into equal-sized blocks (true for V1-V6 Level M)
    block_size = data_cw // num_blocks
    data_blocks: list[list[int]] = []
    ecc_blocks: list[list[int]] = []
    for i in range(num_blocks):
        blk = codewords[i * block_size : (i + 1) * block_size]
        data_blocks.append(blk)
        ecc_blocks.append(_rs_encode(blk, ecc_per_block))

    interleaved: list[int] = []
    for col in range(block_size):
        for blk in data_blocks:
            interleaved.append(blk[col])
    for col in range(ecc_per_block):
        for blk in ecc_blocks:
            interleaved.append(blk[col])

    out_bits: list[int] = []
    for cw in interleaved:
        for shift in range(7, -1, -1):
            out_bits.append((cw >> shift) & 1)
    # Remainder bits for V2-V6 is 7 bits
    if version >= 2:
        out_bits.extend([0] * 7)
    return out_bits


def _format_bits(mask_id: int) -> int:
    # ECC Level M = 00
    data = (0b00 << 3) | (mask_id & 0b111)
    rem = data << 10
    gen = 0x537
    for bit in range(14, 9, -1):
        if (rem >> bit) & 1:
            rem ^= gen << (bit - 10)
    return ((data << 10) | rem) ^ 0x5412


def _mask_condition(mask_id: int, r: int, c: int) -> bool:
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
        return ((r * c) % 2) + ((r * c) % 3) == 0
    if mask_id == 6:
        return (((r * c) % 2) + ((r * c) % 3)) % 2 == 0
    return (((r + c) % 2) + ((r * c) % 3)) % 2 == 0


def _build_base_matrix(version: int) -> tuple[list[list[bool]], list[list[bool]]]:
    size = 17 + 4 * version
    modules = [[False] * size for _ in range(size)]
    is_func = [[False] * size for _ in range(size)]

    def set_func(r: int, c: int, val: bool) -> None:
        if 0 <= r < size and 0 <= c < size:
            modules[r][c] = val
            is_func[r][c] = True

    def place_finder(top: int, left: int) -> None:
        for dr in range(-1, 8):
            for dc in range(-1, 8):
                r, c = top + dr, left + dc
                if 0 <= r < size and 0 <= c < size:
                    in_outer = 0 <= dr <= 6 and 0 <= dc <= 6
                    on_border = dr in (0, 6) or dc in (0, 6)
                    in_center = 2 <= dr <= 4 and 2 <= dc <= 4
                    set_func(r, c, in_outer and (on_border or in_center))

    place_finder(0, 0)
    place_finder(0, size - 7)
    place_finder(size - 7, 0)

    # Alignment patterns
    _, _, _, align_pos = _VERSION_SPECS[version]
    for r in align_pos:
        for c in align_pos:
            if (r == 6 and c == 6) or (r == 6 and c == size - 7) or (r == size - 7 and c == 6):
                continue
            for dr in range(-2, 3):
                for dc in range(-2, 3):
                    val = abs(dr) == 2 or abs(dc) == 2 or (dr == 0 and dc == 0)
                    set_func(r + dr, c + dc, val)

    # Timing patterns
    for i in range(8, size - 8):
        val = i % 2 == 0
        set_func(6, i, val)
        set_func(i, 6, val)

    # Dark module & reserve format info areas
    set_func(size - 8, 8, True)
    for i in range(9):
        if i != 6:
            is_func[8][i] = True
            is_func[i][8] = True
    for i in range(8):
        is_func[8][size - 1 - i] = True
        if i < 7:
            is_func[size - 1 - i][8] = True

    return modules, is_func


def _apply_format(modules: list[list[bool]], mask_id: int) -> None:
    size = len(modules)
    fmt = _format_bits(mask_id)
    for i in range(15):
        bit = bool((fmt >> i) & 1)

        # Copy 1: top-left vertical (bits 0..7) + top-right horizontal (bits 8..14)
        if i < 6:
            modules[i][8] = bit
        elif i < 8:
            modules[i + 1][8] = bit
        else:
            modules[8][size - 15 + i] = bit

        # Copy 2: bottom-left vertical (bits 0..6) + top-left horizontal (bits 7..14)
        if i < 7:
            modules[size - 1 - i][8] = bit
        elif i < 9:
            modules[8][15 - i] = bit
        else:
            modules[8][14 - i] = bit


def _penalty_score(modules: list[list[bool]]) -> int:
    size = len(modules)
    score = 0

    # Rule 1: 5+ consecutive same-color modules in rows/cols
    for r in range(size):
        run = 1
        for c in range(1, size):
            if modules[r][c] == modules[r][c - 1]:
                run += 1
            else:
                if run >= 5:
                    score += 3 + (run - 5)
                run = 1
        if run >= 5:
            score += 3 + (run - 5)
    for c in range(size):
        run = 1
        for r in range(1, size):
            if modules[r][c] == modules[r - 1][c]:
                run += 1
            else:
                if run >= 5:
                    score += 3 + (run - 5)
                run = 1
        if run >= 5:
            score += 3 + (run - 5)

    # Rule 2: 2x2 blocks
    for r in range(size - 1):
        for c in range(size - 1):
            v = modules[r][c]
            if modules[r][c + 1] == v and modules[r + 1][c] == v and modules[r + 1][c + 1] == v:
                score += 3

    # Rule 4: proportion of dark modules
    dark = sum(1 for row in modules for cell in row if cell)
    pct = (dark * 100) // (size * size)
    score += (abs(pct - 50) // 5) * 10
    return score


def generate_qr_matrix(text: str) -> list[list[bool]]:
    """Generate a QR code boolean matrix (True = dark module) for `text`."""
    payload = text.encode("utf-8")
    version = _select_version(len(payload))
    data_bits = _encode_data_bits(payload, version)
    base_modules, is_func = _build_base_matrix(version)
    size = len(base_modules)

    # Place data bits in zig-zag order
    bit_idx = 0
    col = size - 1
    upward = True
    while col > 0:
        if col == 6:
            col -= 1
        rows = range(size - 1, -1, -1) if upward else range(size)
        for r in rows:
            for dc in (0, -1):
                c = col + dc
                if not is_func[r][c]:
                    bit = bool(data_bits[bit_idx]) if bit_idx < len(data_bits) else False
                    base_modules[r][c] = bit
                    bit_idx += 1
        upward = not upward
        col -= 2

    best_matrix: list[list[bool]] | None = None
    best_score = 10**9

    for mask_id in range(8):
        cand = [row[:] for row in base_modules]
        for r in range(size):
            for c in range(size):
                if not is_func[r][c] and _mask_condition(mask_id, r, c):
                    cand[r][c] = not cand[r][c]
        _apply_format(cand, mask_id)
        sc = _penalty_score(cand)
        if sc < best_score:
            best_score = sc
            best_matrix = cand

    assert best_matrix is not None
    return best_matrix
