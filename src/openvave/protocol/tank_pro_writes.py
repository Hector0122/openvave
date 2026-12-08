"""The only writes openvave sends to a TANK PRO: one control of the current (unsaved) preset.

Allowlist, all type 4 at ``0x10000000 + offset`` (the edit buffer; ``specs/protocol/tank-pro.md``):

- ``20``: preset volume, 2 bytes, 0–100
- ``44 + i``: switch of block ``i``, 1 byte, 0 or 1
- ``54 + i``: model of block ``i``, 1 byte, below the block's model count in the manual (the
  pedal then resets the block's values to the model's defaults)
- ``64 + 24·i + 2·k``: value ``k`` of block ``i``, 2 bytes, signed little-endian

Plus loading a stored preset: type 4 at ``0xE0000000 + i`` (i = 0–119), one byte ``01`` (the
Tank-G's preset select; it discards unsaved edits, as switching presets by hand does).

And saving (persistent): one whole stored preset, type 4 at ``388·i`` × 388 bytes (i = 0–119),
then the commit, type 4 at ``0xF0000000`` with no data — the Tank-G's save sequence, confirmed on
fw 40 (slot 30D renamed and back; the other 119 presets unchanged; kept across a power cycle). The
preset must look like one: name of printable ASCII padded with NUL, ``NGD4`` at 364.

Nothing here can write the global block, part of a stored preset or the chain order.
"""

from __future__ import annotations

from openvave.errors import UnsafeCommandError
from openvave.protocol.frame import MARKER, WRITE, checksum
from openvave.tank_pro_models import BLOCKS, model_names

EDIT_BUFFER = 0x10000000
VOLUME = 20
SWITCHES = range(44, 54)
MODELS = range(54, 64)
VALUES = range(64, 304, 2)


def edit_write_problem(offset: int, data: bytes) -> str | None:
    """Why writing ``data`` at edit-buffer ``offset`` is refused, or ``None`` if allowed."""
    if offset == VOLUME and len(data) == 2:
        return None if 0 <= int.from_bytes(data, "little") <= 100 else "volume must be 0–100"
    if offset in SWITCHES and len(data) == 1:
        return None if data[0] in (0, 1) else "a switch is 0 or 1"
    if offset in MODELS and len(data) == 1:
        block = BLOCKS[offset - MODELS.start]
        count = len(model_names(block))
        return None if data[0] < count else f"{block} has {count} models (0–{count - 1})"
    if offset in VALUES and len(data) == 2:
        return None
    return f"offset {offset} × {len(data)} bytes is not an allowed TANK PRO control"


def build_edit_write(offset: int, data: bytes) -> bytes:
    """The ``0x22`` frame writing one allowed control; :class:`UnsafeCommandError` otherwise."""
    problem = edit_write_problem(offset, data)
    if problem:
        raise UnsafeCommandError(problem)
    body = (
        bytes([4])
        + (EDIT_BUFFER + offset).to_bytes(4, "little")
        + len(data).to_bytes(3, "little")
        + data
    )
    header = MARKER + bytes([WRITE]) + len(body).to_bytes(3, "little")
    return header + body + bytes([checksum(body)])


SELECT = 0xE0000000
PRESET_COUNT = 120


def build_select(index: int) -> bytes:
    """The ``0x22`` frame loading stored preset ``index`` (0–119)."""
    if not 0 <= index < PRESET_COUNT:
        raise UnsafeCommandError(f"preset index must be 0–{PRESET_COUNT - 1}, got {index}")
    body = bytes([4]) + (SELECT + index).to_bytes(4, "little") + (1).to_bytes(3, "little") + b"\x01"
    header = MARKER + bytes([WRITE]) + len(body).to_bytes(3, "little")
    return header + body + bytes([checksum(body)])


PRESET_SIZE = 388
COMMIT = 0xF0000000
NAME_SIZE = 20


def preset_problem(data: bytes) -> str | None:
    """Why ``data`` is not a storable TANK PRO preset, or ``None``."""
    if len(data) != PRESET_SIZE:
        return f"a preset is {PRESET_SIZE} bytes, got {len(data)}"
    name = data[:NAME_SIZE].rstrip(b"\0")
    if not name or b"\0" in name or any(not 0x20 <= c < 0x7F for c in name):
        return "the name must be 1–20 printable ASCII characters"
    if data[364:368] != b"NGD4":
        return "not a TANK PRO preset (no NGD4 marker at 364)"
    return None


def _frame(address: int, data: bytes) -> bytes:
    body = bytes([4]) + address.to_bytes(4, "little") + len(data).to_bytes(3, "little") + data
    return (
        MARKER + bytes([WRITE]) + len(body).to_bytes(3, "little") + body + bytes([checksum(body)])
    )


def build_store(index: int, data: bytes) -> bytes:
    """The ``0x22`` frame writing stored preset ``index`` (permanent after the commit)."""
    if not 0 <= index < PRESET_COUNT:
        raise UnsafeCommandError(f"preset index must be 0–{PRESET_COUNT - 1}, got {index}")
    problem = preset_problem(data)
    if problem:
        raise UnsafeCommandError(problem)
    return _frame(index * PRESET_SIZE, data)


def build_commit() -> bytes:
    """The ``0x22`` frame that makes stored-preset writes permanent."""
    return _frame(COMMIT, b"")


def is_allowed_write(frame: bytes) -> bool:
    """Whether ``frame`` is exactly one of the frames this module builds."""
    if len(frame) < 15:
        return False
    address = int.from_bytes(frame[7:11], "little")
    if frame == build_commit():
        return True
    if len(frame) == 16 and SELECT <= address < SELECT + PRESET_COUNT:
        return frame == build_select(address - SELECT)
    if len(frame) == 15 + PRESET_SIZE and address % PRESET_SIZE == 0:
        try:
            return frame == build_store(address // PRESET_SIZE, frame[14:-1])
        except UnsafeCommandError:
            return False
    return is_edit_write(frame)


def is_edit_write(frame: bytes) -> bool:
    """Whether ``frame`` is exactly a frame :func:`build_edit_write` would build."""
    if len(frame) < 16 or frame[:3] != MARKER + bytes([WRITE]) or frame[6] != 4:
        return False
    address = int.from_bytes(frame[7:11], "little")
    length = int.from_bytes(frame[11:14], "little")
    if not EDIT_BUFFER <= address < EDIT_BUFFER + 388 or len(frame) != 15 + length:
        return False
    try:
        return build_edit_write(address - EDIT_BUFFER, frame[14:-1]) == frame
    except UnsafeCommandError:
        return False
