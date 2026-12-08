"""``TankPro``: a session with an M-VAVE TANK PRO (``specs/protocol/tank-pro.md``).

The TANK PRO speaks the Tank-G's frames but stores different data: 120 presets of 388 bytes with
no image header. Nothing here uses the Tank-G byte map. Writes are limited to the allowlist in
:mod:`openvave.protocol.tank_pro_writes` (controls of the current preset, preset select, save, IR
and NAM).
"""

from __future__ import annotations

import io
import math
import wave
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from types import TracebackType
from typing import Any

from openvave._jsonform import hex_bytes, identity_json
from openvave.errors import HandshakeError, ProtocolError, UnsafeCommandError
from openvave.models import DeviceIdentity, DeviceInfo
from openvave.protocol.commands import (
    ReadTarget,
    build_raw_read,
    parse_raw_reply,
    parse_write_reply,
)
from openvave.protocol.frame import QUERY, READ, decode_frame
from openvave.protocol.identity import TANK_PRO_NAME
from openvave.protocol.tank_pro_writes import (
    IR_SAMPLES,
    ORDER,
    VALUES,
    VOLUME,
    build_commit,
    build_edit_write,
    build_ir_audition,
    build_ir_header,
    build_ir_store,
    build_ir_upload,
    build_nam_audition,
    build_nam_store,
    build_nam_upload,
    build_select,
    build_store,
    ir_buffer,
    is_allowed_write,
)
from openvave.session import DEFAULT_TIMEOUT, TankG
from openvave.tank_pro_models import BLOCKS, EFFECTS, MODELS
from openvave.transport import Transport

# Model name lists, type 5 (captured from M-EFCS): block → (address, count), 14 bytes each.
NAME_TABLES = {"CAB": (0x80000000, 90), "AMP": (0x90000000, 90), "DS": (0xA0000000, 30)}
NAME_ENTRY = 14
READ_CHUNK = 1015  # the largest read M-EFCS asks for

PRESET_SIZE = 388
PRESET_COUNT = 120
NAME_SIZE = 20
"""Bytes 0–19 of a preset: ASCII name padded with NUL."""
"""The 10 effect blocks in panel order: block ``i`` is switched at ``44 + i``, model ``54 + i``."""
ORDER_OFFSET = 34
"""Bytes 34–43: the chain, one block index per position (``00 01 … 09`` = panel order)."""
SWITCH_OFFSET = 44
MODEL_OFFSET = 54
PARAMS_OFFSET = 64
PARAMS_PER_BLOCK = 12
"""Block ``i`` keeps 12 signed 16-bit LE values at ``64 + 24·i``; the model only names them."""
_PREAMP = ("Gain", "Level", "Bass", "Middle", "Treble", "Reso", "Pres", "Bright")
SHARED_PARAMS: dict[str, tuple[str, ...]] = {
    "DS": _PREAMP,
    "AMP": _PREAMP,
    "CAB": ("Level", "Lcut", "Hcut"),  # Lcut in Hz, Hcut in 100 Hz
}
"""Value names of the blocks whose models all share them; the others are per model in
:data:`openvave.tank_pro_models.EFFECTS`. Units seen: EQ in half-dB steps (screen = value / 2), MOD
Speed in tenths (or a note with Sync on), DLY Time in ms."""
KIND = "openvave.tank-pro-backup"
FORMAT_VERSION = 1


@dataclass(frozen=True)
class _Read:
    type: int
    address: int
    length: int


GLOBAL = _Read(4, 0x20000000, 4)
CURRENT_PRESET = _Read(4, 0x10000000, PRESET_SIZE)


def stored_preset(index: int) -> ReadTarget:
    """Read target of stored preset ``index`` (0–119)."""
    if not 0 <= index < PRESET_COUNT:
        raise ValueError(f"preset index must be 0–{PRESET_COUNT - 1}, got {index}")
    return _Read(4, index * PRESET_SIZE, PRESET_SIZE)


def preset_name(data: bytes) -> str:
    """The name stored in a preset (bytes that are not ASCII are shown as ``\\xNN``)."""
    return data[:NAME_SIZE].split(b"\0", 1)[0].decode("ascii", "backslashreplace")


def block_values(data: bytes, index: int) -> tuple[int, ...]:
    """The 12 raw values of block ``index``."""
    start = PARAMS_OFFSET + 2 * PARAMS_PER_BLOCK * index
    return tuple(
        int.from_bytes(data[o : o + 2], "little", signed=True)
        for o in range(start, start + 2 * PARAMS_PER_BLOCK, 2)
    )


