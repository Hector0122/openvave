"""TANK PRO: USB SysEx packing, model detection, read-only session and CLI against a simulated
rawmidi device (a socket pair answering from the committed capture)."""

from __future__ import annotations

import json
import os
import socket
import sys
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest

from openvave import cli
from openvave.backup import restore_problems
from openvave.errors import (
    HandshakeError,
    NoDeviceFoundError,
    OpenvaveError,
    ProtocolError,
    UnsafeCommandError,
)
from openvave.protocol import (
    WriteTarget,
    build_query,
    build_write,
    decode_frame,
    parse_identity,
    tank_pro_writes,
)
from openvave.session import TankG
from openvave.tank_pro import PRESET_COUNT, PRESET_SIZE, TankPro, preset_name, stored_preset
from openvave.transport import usb
from openvave.transport.fake import FakeTransport
from tests.support.captures import (
    CAPTURES_DIR,
    FW96_CONNECT,
    QUERY,
    ir_upload,
    lite_nam,
    load_capture,
)

CAP = load_capture(CAPTURES_DIR / "tankpro-fw40" / "20261208-usb-reads.jsonl")
NAK = bytes.fromhex("00 59 00 01 00 00 01 fe")
ACK = bytes.fromhex("00 59 00 01 00 00 00 ff")
BLANK = CAP.rx("stored preset 119 t4 0x0000B45C x388")[14:-1]
GLOBAL = CAP.rx("global t4 0x20000000 x4")[14:-1]
_STORED_BODY = bytes.fromhex("04 00 00 00 00 01 00 00 41")  # one byte into stored preset 0
STORED_WRITE = b"\x00\x59\x22\x09\x00\x00" + _STORED_BODY + bytes([~sum(_STORED_BODY) & 0xFF])
TANK_G_LED = build_write(WriteTarget.led_colour(), b"\xff\x00\x00")
posix = pytest.mark.skipif(sys.platform == "win32", reason="ALSA transport: POSIX file descriptors")


def _named(name: bytes) -> bytes:
    return name.ljust(20, b"\0") + BLANK[20:]


class Pedal:
    """The pedal's end of the simulated device."""

    def __init__(self, sock: socket.socket) -> None:
        self.sock = sock
        self.commands: list[int] = []
        self.identity = CAP.rx(QUERY)
        self.changes_while_read = False
        self.stored = b"".join(_named(b"P%d" % i) for i in range(PRESET_COUNT))
        self.current = bytearray(_named(b"EDITED"))
        self.commits = 0
        self.ir_frames: list[bytes] = []
        self.ir = bytearray(7836)  # the type-5 buffer: an IR (6164 bytes) or a NAM (7836)
        self.names = {  # type-5 model name tables, 14 bytes per name
            0x80000000: b"".join(b"CAB%d" % i + bytes(14 - len(b"CAB%d" % i)) for i in range(90)),
            0x90000000: bytes(90 * 14),
            0xA0000000: bytes(30 * 14),
        }

    def reply(self, frame: bytes) -> bytes:
        self.commands.append(frame[2])
        if frame[2] == 0x11:
            return self.identity
        body = frame[6:-1]
        address, length = int.from_bytes(body[1:5], "little"), int.from_bytes(body[5:8], "little")
        if frame[2] == 0x22 and body[0] == 5:  # IR buffer, audition, store
            self.ir_frames.append(frame)
            if address < len(self.ir):
                self.ir[address : address + length] = body[8:]
            elif address >= 0xF0000000:  # the store names the CAB / AMP after the IR / NAM
                cab = address >= 0xF0000100
                base = 0x80000000 if cab else 0x90000000
                at = (address - (0xF0000100 if cab else 0xF0000000)) * 14
                table = bytearray(self.names[base])
                table[at : at + 14] = self.ir[4:18]
                self.names[base] = bytes(table)
            return ACK
        if frame[2] == 0x23 and body[0] == 5:
            base = address & 0xFFF00000
            data = self.names[base][address - base : address - base + length]
            out = body + data
            return b"\0\x59\x23" + len(out).to_bytes(3, "little") + out + bytes([~sum(out) & 0xFF])
        if frame[2] == 0x22 and 0xE0000000 <= address < 0xE0000000 + PRESET_COUNT:
            index = address - 0xE0000000
            self.current = bytearray(self.stored[index * PRESET_SIZE : (index + 1) * PRESET_SIZE])
            return ACK
        if frame[2] == 0x22 and address == 0xF0000000:
            self.commits += 1
            return ACK
        if frame[2] == 0x22 and address < PRESET_COUNT * PRESET_SIZE:
            stored = bytearray(self.stored)
            stored[address : address + length] = body[8:]
            self.stored = bytes(stored)
            return ACK
        if frame[2] == 0x22 and 0x10000000 <= address < 0x10000000 + PRESET_SIZE:
            offset = address - 0x10000000
            self.current[offset : offset + length] = body[8:]
            return ACK
        data = {0x20000000: GLOBAL, 0x10000000: bytes(self.current)}.get(address)
        if data is None:
            data = self.stored[address : address + length]
            if self.changes_while_read and address == 7 * PRESET_SIZE:
                self.stored = self.stored.replace(b"P7\0", b"Q7\0")
        if frame[2] != 0x23 or body[0] != 4 or len(data) != length:
            return NAK
        out = body + data
        return b"\0\x59\x23" + len(out).to_bytes(3, "little") + out + bytes([~sum(out) & 0xFF])

    def serve(self) -> None:
        buffer = b""
        while chunk := self.sock.recv(4096):
            buffer += chunk
            while b"\xf7" in buffer:
                message, buffer = buffer.split(b"\xf7", 1)
                answer = usb.pack_sysex(self.reply(usb.unpack_sysex(message[1:])))
                # a footswitch message before, and a clock byte inside, the reply
                self.sock.sendall(b"\xb0\x1a\x7f" + answer[:9] + b"\xf8" + answer[9:])


