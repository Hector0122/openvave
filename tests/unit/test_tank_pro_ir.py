"""Loading an IR into a TANK PRO CAB model: frames, allowlist and WAV reading."""

import io
import wave

import pytest

from openvave.errors import UnsafeCommandError
from openvave.protocol.tank_pro_writes import (
    IR_KIND,
    _frame,
    build_ir_audition,
    build_ir_header,
    build_ir_store,
    build_ir_upload,
    ir_buffer,
    is_allowed_write,
)
from openvave.tank_pro import read_ir_wav
from tests.support.captures import ir_upload

SAMPLES, CAPTURED = ir_upload()


def test_frames_are_the_ones_m_efcs_sent_and_the_pedal_acked() -> None:
    built = [
        *build_ir_upload(ir_buffer("", SAMPLES)),
        build_ir_audition(),
        build_ir_header(ir_buffer("openvave-prue", SAMPLES)),
        build_ir_store(57),
    ]
    assert built == CAPTURED
    assert all(is_allowed_write(frame) for frame in CAPTURED)


def test_buffer_layout() -> None:
    buffer = ir_buffer("Mesa 412", SAMPLES)
    assert len(buffer) == 20 + 3 * 2048
    assert buffer[:20] == b"CAB\0Mesa 412\0\0\0\0\0\0\x01\x32"
    assert buffer[20:23] == SAMPLES[0].to_bytes(3, "little", signed=True)
    assert buffer[20 + 3 * 1024 :] == bytes(3 * 1024)  # padded to 2048 samples


@pytest.mark.parametrize(
    ("name", "samples"),
    [
        ("X" * 14, [1]),
        ("Cañón", [1]),
        ("tab\there", [1]),
        ("ok", []),
        ("ok", [1] * 2049),
        ("ok", [1 << 23]),
        ("ok", [-(1 << 23) - 1]),
    ],
)
def test_bad_ir_is_refused(name: str, samples: list[int]) -> None:
    with pytest.raises(UnsafeCommandError):
        ir_buffer(name, samples)


def test_only_cab_58_can_be_stored_for_now() -> None:
    with pytest.raises(UnsafeCommandError):
        build_ir_store(10)
    other = _frame(0xF0000100 + 10, b"\x00", IR_KIND)
    assert not is_allowed_write(other)


@pytest.mark.parametrize(
    "frame",
    [
        _frame(0xD0000000, b"\x00", IR_KIND),  # device info region
        _frame(0xF0000000, b"", IR_KIND),  # a bare commit, type 5
        _frame(0xA0000000, b"\x01", IR_KIND),  # audition with another value
        _frame(5, b"\x00" * 10, IR_KIND),  # not on a chunk boundary
        _frame(0, b"XYZ\0" + bytes(1011), IR_KIND),  # first chunk without the CAB header
        _frame(0, b"XYZ\0" + bytes(16), IR_KIND),  # header without CAB
        _frame(1015, b"\x00" * 10, IR_KIND),  # a short middle chunk
        _frame(6090, b"\x00" * 100, IR_KIND),  # past the end of the buffer
    ],
)
def test_other_type_5_writes_are_refused(frame: bytes) -> None:
    assert not is_allowed_write(frame)


def _wav(samples: list[int], width: int = 3, rate: int = 44100, channels: int = 1) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as wav:
        wav.setnchannels(channels)
        wav.setsampwidth(width)
        wav.setframerate(rate)
        wav.writeframes(b"".join(s.to_bytes(width, "little", signed=True) for s in samples))
    return out.getvalue()


def test_read_ir_wav_converts_to_24_bit_and_cuts_at_2048() -> None:
    assert read_ir_wav(_wav(SAMPLES)) == SAMPLES
    assert read_ir_wav(_wav([1000, -1], width=2)) == [256000, -256]
    assert read_ir_wav(_wav([256000 << 8 | 0x7F, -256], width=4)) == [256000, -1]
    assert len(read_ir_wav(_wav([5] * 3000))) == 2048


@pytest.mark.parametrize(
    "data",
    [
        _wav([1, 2], channels=2),
        _wav([1, 2], rate=48000),
        _wav([1, 2], width=1),
        b"not a wav at all",
    ],
)
def test_read_ir_wav_refuses_what_the_pedal_cannot_take(data: bytes) -> None:
    with pytest.raises(ValueError):
        read_ir_wav(data)