def describe_model(block: str, model: int) -> tuple[str | None, tuple[str, ...]]:
    """Name and value names of ``model`` in ``block`` (from the manual; ``None, ()`` if unknown)."""
    effects = EFFECTS.get("FX" if block in ("FX1", "FX2") else block)
    if effects is not None:
        return effects[model] if model < len(effects) else (None, ())
    names = MODELS.get(block, ())
    return (names[model] if model < len(names) else None), SHARED_PARAMS.get(block, ())


def chain(data: bytes) -> list[str]:
    """Block names in signal-chain order."""
    return [BLOCKS[b] for b in data[ORDER_OFFSET : ORDER_OFFSET + len(BLOCKS)]]


def blocks(data: bytes) -> list[dict[str, Any]]:
    """Each block's name, on/off switch, model number and name (from the manual, when listed) and
    named values (confirmed on fw 40, see tank-pro.md)."""
    found = []
    for i, block in enumerate(BLOCKS):
        model = data[MODEL_OFFSET + i]
        model_name, names = describe_model(block, model)
        found.append(
            {
                "block": block,
                "on": data[SWITCH_OFFSET + i] == 1,
                "model": model,
                "model_name": model_name,
                "params": dict(zip(names, block_values(data, i), strict=False)),
            }
        )
    return found


@dataclass(frozen=True)
class TankProBackup:
    """Every stored preset, read twice with equal results."""

    identity: DeviceIdentity
    created_at: datetime
    presets: tuple[bytes, ...]
    current: bytes
    """The current preset buffer (may hold unsaved edits)."""
    global_block: bytes

    def to_document(self) -> dict[str, Any]:
        """The backup file document. Its ``kind`` is not the Tank-G's, so no Tank-G restore
        accepts it."""
        from openvave import __version__

        return {
            "kind": KIND,
            "format_version": FORMAT_VERSION,
            "created_at": self.created_at.isoformat(),
            "tool": f"openvave {__version__}",
            "identity": identity_json(self.identity),
            "layout": {
                "type": 4,
                "address": "0x00000000",
                "preset_size": PRESET_SIZE,
                "preset_count": PRESET_COUNT,
            },
            "global": hex_bytes(self.global_block),
            "current": {"name": preset_name(self.current), "raw": hex_bytes(self.current)},
            "presets": [
                {"index": i, "name": preset_name(data), "raw": hex_bytes(data)}
                for i, data in enumerate(self.presets)
            ],
        }


class _Link(TankG):
    """The Tank-G session's request plumbing, for a TANK PRO: queries, reads and
    allowlisted edit-buffer writes only."""

    def _check_model(self, identity: DeviceIdentity) -> None:
        if identity.name != TANK_PRO_NAME:
            raise HandshakeError(f"this pedal is a {identity.name}, not a {TANK_PRO_NAME}")

    async def _request(self, frame: bytes) -> bytes:
        if decode_frame(frame).command not in (QUERY, READ) and not is_allowed_write(frame):
            raise UnsafeCommandError("only edit-buffer control writes reach a TANK PRO; not sent")
        return await super()._request(frame)