@pytest.fixture
def pedal(monkeypatch: pytest.MonkeyPatch) -> Iterator[Pedal]:
    ours, theirs = socket.socketpair()
    ours.setblocking(False)
    simulated = Pedal(theirs)
    thread = threading.Thread(target=simulated.serve, daemon=True)
    thread.start()
    monkeypatch.setattr(usb, "find_tank_pro", lambda: Path("/dev/snd/midiC9D0"))
    monkeypatch.setattr(usb, "_open_device", lambda path: os.dup(ours.fileno()))
    yield simulated
    ours.close()
    theirs.shutdown(socket.SHUT_RDWR)
    thread.join(5)
    theirs.close()


# -- codec, identity, detection ---------------------------------------------------------------


def test_sysex_round_trips_every_captured_message() -> None:
    seen = 0
    for record in CAP.records:
        if "sysex" in record:
            frame, message = bytes.fromhex(record["hex"]), bytes.fromhex(record["sysex"])
            assert usb.pack_sysex(frame) == message
            assert usb.unpack_sysex(message[1:-1]) == frame
            seen += 1
    assert seen == 9


def test_identity() -> None:
    raw = decode_frame(CAP.rx(QUERY)).body
    identity = parse_identity(raw)
    assert (identity.name, identity.firmware, identity.firmware_untested) == ("TANK PRO", 40, False)
    # each model has its own tested firmware: 96 is the Tank-G's
    assert parse_identity(raw.replace(b"040", b"096")).firmware_untested is True


def _card(proc: Path, dev: Path, number: int, usbid: str) -> None:
    (proc / f"card{number}").mkdir(parents=True)
    (proc / f"card{number}" / "usbid").write_text(usbid + "\n")
    dev.mkdir(exist_ok=True)
    (dev / f"midiC{number}D0").touch()


def test_find_tank_pro_by_usb_id(tmp_path: Path) -> None:
    proc, dev = tmp_path / "asound", tmp_path / "snd"
    _card(proc, dev, 1, "4c4a:c755")  # a Tank-G
    with pytest.raises(NoDeviceFoundError):
        usb.find_tank_pro(proc, dev)
    _card(proc, dev, 2, "3654:7756")
    assert usb.find_tank_pro(proc, dev) == dev / "midiC2D0"
    _card(proc, dev, 3, "3654:7756")
    with pytest.raises(OpenvaveError, match="2 TANK PRO"):
        usb.find_tank_pro(proc, dev)


def test_stored_preset_targets_and_name() -> None:
    assert stored_preset(119).address == 119 * 388
    for index in (-1, 120):
        with pytest.raises(ValueError):
            stored_preset(index)
    assert preset_name(BLANK) == "USER PRESET 120"


# -- every other write is blocked --------------------------------------------------------------


async def test_tank_g_session_refuses_a_tank_pro() -> None:
    fake = FakeTransport({"query": (build_query(), CAP.rx(QUERY))})
    with pytest.raises(HandshakeError, match="TANK PRO"):
        async with TankG.over(fake):
            pass
    assert fake.sent == [build_query()]


async def test_tank_pro_session_refuses_a_tank_g_and_other_writes() -> None:
    tank_g = FakeTransport({"query": (build_query(), load_capture(FW96_CONNECT).rx(QUERY))})
    with pytest.raises(HandshakeError, match="TANK-Gv2"):
        async with TankPro.over(tank_g):
            pass
    fake = FakeTransport({"query": (build_query(), CAP.rx(QUERY))})
    async with TankPro.over(fake) as pro:
        for frame in (STORED_WRITE, TANK_G_LED):
            with pytest.raises(UnsafeCommandError):
                await pro._link._request(frame)
    assert fake.sent == [build_query()]


