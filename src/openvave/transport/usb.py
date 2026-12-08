"""Read-only USB-MIDI transport for the TANK PRO through the Linux ALSA rawmidi device.

On USB each ``00 59`` frame travels as one SysEx message: ``F0``, the frame as a little-endian bit
stream cut into 7-bit bytes, ``F7`` (``specs/protocol/tank-pro.md``). Only the query and read
commands are ever put on the wire: :meth:`AlsaMidiTransport.write` refuses everything else.
"""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Callable
from pathlib import Path

from openvave.errors import (
    ConnectionLostError,
    NoDeviceFoundError,
    OpenvaveError,
    UnsafeCommandError,
)
from openvave.protocol.frame import QUERY, READ, decode_frame
from openvave.protocol.tank_pro_writes import is_allowed_write

trace = logging.getLogger("openvave.trace")

TANK_PRO_USB_ID = "3654:7756"
SYSEX_START, SYSEX_END = 0xF0, 0xF7
REALTIME = 0xF8
"""MIDI bytes from here up are real-time messages and may appear inside a SysEx."""


def pack_sysex(frame: bytes) -> bytes:
    """``frame`` as one SysEx message (8-bit bytes → 7-bit bytes, least significant bit first)."""
    bits = int.from_bytes(frame, "little")
    count = (len(frame) * 8 + 6) // 7
    body = bytes(bits >> (7 * i) & 0x7F for i in range(count))
    return bytes([SYSEX_START]) + body + bytes([SYSEX_END])


def unpack_sysex(body: bytes) -> bytes:
    """The frame carried by a SysEx ``body`` (without ``F0`` / ``F7``)."""
    bits = sum(byte << (7 * i) for i, byte in enumerate(body))
    size = len(body) * 7 // 8
    return (bits & ((1 << (8 * size)) - 1)).to_bytes(size, "little")


def find_tank_pro(proc: Path = Path("/proc/asound"), dev: Path = Path("/dev/snd")) -> Path:
    """The rawmidi device of the only TANK PRO on USB, matched by its USB id."""
    found: list[Path] = []
    for usbid in proc.glob("card*/usbid"):
        if usbid.read_text().strip().lower() == TANK_PRO_USB_ID:
            found += dev.glob(f"midiC{usbid.parent.name.removeprefix('card')}D*")
    if not found:
        raise NoDeviceFoundError("no TANK PRO found on USB (needs Linux with ALSA)")
    if len(found) > 1:
        raise OpenvaveError(f"{len(found)} TANK PRO pedals on USB; leave only one connected")
    return found[0]


def _open_device(path: Path) -> int:
    return os.open(path, os.O_RDWR | os.O_NONBLOCK)  # type: ignore[attr-defined,unused-ignore]


class AlsaMidiTransport:
    """:class:`~openvave.transport.Transport` over one ALSA rawmidi device; reads and
    allowlisted edit-buffer writes only."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._fd: int | None = None
        self._callback: Callable[[bytes], None] | None = None
        self._lost: Callable[[], None] | None = None
        self._sysex: bytearray | None = None

    def on_notify(self, callback: Callable[[bytes], None]) -> None:
        self._callback = callback

    def on_disconnect(self, callback: Callable[[], None]) -> None:
        """Called if the pedal is unplugged while open."""
        self._lost = callback

    async def open(self) -> None:
        self._sysex = None
        try:
            self._fd = _open_device(self._path)
        except OSError as err:
            raise ConnectionLostError(f"cannot open {self._path}: {err.strerror}") from err
        asyncio.get_running_loop().add_reader(self._fd, self._readable)

    async def write(self, frame: bytes) -> None:
        """Send one query, read or allowlisted edit-buffer write
        (:mod:`openvave.protocol.tank_pro_writes`, IR load included); any other frame raises
        :class:`UnsafeCommandError`."""
        if decode_frame(frame).command not in (QUERY, READ) and not is_allowed_write(frame):
            raise UnsafeCommandError("the USB transport sends no such write; frame not sent")
        if self._fd is None:
            raise ConnectionLostError("not connected")
        message = pack_sysex(frame)
        trace.debug("USB TX %s", message.hex(" "))
        try:
            sent = os.write(self._fd, message)
        except OSError as err:
            raise ConnectionLostError(f"write failed: {err.strerror}") from err
        if sent != len(message):
            raise ConnectionLostError(f"write failed: {sent} of {len(message)} bytes sent")

    async def close(self) -> None:
        fd, self._fd = self._fd, None
        if fd is not None:
            asyncio.get_running_loop().remove_reader(fd)
            os.close(fd)

    def _readable(self) -> None:
        assert self._fd is not None
        try:
            data = os.read(self._fd, 4096)
        except BlockingIOError:
            return
        except OSError:
            data = b""
        if not data:  # unplugged
            asyncio.get_running_loop().remove_reader(self._fd)
            if self._lost is not None:
                self._lost()
            return
        self._feed(data)

    def _feed(self, data: bytes) -> None:
        """Collect SysEx messages; every other MIDI message (footswitches, clock) is ignored."""
        for byte in data:
            if byte >= REALTIME:
                continue
            if byte == SYSEX_START:
                self._sysex = bytearray()
            elif byte < 0x80:
                if self._sysex is not None:
                    self._sysex.append(byte)
            else:
                body, self._sysex = self._sysex, None
                if byte == SYSEX_END and body:
                    trace.debug("USB RX f0 %s f7", body.hex(" "))
                    if self._callback is not None:
                        self._callback(unpack_sysex(bytes(body)))
