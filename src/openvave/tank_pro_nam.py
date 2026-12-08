"""A NAM model as the TANK PRO stores it in an AMP slot ("A2 Lite", as M-EFCS builds it locally).

Captured over BLE (``captures/tankpro-fw40/20261208-ble-nam-direct.json``) and checked byte for
byte against M-EFCS's own conversion of a TONE3000 A2 file, except the warm-up state (same to
about 1e-5: M-EFCS adds in another order). Layout, little-endian float32 after the header:

- ``NAM\\0`` + name (13 bytes + NUL) + ``64 64 3c 1e 00 00``
- 9 fixed EQ values ``150 -20 20 425 -15 15 1800 -10 10``
- the 1871 weights of the A2 file's small submodel, every matrix ``[out][in][k]`` → ``[k][in][out]``
- ``BEND``, then the warm-up state: the 3 channels entering each of the 23 layers, and the sum of
  the 23 layers' activations, with silence at the input
"""

from __future__ import annotations

import struct
from collections.abc import Mapping
from typing import Any

from openvave.protocol.tank_pro_writes import NAM_NAME_SIZE, NAM_SIZE

KERNELS = [6] * 14 + [15, 15] + [6] * 7
DILATIONS = [1, 3, 7, 17, 41, 101, 239] * 2 + [1, 13] + [1, 3, 7, 17, 41, 101, 239]
CHANNELS = 3
HEAD_KERNEL = 16
WEIGHTS = 1871
EQ = (150, -20, 20, 425, -15, 15, 1800, -10, 10)
_HEAD_TAIL = bytes([0x64, 0x64, 0x3C, 0x1E, 0, 0])  # as M-EFCS writes it (output 100, input 30–60)
_SLOPE = 0.01  # LeakyReLU
_REFUSED = "not a NAM A2 model the TANK PRO can run (an A1 file or another architecture)"


def lite_model(nam: Mapping[str, Any]) -> list[float]:
    """The weights of the small submodel of an A2 ``.nam`` that the pedal runs; ``ValueError``
    when the file is not that kind of model (A1, another size, a custom architecture)."""
    try:
        sub = nam["config"]["submodels"][0]["model"]
        layers = sub["config"]["layers"][0]
        weights = sub["weights"]
        ok = (
            nam.get("architecture") == "SlimmableContainer"
            and layers["kernel_sizes"] == KERNELS
            and layers["dilations"] == DILATIONS
            and layers["channels"] == CHANNELS
            and layers["head"]["kernel_size"] == HEAD_KERNEL
            and len(weights) == WEIGHTS
        )
    except (KeyError, IndexError, TypeError) as err:
        raise ValueError(_REFUSED) from err
    if not ok:
        raise ValueError(_REFUSED)
    return [_f32(float(w)) for w in weights]


def nam_buffer(nam: Mapping[str, Any], name: str) -> bytes:
    """The 7836-byte buffer the pedal stores for ``nam`` (a parsed ``.nam`` file)."""
    if len(name) > NAM_NAME_SIZE or not (name.isascii() and name.isprintable()):
        raise ValueError(f"NAM name: up to {NAM_NAME_SIZE} printable ASCII characters")
    w = lite_model(nam)
    out: list[float] = []
    at = 0

    def take(n: int) -> list[float]:
        nonlocal at
        at += n
        return w[at - n : at]

    def matrix(rows: int, cols: int, k: int) -> list[float]:
        m = take(rows * cols * k)
        out.extend(
            m[r * cols * k + c * k + j] for j in range(k) for c in range(cols) for r in range(rows)
        )
        return m

    def vector(n: int) -> list[float]:
        v = take(n)
        out.extend(v)
        return v

    c = CHANNELS
    matrix(c, 1, 1)  # input → channels; no bias, so silence gives 0 entering the first layer
    x, state, total = [0.0] * c, [], [0.0] * c
    for k in KERNELS:
        conv, bias = matrix(c, c, k), vector(c)
        vector(c)  # input mix, × the silent input
        mix, mix_bias = matrix(c, c, 1), vector(c)
        state += x
        z = [
            _f32(
                sum(conv[o * c * k + i * k + j] * x[i] for i in range(c) for j in range(k))
                + bias[o]
            )
            for o in range(c)
        ]
        a = [v if v > 0 else _f32(_SLOPE * v) for v in z]
        total = [_f32(s + v) for s, v in zip(total, a, strict=True)]
        x = [
            _f32(x[o] + sum(mix[o * c + i] * a[i] for i in range(c)) + mix_bias[o])
            for o in range(c)
        ]
    matrix(1, c, HEAD_KERNEL)
    vector(2)  # head bias, head scale
    assert at == WEIGHTS
    raw = name.encode("ascii")
    header = b"NAM\0" + raw + bytes(NAM_NAME_SIZE + 1 - len(raw)) + _HEAD_TAIL
    buffer = header + _floats(EQ) + _floats(out) + b"BEND" + _floats(state + total)
    assert len(buffer) == NAM_SIZE
    return buffer


def _f32(value: float) -> float:
    return float(struct.unpack("<f", struct.pack("<f", value))[0])


def _floats(values: Any) -> bytes:
    return struct.pack(f"<{len(values)}f", *values)