@posix
async def test_usb_transport_never_sends_another_write(pedal: Pedal) -> None:
    transport = usb.AlsaMidiTransport(Path("x"))
    await transport.open()
    try:
        for frame in (STORED_WRITE, TANK_G_LED):
            with pytest.raises(UnsafeCommandError):
                await transport.write(frame)
    finally:
        await transport.close()
    assert pedal.commands == []


# -- edit-buffer writes (the only ones allowed) -------------------------------------------------


@posix
async def test_controls_change_only_their_bytes_of_the_current_preset(pedal: Pedal) -> None:
    before = bytes(pedal.current)
    async with TankPro.connect_usb() as pro:
        await pro.set_switch("WAH", True)
        await pro.set_value("AMP", 0, 30)
        await pro.set_value("EQ", 2, -6)
        await pro.set_volume(23)
        await pro.set_model("REV", 1)
        await pro.set_chain(["WAH", "FX1", "DS", "AMP", "CAB", "EQ", "MOD", "FX2", "DLY", "REV"])
        after = await pro.current_preset()
        with pytest.raises(ValueError):
            await pro.set_chain(["WAH"] * 10)
        with pytest.raises(UnsafeCommandError):
            await pro.set_model("REV", 18)
        with pytest.raises(UnsafeCommandError):
            await pro.set_volume(101)
        with pytest.raises(ValueError):
            await pro.set_value("AMP", 12, 1)
    assert after == bytes(pedal.current)
    changed = [i for i in range(PRESET_SIZE) if before[i] != after[i]]
    assert set(changed) <= {44, 160, 161, 212, 213, 20, 21, 63, *range(36, 42)}
    assert after[63] == 1 and after[34:44] == bytes([0, 1, 3, 4, 5, 6, 7, 2, 8, 9])
    assert after[44] == 1 and after[160:162] == b"\x1e\x00" and after[20] == 23
    assert int.from_bytes(after[212:214], "little", signed=True) == -6
    assert pedal.stored == b"".join(_named(b"P%d" % i) for i in range(PRESET_COUNT))


