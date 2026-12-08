"""The TANK PRO write allowlist: one control of the edit buffer, nothing else."""

import pytest

from openvave.errors import UnsafeCommandError
from openvave.protocol.tank_pro_writes import (
    build_commit,
    build_edit_write,
    build_select,
    build_store,
    edit_write_problem,
    is_allowed_write,
    is_edit_write,
    preset_problem,
)


def test_frames_match_the_ones_the_pedal_accepted() -> None:
    # specs/protocol/tank-pro.md, "Edit-buffer write": both got the ACK on fw 40
    assert (
        build_edit_write(44, b"\x00").hex(" ") == "00 59 22 09 00 00 04 2c 00 00 10 01 00 00 00 be"
    )
    assert (
        build_edit_write(160, (30).to_bytes(2, "little")).hex(" ")
        == "00 59 22 0a 00 00 04 a0 00 00 10 02 00 00 1e 00 2b"
    )


@pytest.mark.parametrize(
    ("offset", "data"),
    [
        (20, (101).to_bytes(2, "little")),  # volume over 100
        (44, b"\x02"),  # switch not 0/1
        (54, b"\x0e"),  # WAH has 14 models: 0–13
        (58, b"\x5a"),  # AMP has 90 models: 0–89
        (34, b"\x01"),  # chain order
        (0, b"A"),  # name
        (65, b"\x00\x00"),  # odd offset inside the values
        (304, b"\x00\x00"),  # past the block values
        (160, b"\x00"),  # value with the wrong size
        (-1, b"\x00"),
    ],
)
def test_everything_else_is_refused(offset: int, data: bytes) -> None:
    assert edit_write_problem(offset, data)
    with pytest.raises(UnsafeCommandError):
        build_edit_write(offset, data)


def test_is_edit_write_only_for_allowlisted_frames() -> None:
    assert is_edit_write(build_edit_write(53, b"\x01"))
    assert is_edit_write(build_edit_write(302, (-3).to_bytes(2, "little", signed=True)))
    good = bytearray(build_edit_write(44, b"\x01"))
    stored = bytearray(good)
    stored[10] = 0x00  # address 0x0000002C: a stored preset, not the edit buffer
    assert not is_edit_write(bytes(stored))
    model = build_edit_write(44, b"\x01").replace(b"\x2c\x00\x00\x10", b"\x36\x00\x00\x10")
    assert not is_edit_write(model)
    assert not is_edit_write(bytes(good[:-1]) + b"\x00")  # bad checksum
    assert not is_edit_write(b"\x00\x59\x23\x00\x00\x00\xff")


def test_model_writes_stay_within_the_manual_lists() -> None:
    assert edit_write_problem(63, b"\x01") is None  # REV Hall: accepted by the pedal
    assert edit_write_problem(58, b"\x59") is None  # AMP 90
    assert edit_write_problem(54, b"\x0d") is None  # WAH 14
    assert edit_write_problem(63, b"\x12") == "REV has 18 models (0–17)"
    assert (
        build_edit_write(63, b"\x01").hex(" ") == "00 59 22 09 00 00 04 3f 00 00 10 01 00 00 01 aa"
    )


def test_chain_order_is_one_write_of_all_ten_blocks() -> None:
    # captured from M-EFCS (BLE, 2026-12-08): FX2 moved after MOD, ACKed by the pedal
    order = bytes([0, 1, 3, 4, 5, 6, 7, 2, 8, 9])
    frame = build_edit_write(34, order)
    assert frame[6:-1].hex(" ") == "04 22 00 00 10 0a 00 00 00 01 03 04 05 06 07 02 08 09"
    assert is_allowed_write(frame)
    assert edit_write_problem(34, bytes(range(10))) is None
    for bad in (bytes([0] * 10), bytes([1, 0, 2, 3, 4, 5, 6, 7, 8, 10]), bytes(range(9))):
        assert edit_write_problem(34, bad)
        with pytest.raises(UnsafeCommandError):
            build_edit_write(34, bad)


def test_preset_select_frame_and_range() -> None:
    # accepted by the pedal on fw 40: loaded 30C
    assert build_select(118).hex(" ") == "00 59 22 09 00 00 04 76 00 00 e0 01 00 00 01 a3"
    assert is_allowed_write(build_select(0)) and is_allowed_write(build_select(119))
    assert is_allowed_write(build_edit_write(44, b"\x01"))
    for index in (-1, 120):
        with pytest.raises(UnsafeCommandError):
            build_select(index)
    assert not is_allowed_write(build_select(5)[:-2] + b"\x00\xa4")  # value 00, not 01
    assert not is_edit_write(build_select(5))


# a name, block switches off, the chain in its default order (offset 34), the NGD4 marker
PRESET = b"TEST".ljust(20, b"\0") + bytes(14) + bytes(range(10)) + bytes(320) + b"NGD4" + bytes(20)


def test_store_and_commit_frames() -> None:
    assert (
        build_commit().hex(" ") == "00 59 22 08 00 00 04 00 00 00 f0 00 00 00 0b"
    )  # ACKed on fw 40
    frame = build_store(119, PRESET)
    assert frame[6:14].hex(" ") == "04 5c b4 00 00 84 01 00"  # 388·119 = 0xB45C, 388 bytes
    assert is_allowed_write(frame) and is_allowed_write(build_commit())
    assert not is_edit_write(frame)


@pytest.mark.parametrize(
    ("index", "data", "problem"),
    [
        (120, PRESET, "preset index"),
        (0, PRESET[:-1], "388 bytes"),
        (0, bytes(20) + PRESET[20:], "name"),
        (0, b"\xe9" + PRESET[1:], "name"),
        (0, b"A\0B" + PRESET[3:], "name"),
        (0, PRESET[:364] + b"XXXX" + PRESET[368:], "NGD4"),
        (0, PRESET[:34] + bytes(10) + PRESET[44:], "chain order"),
        (0, PRESET[:34] + bytes([1, 0, *range(2, 9), 10]) + PRESET[44:], "chain order"),
        (0, PRESET[:44] + b"\x02" + PRESET[45:], "switch"),
    ],
)
def test_store_refuses_what_is_not_a_preset(index: int, data: bytes, problem: str) -> None:
    with pytest.raises(UnsafeCommandError, match=problem):
        build_store(index, data)
    assert preset_problem(PRESET) is None


def test_a_partial_stored_write_is_not_allowed() -> None:
    frame = build_store(1, PRESET)
    body = bytes([4]) + (388 + 20).to_bytes(4, "little") + (1).to_bytes(3, "little") + b"\x00"
    partial = frame[:3] + len(body).to_bytes(3, "little") + body + bytes([~sum(body) & 0xFF])
    assert not is_allowed_write(partial)
