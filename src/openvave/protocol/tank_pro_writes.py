"""The only writes openvave sends to a TANK PRO (``specs/protocol/tank-pro.md``).

Edit buffer, all type 4 at ``0x10000000 + offset`` (one control of the current, unsaved preset):

- ``20``: preset volume, 2 bytes, 0–100
- ``34``: chain order, 10 bytes, each block index 0–9 exactly once (M-EFCS's reorder, captured)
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

And loading an impulse response (IR) into a CAB model (persistent), as M-EFCS does (captured over
BLE, ``captures/tankpro-fw40/20261208-ble-ir-upload.json``): the file buffer, type 5 at ``0`` ×
6164 bytes in chunks of 1015 (20-byte header ``CAB\0`` + 14-byte name + ``01 32``, then 2048
signed 24-bit little-endian samples); audition, type 5 at ``0xA0000000`` = ``02``; the header again
with the name; then the store, type 5 at ``0xF0000000 + 0x100 + model`` = ``00``.

And loading a NAM model into an AMP model (persistent), as M-EFCS's "A2 Lite" import does
(``captures/tankpro-fw40/20261208-ble-nam-direct.json``): the 7836-byte buffer of
:mod:`openvave.tank_pro_nam`, type 5 at ``0`` in chunks of 1015; audition, type 5 at
``0xA0000000`` = ``01``; the buffer again; then the store, type 5 at ``0xF0000000 + model``
= ``00``.

Nothing here can write the global block or part of a stored preset.
"""

from __future__ import annotations

from collections.abc import Sequence

from openvave.errors import UnsafeCommandError
from openvave.protocol.frame import MARKER, WRITE, checksum
from openvave.tank_pro_models import BLOCKS, model_names

EDIT_BUFFER = 0x10000000
VOLUME = 20
ORDER = 34
SWITCHES = range(44, 54)
MODELS = range(54, 64)
VALUES = range(64, 304, 2)


def edit_write_problem(offset: int, data: bytes) -> str | None:
    """Why writing ``data`` at edit-buffer ``offset`` is refused, or ``None`` if allowed."""
    if offset == VOLUME and len(data) == 2:
        return None if 0 <= int.from_bytes(data, "little") <= 100 else "volume must be 0–100"
    if offset == ORDER and len(data) == len(BLOCKS):
        ok = sorted(data) == list(range(len(BLOCKS)))
        return None if ok else "the chain order lists each block 0–9 exactly once"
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
    if any(data[s] not in (0, 1) for s in SWITCHES):
        return "a block switch is not 0 or 1"
    if sorted(data[ORDER : ORDER + len(BLOCKS)]) != list(range(len(BLOCKS))):
        return "the chain order does not list each block once"
    return None


def _frame(address: int, data: bytes, kind: int = 4) -> bytes:
    body = bytes([kind]) + address.to_bytes(4, "little") + len(data).to_bytes(3, "little") + data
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


IR_KIND = 5
IR_SAMPLES = 2048
IR_HEADER = 20
IR_NAME_SIZE = 13  # 14 bytes with the NUL; M-EFCS cuts longer names
IR_SIZE = IR_HEADER + 3 * IR_SAMPLES
IR_CHUNK = 1015
IR_AUDITION = 0xA0000000
IR_STORE = 0xF0000100
IR_MODELS = range(90)  # every CAB model; 0x100 + model confirmed with #57 and #58
_IR_TAIL = b"\x01\x32"  # as M-EFCS sends it; meaning unknown
_S24 = range(-(1 << 23), 1 << 23)


def ir_buffer(name: str, samples: Sequence[int]) -> bytes:
    """The 6164-byte IR file the pedal stores: header with ``name`` and the samples, padded."""
    if len(name) > IR_NAME_SIZE or not (name.isascii() and name.isprintable()):
        raise UnsafeCommandError(f"IR name: up to {IR_NAME_SIZE} printable ASCII characters")
    if not 0 < len(samples) <= IR_SAMPLES or any(s not in _S24 for s in samples):
        raise UnsafeCommandError(f"IR: 1–{IR_SAMPLES} signed 24-bit samples")
    data = b"".join(s.to_bytes(3, "little", signed=True) for s in samples)
    header = b"CAB\0" + name.encode("ascii").ljust(IR_NAME_SIZE + 1, b"\0") + _IR_TAIL
    return header + data.ljust(3 * IR_SAMPLES, b"\0")