@posix
def test_ui_save_renames_stores_commits_and_keeps_the_old_slot(
    pedal: Pedal, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from openvave import tank_pro_ui

    monkeypatch.setenv("OPENVAVE_BACKUP_DIR", str(tmp_path))
    pedal.current[160] = 33  # an unsaved edit
    before = pedal.stored
    shown = tank_pro_ui.handle(TankPro.connect_usb, {"kind": "save", "name": "NUEVO TONO"})
    slot = 4  # the captured global block: preset index 4
    saved = pedal.stored[slot * PRESET_SIZE : (slot + 1) * PRESET_SIZE]
    assert saved[:20] == b"NUEVO TONO".ljust(20, b"\0") and saved[160] == 33
    assert pedal.commits == 1 and shown["name"] == "NUEVO TONO" and shown["slot"] == "2A"
    assert all(
        pedal.stored[i * PRESET_SIZE : (i + 1) * PRESET_SIZE]
        == before[i * PRESET_SIZE : (i + 1) * PRESET_SIZE]
        for i in range(PRESET_COUNT)
        if i != slot
    )
    (kept,) = (tmp_path / "tankpro-slots").glob("*-2A.json")
    assert json.loads(kept.read_text())["name"] == "P4"
    for bad in ("é", "X" * 21):
        with pytest.raises((ValueError, UnsafeCommandError)):
            tank_pro_ui.handle(TankPro.connect_usb, {"kind": "save", "name": bad})
    assert pedal.commits == 1


@posix
def test_ui_copies_swaps_and_restores_stored_presets_with_backups(
    pedal: Pedal, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from openvave import tank_pro_ui

    monkeypatch.setenv("OPENVAVE_BACKUP_DIR", str(tmp_path))

    def names() -> list[bytes]:
        return [
            pedal.stored[i * PRESET_SIZE : i * PRESET_SIZE + 20].rstrip(b"\0")
            for i in range(PRESET_COUNT)
        ]

    original = names()
    pedal.current[160] = 33  # an unsaved edit of the current preset (index 4, "2A")
    # copy 30D over 30C: only 30C changes, the current preset keeps its edit
    tank_pro_ui.handle(TankPro.connect_usb, {"kind": "copy", "from": 119, "to": 118})
    assert names()[118] == b"P119" and names()[119] == b"P119"
    assert [n for i, n in enumerate(names()) if i != 118] == [
        n for i, n in enumerate(original) if i != 118
    ]
    assert pedal.current[160] == 33 and pedal.commits == 1
    # swap 1A and the current slot 2A: both change, and the pedal reloads 2A (now P0)
    shown = tank_pro_ui.handle(TankPro.connect_usb, {"kind": "swap", "from": 0, "to": 4})
    assert names()[0] == b"P4" and names()[4] == b"P0" and shown["name"] == "P0"
    assert pedal.commits == 3
    # every overwritten slot was backed up first, newest first in the list
    rows = tank_pro_ui.backups_json()
    assert [(r["slot"], r["name"]) for r in rows] == [("1A", "P0"), ("2A", "P4"), ("30C", "P118")]
    # undo the copy: 30C comes back, and what it held before the undo is backed up too
    old = next(r for r in rows if r["slot"] == "30C")
    tank_pro_ui.handle(TankPro.connect_usb, {"kind": "restore", "file": old["file"]})
    assert names()[118] == b"P118" and len(tank_pro_ui.backups_json()) == 4
    commits, stored = pedal.commits, pedal.stored
    for bad in (
        {"kind": "copy", "from": 3, "to": 3},
        {"kind": "copy", "from": 3, "to": 120},
        {"kind": "restore", "file": "../tone3000-loaded.jsonl"},
        {"kind": "restore", "file": "missing.json"},
    ):
        with pytest.raises((ValueError, UnsafeCommandError)):
            tank_pro_ui.handle(TankPro.connect_usb, bad)
    assert (pedal.commits, pedal.stored) == (commits, stored)


def test_ui_exports_all_presets_and_imports_one_into_any_slot(
    pedal: Pedal, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from openvave import tank_pro_ui

    monkeypatch.setenv("OPENVAVE_BACKUP_DIR", str(tmp_path))
    doc = tank_pro_ui.export_json(TankPro.connect_usb)
    assert doc["kind"] == "openvave.tank-pro-backup" and len(doc["presets"]) == PRESET_COUNT
    row = doc["presets"][7]
    assert (row["index"], row["name"]) == (7, "P7")
    assert pedal.commits == 0  # exporting only reads
    # the file's preset 7 goes into 30D; 30D is backed up first
    raw = bytes.fromhex(row["raw"].replace(" ", ""))
    tank_pro_ui.handle(TankPro.connect_usb, {"kind": "import", "to": 119, "raw": row["raw"]})
    assert pedal.stored[119 * PRESET_SIZE : 120 * PRESET_SIZE] == raw and pedal.commits == 1
    assert [(r["slot"], r["name"]) for r in tank_pro_ui.backups_json()] == [("30D", "P119")]
    commits, stored = pedal.commits, pedal.stored
    bad_switch = raw[:44] + b"\x07" + raw[45:]
    for bad in (
        {"kind": "import", "to": 120, "raw": row["raw"]},
        {"kind": "import", "to": 3, "raw": (raw[:364] + b"XXXX" + raw[368:]).hex()},
        {"kind": "import", "to": 3, "raw": bad_switch.hex()},
        {"kind": "import", "to": 3, "raw": raw[:-1].hex()},
    ):
        with pytest.raises((ValueError, UnsafeCommandError)):
            tank_pro_ui.handle(TankPro.connect_usb, bad)
    assert (pedal.commits, pedal.stored) == (commits, stored)


def test_ui_renames_a_stored_preset_without_loading_it(
    pedal: Pedal, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from openvave import tank_pro_ui

    monkeypatch.setenv("OPENVAVE_BACKUP_DIR", str(tmp_path))
    before = pedal.stored[9 * PRESET_SIZE : 10 * PRESET_SIZE]
    pedal.current[160] = 33  # an unsaved edit of the current preset (index 4): it stays
    tank_pro_ui.handle(TankPro.connect_usb, {"kind": "rename", "to": 9, "name": " Mi tono 2 "})
    after = pedal.stored[9 * PRESET_SIZE : 10 * PRESET_SIZE]
    assert preset_name(after) == "Mi tono 2" and after[20:] == before[20:]  # only the name
    assert pedal.current[160] == 33 and pedal.commits == 1
    assert [(r["slot"], r["name"]) for r in tank_pro_ui.backups_json()] == [("3B", "P9")]
    # renaming the current slot reloads it, so the app shows the new name
    shown = tank_pro_ui.handle(TankPro.connect_usb, {"kind": "rename", "to": 4, "name": "Otro"})
    assert shown["name"] == "Otro"
    commits, stored = pedal.commits, pedal.stored
    for bad in ("", "   ", "x" * 21, "Canción", "a\tb"):
        with pytest.raises(ValueError):
            tank_pro_ui.handle(TankPro.connect_usb, {"kind": "rename", "to": 9, "name": bad})
    with pytest.raises(ValueError):
        tank_pro_ui.handle(TankPro.connect_usb, {"kind": "rename", "to": 120, "name": "ok"})
    assert (pedal.commits, pedal.stored) == (commits, stored)


@posix
def test_ui_api_changes_the_pedal_and_shows_it(pedal: Pedal) -> None:
    import urllib.error
    import urllib.request

    from openvave import tank_pro_ui

    server = tank_pro_ui.serve(0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"

    def post(change: dict[str, object]) -> dict[str, object]:
        request = urllib.request.Request(
            base + "/api/change", json.dumps(change).encode(), {"Content-Type": "application/json"}
        )
        with urllib.request.urlopen(request, timeout=5) as reply:
            return json.loads(reply.read())  # type: ignore[no-any-return]

    try:
        with urllib.request.urlopen(base + "/", timeout=5) as page:
            assert b"TANK PRO" in page.read()
        pedal.commands.clear()
        with urllib.request.urlopen(base + "/api/presets", timeout=30) as reply:
            rows = json.loads(reply.read())
        assert len(rows) == PRESET_COUNT and set(pedal.commands) == {0x11, 0x23}  # reads only
        assert (rows[0]["slot"], rows[0]["name"]) == ("1A", "P0")
        assert set(rows[0]["uses"]) == {"DS", "AMP", "CAB"}  # models, to mark free IR/NAM slots
        with urllib.request.urlopen(base + "/api/export", timeout=30) as reply:
            exported = json.loads(reply.read())
        assert exported["kind"] == "openvave.tank-pro-backup"
        assert len(exported["presets"]) == PRESET_COUNT
        assert (rows[119]["slot"], rows[119]["name"]) == ("30D", "P119")
        assert post({"kind": "load", "index": 118})["name"] == "P118"
        assert bytes(pedal.current) == _named(b"P118")
        assert post({"kind": "load", "index": 4})["modified"] is False  # just loaded: as stored
        shown = post({"kind": "value", "block": "AMP", "index": 0, "value": 30})
        assert shown["modified"] is True  # an unsaved edit
        amp = next(b for b in shown["blocks"] if b["block"] == "AMP")  # type: ignore[union-attr]
        assert pedal.current[160] == 30 and amp["params"][0]["value"] == 30
        shown = post({"kind": "switch", "block": "REV", "on": True})
        assert pedal.current[53] == 1
        assert next(b for b in shown["blocks"] if b["block"] == "REV")["on"] is True  # type: ignore[union-attr]
        shown = post({"kind": "model", "block": "AMP", "model": 3})
        assert pedal.current[58] == 3
        amp = next(b for b in shown["blocks"] if b["block"] == "AMP")  # type: ignore[union-attr]
        assert amp["model_name"] == "CT-RAND666-DS"
        with urllib.request.urlopen(base + "/api/models", timeout=5) as reply:
            models = json.loads(reply.read())
        assert len(models["AMP"]) == 90 and models["REV"][1] == "Hall"
        order = ["WAH", "FX1", "FX2", "AMP", "DS", "CAB", "EQ", "MOD", "DLY", "REV"]
        shown = post({"kind": "chain", "order": order})  # DS dragged after AMP
        assert shown["chain"] == order and pedal.current[34:44] == bytes(
            [0, 1, 2, 4, 3, 5, 6, 7, 8, 9]
        )
        before = bytes(pedal.current)
        for bad in (
            {"kind": "chain", "order": order[:9]},
            {"kind": "chain", "order": [*order[:9], "WAH"]},
            {"kind": "volume", "value": 500},
            {"kind": "value", "block": "X"},
            {"kind": "model", "block": "REV", "model": 40},
        ):
            with pytest.raises(urllib.error.HTTPError) as err:
                post(bad)
            assert err.value.code == 400
        assert bytes(pedal.current) == before
        with urllib.request.urlopen(base + "/icon.svg", timeout=5) as icon:
            assert icon.headers["Content-Type"] == "image/svg+xml" and b"<svg" in icon.read()
        # Another web site can post text/plain without a CORS preflight, or rebind its DNS name.
        sneaky = json.dumps({"kind": "switch", "block": "REV", "on": False}).encode()
        pedal.commands.clear()
        for headers in (
            {"Content-Type": "text/plain"},
            {"Content-Type": "application/json", "Host": "evil.example:80"},
        ):
            request = urllib.request.Request(base + "/api/change", sneaky, headers)
            with pytest.raises(urllib.error.HTTPError) as err:
                urllib.request.urlopen(request, timeout=5)
            assert err.value.code == 403
        assert pedal.commands == [] and pedal.current[53] == 1
    finally:
        server.shutdown()
        server.server_close()


@posix
def test_ui_loads_an_ir_into_cab_58_and_selects_it(pedal: Pedal) -> None:
    import base64
    import io
    import wave

    from openvave import tank_pro_ui

    samples, captured = ir_upload()
    out = io.BytesIO()
    with wave.open(out, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(3)
        wav.setframerate(44100)
        wav.writeframes(b"".join(s.to_bytes(3, "little", signed=True) for s in samples))
    file = base64.b64encode(out.getvalue()).decode()
    change = {"kind": "ir", "model": 57, "name": "openvave-prue", "wav": file}
    shown = tank_pro_ui.handle(TankPro.connect_usb, change)
    assert pedal.ir_frames == captured  # exactly what M-EFCS sent
    assert pedal.current[54 + 5] == 57  # the current preset now uses CAB #58
    assert next(b for b in shown["blocks"] if b["block"] == "CAB")["model"] == 57
    with_names = tank_pro_ui.models_json(TankPro.connect_usb)
    assert with_names["CAB"][57] == "openvave-prue"  # the pedal's own list shows the IR
    assert with_names["CAB"][0] == "CAB0" and with_names["AMP"][0] == "CT-RJ20-CL"  # blank → manual
    pedal.ir_frames.clear()
    for bad in ({**change, "model": 90}, {**change, "name": "ñ"}, {**change, "wav": "AAAA"}):
        with pytest.raises((ValueError, UnsafeCommandError)):
            tank_pro_ui.handle(TankPro.connect_usb, bad)
    assert pedal.ir_frames == []


@posix
def test_ui_loads_a_nam_into_amp_89_and_selects_it(pedal: Pedal) -> None:
    import base64

    from openvave import tank_pro_ui
    from openvave.tank_pro_nam import WEIGHTS, nam_buffer

    nam = lite_nam([((k * 37) % 101 - 50) / 5000 for k in range(WEIGHTS)])
    file = base64.b64encode(json.dumps(nam).encode()).decode()
    change = {"kind": "nam", "model": 88, "name": "Boss SD-1 L-1", "nam": file}
    shown = tank_pro_ui.handle(TankPro.connect_usb, change)
    upload = tank_pro_writes.build_nam_upload(nam_buffer(nam, "Boss SD-1 L-1"))
    expected = [*upload, tank_pro_writes.build_nam_audition(), *upload]
    assert pedal.ir_frames == [*expected, tank_pro_writes.build_nam_store(88)]  # M-EFCS's order
    assert pedal.current[54 + 4] == 88  # the current preset now uses AMP #89
    assert next(b for b in shown["blocks"] if b["block"] == "AMP")["model"] == 88
    assert tank_pro_ui.models_json(TankPro.connect_usb)["AMP"][88] == "Boss SD-1 L-1"
    pedal.ir_frames.clear()
    a1 = base64.b64encode(json.dumps({**nam, "architecture": "WaveNet"}).encode()).decode()
    for bad in (
        {**change, "model": 90},
        {**change, "name": "ñ"},
        {**change, "nam": "AAAA"},
        {**change, "nam": a1},
        {**change, "buffer": "NAM"},
    ):
        with pytest.raises((ValueError, UnsafeCommandError)):
            tank_pro_ui.handle(TankPro.connect_usb, bad)
    assert pedal.ir_frames == []


@posix
def test_tone3000_loads_an_a2_nam_into_an_amp(
    pedal: Pedal, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from openvave import tank_pro_ui, tone3000
    from openvave.tank_pro_nam import WEIGHTS

    nam = json.dumps(lite_nam([0.001] * WEIGHTS)).encode()

    def fake(method: str, url: str, form: dict[str, str] | None, token: str | None) -> bytes:
        if url.endswith("/tones/9"):
            user = {"username": "ampguy"}
            tone = {"id": 9, "title": "SD-1", "user": user, "license": "t3k", "format": "nam"}
            return json.dumps(tone).encode()
        if "/models?tone_id=9" in url:
            files = [
                {
                    "id": 1,
                    "name": "SD-1 A1",
                    "architecture_version": "1",
                    "model_url": "https://www.tone3000.com/f/1",
                },
                {
                    "id": 2,
                    "name": "SD-1 Lite",
                    "architecture_version": "2",
                    "model_url": "https://www.tone3000.com/f/2",
                },
            ]
            return json.dumps({"data": files, "total_pages": 1}).encode()
        if url == "https://www.tone3000.com/f/2":
            return nam
        if url == "https://www.tone3000.com/f/1":
            return json.dumps({"architecture": "WaveNet", "weights": [0.0] * 13802}).encode()
        raise AssertionError(url)

    (tmp_path / "openvave").mkdir()
    (tmp_path / "openvave" / "tone3000-token.json").write_text(
        '{"access_token": "A", "expires_at": 4e9}'
    )
    monkeypatch.setenv("OPENVAVE_BACKUP_DIR", str(tmp_path / "backups"))
    monkeypatch.setattr(tank_pro_ui, "ACCOUNT", tone3000.Account(fake, tmp_path / "openvave"))
    tone = tone3000.tone_with_models(tank_pro_ui.ACCOUNT, 9)
    assert tone["format"] == "nam" and [m["architecture"] for m in tone["models"]] == ["1", "2"]
    change = {"kind": "t3k_nam", "model": 88, "tone_id": 9, "model_id": 2}
    shown = tank_pro_ui.handle(TankPro.connect_usb, change)
    assert pedal.ir_frames[-1] == tank_pro_writes.build_nam_store(88)
    assert pedal.ir_frames[0][14:32] == b"NAM\0SD-1 Lite\0\0\0\0\0"
    assert next(b for b in shown["blocks"] if b["block"] == "AMP")["model"] == 88
    (log,) = (tmp_path / "backups").glob("tone3000-loaded.jsonl")
    entry = json.loads(log.read_text())
    assert (entry["amp"], entry["creator"], entry["license"]) == (89, "ampguy", "t3k")
    pedal.ir_frames.clear()
    with pytest.raises(ValueError, match="A1"):  # the A1 file is refused before any write
        tank_pro_ui.handle(TankPro.connect_usb, {**change, "model_id": 1})
    assert pedal.ir_frames == []


@posix
def test_tone3000_sign_in_then_load_the_chosen_ir(
    pedal: Pedal, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import io
    import urllib.error
    import urllib.parse
    import urllib.request
    import wave

    from openvave import tank_pro_ui, tone3000

    samples, _ = ir_upload()
    out = io.BytesIO()
    with wave.open(out, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(3)
        wav.setframerate(44100)
        wav.writeframes(b"".join(s.to_bytes(3, "little", signed=True) for s in samples))
    calls: list[tuple[str, dict[str, str] | None, str | None]] = []

    def fake(method: str, url: str, form: dict[str, str] | None, token: str | None) -> bytes:
        calls.append((url, form, token))
        if url.endswith("/oauth/token"):
            return json.dumps(
                {"access_token": "A", "refresh_token": "R", "expires_in": 60}
            ).encode()
        if url.endswith("/tones/5"):
            user = {"username": "cabguy"}
            return json.dumps(
                {"id": 5, "title": "Mesa 4x12", "user": user, "license": "cc-by"}
            ).encode()
        if "/models?tone_id=5" in url:
            model = {"id": 7, "name": "SM57 Cañón", "model_url": "https://www.tone3000.com/f/7"}
            return json.dumps({"data": [model], "total_pages": 1}).encode()
        if url == "https://www.tone3000.com/f/7":
            return out.getvalue()
        raise AssertionError(url)

    (tmp_path / "openvave").mkdir()
    (tmp_path / "openvave" / "tone3000.json").write_text('{"client_id": "t3k_pub_TEST"}')
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    monkeypatch.setenv("OPENVAVE_BACKUP_DIR", str(tmp_path / "backups"))
    monkeypatch.setattr(tank_pro_ui, "ACCOUNT", tone3000.Account(fake, tmp_path / "openvave"))

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args: object, **kwargs: object) -> None:
            return None

    opener = urllib.request.build_opener(NoRedirect)
    server = tank_pro_ui.serve(0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"

    def go(path: str) -> str:
        with pytest.raises(urllib.error.HTTPError) as err:
            opener.open(base + path, timeout=5)
        assert err.value.code == 302
        return str(err.value.headers["Location"])

    try:
        # 1. the button sends the user to TONE3000's Select page with a fresh state
        login = urllib.parse.urlsplit(go("/tone3000/login?format=ir"))
        query = dict(urllib.parse.parse_qsl(login.query))
        assert login.netloc == "www.tone3000.com" and query["prompt"] == "select_tone"
        assert query["redirect_uri"] == f"{base}/tone3000/callback"
        # 2. a callback this app did not start is refused, and no token is asked for
        with pytest.raises(urllib.error.HTTPError) as err:
            opener.open(base + "/tone3000/callback?state=FORGED&code=X&tone_id=5", timeout=5)
        assert err.value.code == 502 and calls == []
        # 3. TONE3000 comes back with the pick: sign in, then show the tone in the app
        back = f"/tone3000/callback?state={query['state']}&code=CODE&tone_id=5"
        assert go(back) == "/#t3k=5"
        assert calls[0][1] is not None and calls[0][1]["code"] == "CODE"
        with urllib.request.urlopen(base + "/api/tone3000/tone?id=5", timeout=5) as reply:
            tone = json.loads(reply.read())
        assert tone["creator"] == "cabguy" and tone["models"][0]["id"] == 7
        with urllib.request.urlopen(base + "/tone3000.svg", timeout=5) as logo:
            assert b"<svg" in logo.read()
    finally:
        server.shutdown()
        server.server_close()
    # 4. load the chosen file into CAB #11: downloaded with the token, stored, attributed
    change = {"kind": "t3k_ir", "model": 10, "tone_id": 5, "model_id": 7}
    shown = tank_pro_ui.handle(TankPro.connect_usb, change)
    assert calls[-1] == ("https://www.tone3000.com/f/7", None, "A")
    header = next(
        f for f in pedal.ir_frames if f[11:14] == b"\x14\x00\x00"
    )  # the 20-byte name write
    assert header[14:32] == b"CAB\0SM57 Canon\0\0\0\0"
    assert pedal.ir_frames[-1] == tank_pro_writes.build_ir_store(10)
    assert pedal.current[59] == 10
    assert next(b for b in shown["blocks"] if b["block"] == "CAB")["model"] == 10
    (log,) = (tmp_path / "backups").glob("tone3000-loaded.jsonl")
    entry = json.loads(log.read_text())
    assert (entry["cab"], entry["creator"], entry["license"]) == (11, "cabguy", "cc-by")
    with pytest.raises(ValueError):  # a file that is not part of the tone
        tank_pro_ui.handle(TankPro.connect_usb, {**change, "model_id": 8})


# -- session and CLI over the simulated device ------------------------------------------------


@posix
async def test_unplugged_pedal_fails_the_request(pedal: Pedal) -> None:
    async with TankPro.connect_usb() as pro:
        assert await pro.global_block() == GLOBAL
        pedal.sock.shutdown(socket.SHUT_RDWR)
        with pytest.raises(OpenvaveError, match="disconnected|write failed"):
            await pro.global_block()


@posix
def test_cli_info_and_dump(pedal: Pedal, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["info", "--usb"]) == 0
    out = capsys.readouterr().out
    assert "TANK PRO  (firmware 40)" in out and "EDITED  (388 bytes)" in out
    assert cli.main(["preset", "dump", "--usb", "--json"]) == 0
    document = json.loads(capsys.readouterr().out)
    assert document["command"] == "preset dump"
    assert bytes.fromhex(document["preset"]["raw"]) == _named(b"EDITED")
    assert set(pedal.commands) == {0x11, 0x23}


@posix
def test_cli_backup_holds_every_preset(pedal: Pedal, tmp_path: Path) -> None:
    path = tmp_path / "backup.json"
    assert cli.main(["preset", "backup", "--usb", "--output", str(path)]) == 0
    document = json.loads(path.read_text())
    assert b"".join(bytes.fromhex(p["raw"]) for p in document["presets"]) == pedal.stored
    assert [p["name"] for p in document["presets"]] == [f"P{i}" for i in range(120)]
    assert set(pedal.commands) == {0x11, 0x23}
    assert restore_problems(document)  # never accepted by a Tank-G restore


@posix
async def test_backup_detects_a_change_between_passes(pedal: Pedal) -> None:
    pedal.changes_while_read = True
    async with TankPro.connect_usb() as pro:
        with pytest.raises(ProtocolError, match="preset index 7$"):
            await pro.backup()


def test_cli_usb_is_only_for_reads(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["info", "--usb", "--device", "x"]) == 2
    assert cli.main(["preset", "select", "1A", "--usb"]) == 2
    assert cli.main(["set", "gain", "5", "--usb"]) == 2
    capsys.readouterr()


@posix
def test_ui_searches_tone3000_through_the_app(
    pedal: Pedal, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import urllib.error
    import urllib.request

    from openvave import tank_pro_ui, tone3000

    asked: list[str] = []

    def fake(method: str, url: str, form: dict[str, str] | None, token: str | None) -> bytes:
        asked.append(url)
        assert token == "A" and "/tones/search?" in url
        tone = {"id": 4, "title": "Plexi", "user": {"username": "u"}, "models_count": 2}
        return json.dumps({"data": [tone], "page": 1, "total_pages": 1}).encode()

    (tmp_path / "openvave").mkdir()
    monkeypatch.setattr(tank_pro_ui, "ACCOUNT", tone3000.Account(fake, tmp_path / "openvave"))
    server = tank_pro_ui.serve(0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}/api/tone3000/search"
    try:
        # not signed in yet: the app says so (the page then offers "Entrar a TONE3000")
        with pytest.raises(urllib.error.HTTPError) as failed:
            urllib.request.urlopen(base + "?q=plexi&format=nam", timeout=5)
        assert "entra a TONE3000" in json.loads(failed.value.read())["error"] and not asked
        (tmp_path / "openvave" / "tone3000-token.json").write_text(
            '{"access_token": "A", "expires_at": 4e9}'
        )
        with urllib.request.urlopen(base + "?q=plexi&format=nam&gear=pedal", timeout=5) as reply:
            found = json.loads(reply.read())
        assert [t["title"] for t in found["tones"]] == ["Plexi"]
        assert "architecture=2" in asked[-1] and "gears=pedal" in asked[-1]
        with pytest.raises(urllib.error.HTTPError) as failed:
            urllib.request.urlopen(base + "?q=x&format=zip", timeout=5)
        assert failed.value.code == 400
    finally:
        server.shutdown()
        server.server_close()
