"""``openvave ui --usb``: a local web page to see and change the TANK PRO's current preset.

Serves one page and a small JSON API on 127.0.0.1. Every request opens its own USB session, so the
pedal stays usable by hand between requests. Changes are never saved on the pedal.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from importlib.resources import files
from pathlib import Path
from typing import Any

from openvave.errors import OpenvaveError, UnsafeCommandError
from openvave.tank_pro import TankPro, blocks, chain, describe_model, preset_name
from openvave.tank_pro_models import BLOCKS, model_names

Connect = Callable[[], TankPro]


def preset_json(data: bytes) -> dict[str, Any]:
    """The current preset as the page shows it."""
    found = blocks(data)
    for block in found:
        _, names = describe_model(block["block"], block["model"])
        block["params"] = [
            {"index": k, "name": name, "value": block["params"][name]}
            for k, name in enumerate(names)
        ]
    return {
        "name": preset_name(data),
        "volume": int.from_bytes(data[20:22], "little"),
        "bpm": int.from_bytes(data[22:24], "little"),
        "chain": chain(data),
        "blocks": found,
    }


def slot_label(index: int) -> str:
    """``0`` → ``1A`` … ``119`` → ``30D``, as on the pedal."""
    return f"{index // 4 + 1}{'ABCD'[index % 4]}"


def presets_json(stored: tuple[bytes, ...]) -> list[dict[str, Any]]:
    """One summary row per stored preset."""
    rows = []
    for index, data in enumerate(stored):
        found = {b["block"]: b for b in blocks(data)}
        rows.append(
            {
                "index": index,
                "slot": slot_label(index),
                "name": preset_name(data),
                "volume": int.from_bytes(data[20:22], "little"),
                "on": [name for name in chain(data) if found[name]["on"]],
                "amp": found["AMP"]["model_name"],
                "ds": found["DS"]["model_name"],
                "cab": found["CAB"]["model_name"],
            }
        )
    return rows


def handle_presets(connect: Connect) -> list[dict[str, Any]]:
    """Read every stored preset (no writes)."""

    async def run() -> tuple[bytes, ...]:
        async with connect() as pedal:
            return await pedal.stored_presets()

    return presets_json(asyncio.run(run()))


async def _apply(pedal: TankPro, change: dict[str, Any]) -> None:
    kind = change.get("kind")
    if kind == "switch":
        await pedal.set_switch(_block(change), bool(change["on"]))
    elif kind == "value":
        await pedal.set_value(_block(change), int(change["index"]), int(change["value"]))
    elif kind == "model":
        await pedal.set_model(_block(change), int(change["model"]))
    elif kind == "load":
        await pedal.load_preset(int(change["index"]))
    elif kind == "save":
        index = change.get("index")
        index = int(index) if index is not None else (await pedal.global_block())[1]
        _keep(index, await pedal.read_stored(index))
        await pedal.save_current(index, change.get("name"))
    elif kind == "volume":
        await pedal.set_volume(int(change["value"]))
    else:
        raise ValueError(f"unknown change {kind!r}")


def _block(change: dict[str, Any]) -> str:
    block = change.get("block")
    if block not in BLOCKS:
        raise ValueError(f"unknown block {block!r}")
    return str(block)


def _keep(index: int, old: bytes) -> Path:
    """Copy of a stored preset about to be overwritten, so a save can be undone by hand."""
    from openvave.cli.files import default_backup_dir

    folder = default_backup_dir() / "tankpro-slots"
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    path = folder / f"{stamp}-{slot_label(index)}.json"
    document = {"slot": slot_label(index), "index": index, "name": preset_name(old)}
    path.write_text(json.dumps({**document, "raw": old.hex(" ")}, indent=1))
    return path


def handle(connect: Connect, change: dict[str, Any] | None) -> dict[str, Any]:
    """Apply ``change`` (if any) and return the preset read back afterwards."""

    async def run() -> tuple[bytes, bytes]:
        async with connect() as pedal:
            if change is not None:
                await _apply(pedal, change)
            return await pedal.current_preset(), await pedal.global_block()

    data, global_block = asyncio.run(run())
    return {**preset_json(data), "index": global_block[1], "slot": slot_label(global_block[1])}


def make_handler(connect: Connect) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/":
                page = files("openvave").joinpath("tank_pro_ui.html").read_bytes()
                self._send(200, page, "text/html; charset=utf-8")
            elif self.path == "/api/models":
                body = json.dumps({b: model_names(b) for b in BLOCKS}).encode()
                self._send(200, body, "application/json")
            elif self.path == "/api/presets":
                self._answer(lambda: handle_presets(connect))
            elif self.path == "/api/preset":
                self._answer(lambda: handle(connect, None))
            else:
                self._send(404, b"not found", "text/plain")

        def do_POST(self) -> None:  # noqa: N802
            if self.path != "/api/change":
                self._send(404, b"not found", "text/plain")
                return
            try:
                change = json.loads(self.rfile.read(int(self.headers["Content-Length"] or 0)))
            except (ValueError, TypeError):
                self._send(400, b'{"error": "body is not JSON"}', "application/json")
                return
            self._answer(lambda: handle(connect, change))

        def _answer(self, work: Callable[[], Any]) -> None:
            try:
                status, body = 200, work()
            except (ValueError, KeyError, TypeError, UnsafeCommandError) as err:
                status, body = 400, {"error": str(err)}
            except OpenvaveError as err:
                status, body = 502, {"error": str(err)}
            self._send(status, json.dumps(body).encode(), "application/json")

        def _send(self, status: int, body: bytes, kind: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            pass

    return Handler


def serve(port: int, connect: Connect = TankPro.connect_usb) -> HTTPServer:
    """A server bound to 127.0.0.1 (one request at a time); call ``serve_forever()`` on it."""
    return HTTPServer(("127.0.0.1", port), make_handler(connect))