def build_ir_upload(buffer: bytes) -> list[bytes]:
    """The type-5 frames writing an IR buffer from :func:`ir_buffer`."""
    if len(buffer) != IR_SIZE or buffer[:4] != b"CAB\0":
        raise UnsafeCommandError("not an IR buffer")
    return [_frame(at, buffer[at : at + IR_CHUNK], IR_KIND) for at in range(0, IR_SIZE, IR_CHUNK)]


def build_ir_header(buffer: bytes) -> bytes:
    """The frame rewriting only the header (with the name) of an IR buffer."""
    if len(buffer) != IR_SIZE or buffer[:4] != b"CAB\0":
        raise UnsafeCommandError("not an IR buffer")
    return _frame(0, buffer[:IR_HEADER], IR_KIND)


def build_ir_audition() -> bytes:
    return _frame(IR_AUDITION, b"\x02", IR_KIND)


def build_ir_store(model: int) -> bytes:
    """The frame storing the uploaded IR as CAB ``model`` (0-based; permanent)."""
    if model not in IR_MODELS:
        raise UnsafeCommandError(f"CAB model must be 0–{len(IR_MODELS) - 1}, got {model}")
    return _frame(IR_STORE + model, b"\x00", IR_KIND)


NAM_SIZE = 7836
NAM_NAME_SIZE = 13
NAM_STORE = 0xF0000000
NAM_MODELS = range(90)  # every AMP model; 0x58 stored AMP #89 in the capture
_NAM_END = 7544  # "BEND" after the header, the EQ values and the weights


def build_nam_upload(buffer: bytes) -> list[bytes]:
    """The type-5 frames writing a NAM buffer from :func:`openvave.tank_pro_nam.nam_buffer`."""
    if (
        len(buffer) != NAM_SIZE
        or buffer[:4] != b"NAM\0"
        or buffer[_NAM_END : _NAM_END + 4] != b"BEND"
    ):
        raise UnsafeCommandError("not a NAM buffer")
    return [_frame(at, buffer[at : at + IR_CHUNK], IR_KIND) for at in range(0, NAM_SIZE, IR_CHUNK)]


def build_nam_audition() -> bytes:
    return _frame(IR_AUDITION, b"\x01", IR_KIND)


def build_nam_store(model: int) -> bytes:
    """The frame storing the uploaded NAM as AMP ``model`` (0-based; permanent)."""
    if model not in NAM_MODELS:
        raise UnsafeCommandError(f"AMP model must be 0–{len(NAM_MODELS) - 1}, got {model}")
    return _frame(NAM_STORE + model, b"\x00", IR_KIND)


def _is_ir_write(frame: bytes, address: int) -> bool:
    """IR and NAM buffers, auditions and stores (all type 5)."""
    length = int.from_bytes(frame[11:14], "little")
    if len(frame) != 15 + length or frame != _frame(address, frame[14:-1], IR_KIND):
        return False
    if address == 0 and length == IR_HEADER:
        return frame[14:18] == b"CAB\0" and frame[-3:-1] == _IR_TAIL
    if address % IR_CHUNK == 0:
        for magic, size in ((b"CAB\0", IR_SIZE), (b"NAM\0", NAM_SIZE)):
            fits = address < size and length == min(IR_CHUNK, size - address)
            if fits and (address != 0 or frame[14:18] == magic):
                return True
    if frame in (build_ir_audition(), build_nam_audition()):
        return True
    if address - IR_STORE in IR_MODELS:
        return frame == build_ir_store(address - IR_STORE)
    return address - NAM_STORE in NAM_MODELS and frame == build_nam_store(address - NAM_STORE)


def is_allowed_write(frame: bytes) -> bool:
    """Whether ``frame`` is exactly one of the frames this module builds."""
    if len(frame) < 15:
        return False
    address = int.from_bytes(frame[7:11], "little")
    if frame[:3] == MARKER + bytes([WRITE]) and frame[6] == IR_KIND:
        return _is_ir_write(frame, address)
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