class TankPro:
    """``async with TankPro.connect_usb() as pedal``: identify, read, back up, and change one
    control of the current preset (never saved; see :mod:`openvave.protocol.tank_pro_writes`)."""

    def __init__(self, link: _Link) -> None:
        self._link = link

    @classmethod
    def over(cls, transport: Transport, *, timeout: float = DEFAULT_TIMEOUT) -> TankPro:
        """A session over an already-built transport."""

        async def source() -> tuple[Transport, DeviceInfo | None]:
            return transport, None

        return cls(_Link(source, timeout=timeout))

    @classmethod
    def connect_usb(cls, *, timeout: float = DEFAULT_TIMEOUT) -> TankPro:
        """A session with the only TANK PRO on USB (Linux, ALSA)."""

        async def source() -> tuple[Transport, DeviceInfo | None]:
            from openvave.transport import usb

            path = usb.find_tank_pro()
            return usb.AlsaMidiTransport(path), DeviceInfo(str(path), f"{TANK_PRO_NAME} USB")

        return cls(_Link(source, timeout=timeout))

    async def __aenter__(self) -> TankPro:
        await self._link.open()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self._link.close()

    @property
    def identity(self) -> DeviceIdentity:
        return self._link.identity

    @property
    def device(self) -> DeviceInfo | None:
        return self._link.device

    async def _read(self, target: ReadTarget) -> bytes:
        return parse_raw_reply(target, await self._link._request(build_raw_read(target)))

    async def global_block(self) -> bytes:
        """The 4-byte global block (meaning unknown)."""
        return await self._read(GLOBAL)

    async def current_preset(self) -> bytes:
        """The 388 bytes of the current preset buffer."""
        return await self._read(CURRENT_PRESET)

    async def _write(self, offset: int, data: bytes) -> None:
        parse_write_reply(await self._link._request(build_edit_write(offset, data)))

    async def set_switch(self, block: str, on: bool) -> None:
        """Turn a block of the current preset on or off (not saved)."""
        await self._write(SWITCH_OFFSET + BLOCKS.index(block), bytes([int(on)]))

    async def set_value(self, block: str, index: int, value: int) -> None:
        """Set value ``index`` (0–11) of a block in the current preset (raw, as stored; not
        saved)."""
        if not 0 <= index < PARAMS_PER_BLOCK:
            raise ValueError(f"value index must be 0–{PARAMS_PER_BLOCK - 1}, got {index}")
        offset = PARAMS_OFFSET + 2 * PARAMS_PER_BLOCK * BLOCKS.index(block) + 2 * index
        assert offset in VALUES
        await self._write(offset, value.to_bytes(2, "little", signed=True))

    async def set_model(self, block: str, model: int) -> None:
        """Choose the model of a block in the current preset (not saved). The pedal resets that
        block's values to the model's defaults, as when the model is changed by hand."""
        await self._write(MODEL_OFFSET + BLOCKS.index(block), bytes([model]))

    async def set_chain(self, order: Sequence[str]) -> None:
        """Put the current preset's blocks in this signal-chain order (all 10 names; not saved)."""
        if sorted(order) != sorted(BLOCKS):
            raise ValueError(f"the chain lists each of {', '.join(BLOCKS)} once")
        assert ORDER == ORDER_OFFSET
        await self._write(ORDER, bytes(BLOCKS.index(name) for name in order))

    async def load_preset(self, index: int) -> None:
        """Load stored preset ``index`` (0–119); unsaved edits of the current one are lost."""
        parse_write_reply(await self._link._request(build_select(index)))

    async def load_ir(self, model: int, name: str, samples: Sequence[int]) -> None:
        """Store an IR as CAB ``model`` (0-based; permanent), in M-EFCS's order: the file with no
        name, audition, the name, the store."""
        frames = [
            *build_ir_upload(ir_buffer("", samples)),
            build_ir_audition(),
            build_ir_header(ir_buffer(name, samples)),
            build_ir_store(model),
        ]
        for frame in frames:
            parse_write_reply(await self._link._request(frame))

    async def load_nam(self, model: int, buffer: bytes) -> None:
        """Store a NAM buffer (:func:`openvave.tank_pro_nam.nam_buffer`) as AMP ``model``
        (0-based; permanent), in M-EFCS's order: the buffer, audition, the buffer again, store."""
        upload = build_nam_upload(buffer)
        for frame in [*upload, build_nam_audition(), *upload, build_nam_store(model)]:
            parse_write_reply(await self._link._request(frame))

    async def save_current(self, index: int, name: str | None = None) -> bytes:
        """Store the current preset (optionally renamed) in slot ``index`` and make it permanent,
        then load it. Returns the bytes written; :class:`ProtocolError` if the read-back differs."""
        data = await self.current_preset()
        if name is not None:
            raw = name.encode("ascii")
            if len(raw) > NAME_SIZE:
                raise ValueError(f"the name is at most {NAME_SIZE} characters")
            data = raw.ljust(NAME_SIZE, b"\0") + data[NAME_SIZE:]
        await self.store_preset(index, data)
        await self.load_preset(index)
        return data

    async def store_preset(self, index: int, data: bytes) -> None:
        """Write a whole preset into slot ``index`` and make it permanent (the save sequence:
        store + commit); :class:`ProtocolError` if the read-back differs. The current preset (edit
        buffer) is not touched."""
        parse_write_reply(await self._link._request(build_store(index, data)))
        parse_write_reply(await self._link._request(build_commit()))
        if await self._read(stored_preset(index)) != data:
            raise ProtocolError("save_mismatch", str(index), "the stored preset differs after save")

    async def set_volume(self, volume: int) -> None:
        """Set the current preset's volume, 0–100 (not saved)."""
        await self._write(VOLUME, volume.to_bytes(2, "little", signed=True))

    async def model_names(self, block: str) -> list[str]:
        """The DS, AMP or CAB model names as the pedal lists them (13 characters at most; a CAB
        loaded with an IR shows the IR's name)."""
        address, count = NAME_TABLES[block]
        data = b""
        while len(data) < count * NAME_ENTRY:
            size = min(READ_CHUNK, count * NAME_ENTRY - len(data))
            data += await self._read(_Read(5, address + len(data), size))
        return [
            preset_name(data[i : i + NAME_ENTRY]).rstrip() for i in range(0, len(data), NAME_ENTRY)
        ]

    async def read_stored(self, index: int) -> bytes:
        """Stored preset ``index`` (0–119)."""
        return await self._read(stored_preset(index))

    async def stored_presets(self) -> tuple[bytes, ...]:
        """All 120 stored presets, read once (about 6 s over USB)."""
        return tuple([await self._read(stored_preset(i)) for i in range(PRESET_COUNT)])

    async def backup(self) -> TankProBackup:
        """Read all 120 stored presets twice; :class:`ProtocolError` (``backup_mismatch``) if
        the two passes differ (a preset was saved meanwhile)."""
        global_block = await self.global_block()
        current = await self.current_preset()
        first, second = [await self.stored_presets() for _ in range(2)]
        differing = [str(i) for i in range(PRESET_COUNT) if first[i] != second[i]]
        if differing:
            raise ProtocolError(
                "backup_mismatch",
                ", ".join(differing),
                f"the two reads differ at preset index {', '.join(differing)}",
            )
        return TankProBackup(self.identity, datetime.now(UTC), first, current, global_block)


