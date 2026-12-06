"""Tests for pure-Python QR code generator."""

from __future__ import annotations

import pytest

from server.qr_gen import generate_qr_matrix


def _has_finder_at(matrix: list[list[bool]], top: int, left: int) -> bool:
    for dr in range(7):
        for dc in range(7):
            expected = (
                dr in (0, 6)
                or dc in (0, 6)
                or (2 <= dr <= 4 and 2 <= dc <= 4)
            )
            if matrix[top + dr][left + dc] != expected:
                return False
    return True


def test_qr_matrix_structure_and_versions():
    for url in [
        "http://192.168.1.5:8765/",
        "http://192.168.100.123:8765/?pin=4821",
        "http://192.168.100.123:8765/?pin=4821&extra=remote-mouse-desktop-client",
    ]:
        m = generate_qr_matrix(url)
        n = len(m)
        assert n >= 21 and (n - 17) % 4 == 0
        assert all(len(row) == n for row in m)
        assert _has_finder_at(m, 0, 0)
        assert _has_finder_at(m, 0, n - 7)
        assert _has_finder_at(m, n - 7, 0)
        # Dark module
        assert m[n - 8][8] is True
        # Format info copies must match each other bit-for-bit
        copy1 = (
            [m[r][8] for r in range(6)]
            + [m[7][8], m[8][8]]
            + [m[8][n - 7 + k] for k in range(7)]
        )
        copy2 = (
            [m[n - 1 - k][8] for k in range(7)]
            + [m[8][8], m[8][7]]
            + [m[8][5 - k] for k in range(6)]
        )
        assert copy1 == copy2


def test_qr_rejects_oversized_payload():
    with pytest.raises(ValueError):
        generate_qr_matrix("x" * 200)
