"""NAM A2 → TANK PRO AMP buffer ("A2 Lite"), checked against M-EFCS's capture, and its writes."""

from __future__ import annotations

import struct

import pytest

from openvave.errors import UnsafeCommandError
from openvave.protocol import tank_pro_writes as w
from openvave.tank_pro_nam import KERNELS, WEIGHTS, nam_buffer
from tests.support.captures import lite_nam, nam_direct

CAPTURED = nam_direct()


def _floats(buffer: bytes, start: int, count: int) -> list[float]:
    return list(struct.unpack(f"<{count}f", buffer[start : start + 4 * count]))


def test_header_eq_and_sizes_match_the_capture() -> None:
    buffer = nam_buffer(lite_nam([0.0] * WEIGHTS), "Boss SD-1 L-1")
    assert len(buffer) == w.NAM_SIZE == sum(CAPTURED["chunks"])
    assert buffer[:24].hex(" ") == CAPTURED["header"]
    assert _floats(buffer, 24, 9) == CAPTURED["eq"]
    end = CAPTURED["end_marker_offset"]
    assert (
        buffer[end : end + 4] == b"BEND"
        and (len(buffer) - end - 4) // 4 == CAPTURED["state_floats"]
    )


def test_weights_are_reordered_exactly_as_m_efcs_does() -> None:
    # weight k holds k / 2^20 (exact in float32), so the buffer shows where every weight went
    scale = 1 << 20
    buffer = nam_buffer(lite_nam([k / scale for k in range(WEIGHTS)]), "x")
    assert [round(v * scale) for v in _floats(buffer, 60, WEIGHTS)] == CAPTURED["weight_order"]


def test_warm_up_state_follows_silence_through_the_layers() -> None:
    # every layer: no convolution weights, bias (1, -1, 0.5), identity mix → each layer adds its
    # activation (1, -0.01, 0.5) to the channels; the head sums the activations of all 23
    weights = [0.0] * 3
    for k in KERNELS:
        weights += [0.0] * 9 * k + [1.0, -1.0, 0.5] + [0.0] * 3
        weights += [1.0, 0, 0, 0, 1.0, 0, 0, 0, 1.0] + [0.0] * 3
    weights += [0.0] * 50
    assert len(weights) == WEIGHTS
    buffer = nam_buffer(lite_nam(weights), "x")
    state = _floats(buffer, CAPTURED["end_marker_offset"] + 4, 72)
    step = [1.0, -0.01, 0.5]
    expected = [n * v for n in range(23) for v in step] + [23 * v for v in step]
    assert state == pytest.approx(expected, rel=1e-6)


@pytest.mark.parametrize(
    ("change", "why"),
    [
        (lambda m: m.update(architecture="WaveNet"), "A1"),
        (lambda m: m["config"]["submodels"][0]["model"]["weights"].pop(), "A1"),
        (
            lambda m: m["config"]["submodels"][0]["model"]["config"]["layers"][0].update(
                channels=8
            ),
            "A1",
        ),
        (lambda m: m["config"].pop("submodels"), "A1"),
    ],
)
def test_other_models_are_refused(change, why: str) -> None:  # type: ignore[no-untyped-def]
    nam = lite_nam([0.0] * WEIGHTS)
    change(nam)
    with pytest.raises(ValueError, match=why):
        nam_buffer(nam, "x")


@pytest.mark.parametrize("name", ["a" * 14, "Cañón"])
def test_names_the_pedal_cannot_show_are_refused(name: str) -> None:
    with pytest.raises(ValueError):
        nam_buffer(lite_nam([0.0] * WEIGHTS), name)


def test_frames_match_the_capture_and_are_the_only_nam_writes_allowed() -> None:
    buffer = nam_buffer(lite_nam([0.5] * WEIGHTS), "x")
    upload = w.build_nam_upload(buffer)
    assert [len(f) - 15 for f in upload] == CAPTURED["chunks"]
    assert w.build_nam_audition().hex(" ") == CAPTURED["audition_amp"]
    assert w.build_nam_store(88).hex(" ") == CAPTURED["store_amp_88"]
    for frame in [*upload, w.build_nam_audition(), w.build_nam_store(0), w.build_nam_store(89)]:
        assert w.is_allowed_write(frame)
    last = upload[-1]
    refused = [
        w._frame(0x1BC1, last[14:-1] + b"\0", 5),  # longer than the buffer
        w._frame(0, b"XAM\0" + upload[0][18:-1], 5),  # not a NAM (or IR) buffer
        w._frame(w.NAM_STORE + 90, b"\x00", 5),  # no AMP #91
        w._frame(w.NAM_STORE + 88, b"\x01", 5),
        w._frame(w.IR_AUDITION, b"\x03", 5),
    ]
    assert not any(w.is_allowed_write(f) for f in refused)
    with pytest.raises(UnsafeCommandError):
        w.build_nam_store(90)
    with pytest.raises(UnsafeCommandError):
        w.build_nam_upload(buffer.replace(b"BEND", b"BENT"))