PEDAL_RATE = 44100
_ZEROS = 32  # sinc zero crossings on each side of the interpolation kernel


def read_ir_wav(data: bytes) -> list[int]:
    """The samples of a mono PCM WAV (16/24/32-bit) as signed 24-bit values at 44.1 kHz, cut to
    the pedal's 2048. Other rates (8–192 kHz) are converted, keeping the IR's level."""
    try:
        with wave.open(io.BytesIO(data)) as wav:
            channels, rate, width = wav.getnchannels(), wav.getframerate(), wav.getsampwidth()
            need = math.ceil(IR_SAMPLES * rate / PEDAL_RATE) + 2 * _ZEROS * max(
                1, rate // PEDAL_RATE
            )
            raw = wav.readframes(need)
    except (wave.Error, EOFError) as err:
        raise ValueError(f"not a PCM WAV file ({err})") from err
    if channels != 1:
        raise ValueError(f"the IR must be mono (this one has {channels} channels)")
    if not 8000 <= rate <= 192000:
        raise ValueError(f"unsupported sample rate: {rate} Hz")
    if width not in (2, 3, 4):
        raise ValueError(f"unsupported sample size: {8 * width} bits")
    shift = 8 * (width - 3)  # 16-bit up, 32-bit down to 24
    samples = [
        int.from_bytes(raw[i : i + width], "little", signed=True) for i in range(0, len(raw), width)
    ]
    samples = [s >> shift if shift > 0 else s << -shift for s in samples]
    if rate == PEDAL_RATE:
        return samples[:IR_SAMPLES]
    limit = (1 << 23) - 1
    return [max(-limit - 1, min(limit, round(v))) for v in resample(samples, rate, PEDAL_RATE)]


def resample(samples: Sequence[float], rate: int, to: int) -> list[float]:
    """Band-limited resampling of an impulse response (windowed sinc, Blackman window), at most
    2048 output samples. Scaled by ``rate / to`` so the IR's frequency response keeps its level."""
    step = rate / to  # input samples per output sample
    cut = min(1.0, to / rate)  # low-pass below the lower Nyquist frequency
    half = _ZEROS / cut  # kernel half-width in input samples
    count = min(IR_SAMPLES, math.ceil(len(samples) / step))
    out = []
    for n in range(count):
        t = n * step
        total = 0.0
        for k in range(max(0, math.ceil(t - half)), min(len(samples), math.floor(t + half) + 1)):
            d = t - k
            x = math.pi * cut * d
            sinc = math.sin(x) / x if x else 1.0
            w = 0.42 + 0.5 * math.cos(math.pi * d / half) + 0.08 * math.cos(2 * math.pi * d / half)
            total += samples[k] * cut * sinc * w
        out.append(total * step)
    return out
