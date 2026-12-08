"""``openvave ui --usb``: a local web page to edit, load and save TANK PRO presets.

Serves one page and a small JSON API on 127.0.0.1. Every request opens its own USB session, so the
pedal stays usable by hand between requests. Edits only sound on the pedal until the page's save.
The installed app (not a development checkout) can update itself from the fork's GitHub releases.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import html
import json
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import unicodedata
import urllib.parse
import urllib.request
import webbrowser
from collections.abc import Callable
from datetime import datetime
from http.server import BaseHTTPRequestHandler, HTTPServer
from importlib import metadata
from importlib.resources import files
from pathlib import Path
from typing import Any

from openvave import tone3000
from openvave.errors import OpenvaveError, UnsafeCommandError
from openvave.protocol.tank_pro_writes import preset_problem
from openvave.tank_pro import (
    NAME_SIZE,
    NAME_TABLES,
    PRESET_COUNT,
    TankPro,
    blocks,
    chain,
    describe_model,
    preset_name,
    read_ir_wav,
)
from openvave.tank_pro_models import BLOCKS, model_names
from openvave.tank_pro_nam import nam_buffer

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
                "uses": {block: found[block]["model"] for block in ("DS", "AMP", "CAB")},
            }
        )
    return rows


def models_json(connect: Connect) -> dict[str, list[str]]:
    """Model names per block: the manual's, or the pedal's where it lists another (a loaded IR)."""
    names = {block: list(model_names(block)) for block in BLOCKS}

    async def run() -> dict[str, list[str]]:
        async with connect() as pedal:
            return {block: await pedal.model_names(block) for block in NAME_TABLES}

    try:
        listed = asyncio.run(run())
    except OpenvaveError:
        return names  # pedal unplugged or busy: the page still works with the manual's names
    for block, live in listed.items():
        names[block] = [
            m if m.startswith(n) else n for m, n in zip(names[block], live, strict=True)
        ]
    return names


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
    elif kind == "ir":
        model = int(change["model"])
        samples = change.get("samples") or read_ir_wav(base64.b64decode(change["wav"]))
        await pedal.load_ir(model, str(change["name"]), samples)
        await pedal.set_model("CAB", model)  # so it sounds now in the current preset
    elif kind == "nam":
        model = int(change["model"])
        await pedal.load_nam(model, change["buffer"])
        await pedal.set_model("AMP", model)
    elif kind in ("copy", "swap", "restore", "import", "rename"):
        await _organize(pedal, change)
    elif kind == "chain":
        await pedal.set_chain([str(name) for name in change["order"]])
    elif kind == "volume":
        await pedal.set_volume(int(change["value"]))
    else:
        raise ValueError(f"unknown change {kind!r}")


async def _organize(pedal: TankPro, change: dict[str, Any]) -> None:
    """Copy a stored preset over another, swap two, import or rename one, or put a backed-up one
    back. Every slot written is backed up first; the pedal reloads its current slot if that one
    changed."""
    kind = change["kind"]
    if kind == "restore":
        old = _backup(str(change["file"]))
        writes = {int(old["index"]): bytes.fromhex(old["raw"])}
    elif kind == "import":  # a preset from an exported file, into slot "to"
        to = int(change["to"])
        if not 0 <= to < PRESET_COUNT:
            raise ValueError(f"preset index must be 0–{PRESET_COUNT - 1}")
        writes = {to: bytes.fromhex(str(change["raw"]))}
    elif kind == "rename":  # a stored preset, without loading it
        to, name = int(change["to"]), str(change["name"]).strip().encode("ascii")
        if not 0 <= to < PRESET_COUNT:
            raise ValueError(f"preset index must be 0–{PRESET_COUNT - 1}")
        if not 0 < len(name) <= NAME_SIZE:
            raise ValueError(f"the name is 1–{NAME_SIZE} characters")
        writes = {to: name.ljust(NAME_SIZE, b"\0") + (await pedal.read_stored(to))[NAME_SIZE:]}
    else:
        a, b = int(change["from"]), int(change["to"])
        if a == b:
            raise ValueError("choose two different presets")
        first = await pedal.read_stored(a)
        writes = {b: first} if kind == "copy" else {b: first, a: await pedal.read_stored(b)}
    for index, data in writes.items():
        problem = preset_problem(data)
        if problem:
            raise ValueError(problem)
        _keep(index, await pedal.read_stored(index))
        await pedal.store_preset(index, data)
    current = (await pedal.global_block())[1]
    if current in writes:
        await pedal.load_preset(current)


def export_json(connect: Connect) -> dict[str, Any]:
    """All 120 presets in the backup file format (``openvave backup``'s), read twice."""

    async def run() -> dict[str, Any]:
        async with connect() as pedal:
            return (await pedal.backup()).to_document()

    return asyncio.run(run())


def _slots_folder() -> Path:
    from openvave.cli.files import default_backup_dir

    return default_backup_dir() / "tankpro-slots"


def backups_json(limit: int = 60) -> list[dict[str, Any]]:
    """The newest slot backups (taken before each save, copy, swap or restore)."""
    folder = _slots_folder()
    rows = []
    for path in sorted(folder.glob("*.json"), reverse=True)[:limit]:
        try:
            doc = json.loads(path.read_text())
            rows.append(
                {
                    "file": path.name,
                    "slot": doc["slot"],
                    "index": doc["index"],
                    "name": doc["name"],
                    "at": path.stat().st_mtime,
                }
            )
        except (OSError, ValueError, KeyError):
            continue  # not one of ours
    return rows


def _backup(file: str) -> dict[str, Any]:
    """A backup by file name, only from the backups folder."""
    path = _slots_folder() / file
    if not re.fullmatch(r"[\w-]+\.json", file) or not path.is_file():
        raise ValueError("unknown backup")
    doc = json.loads(path.read_text())
    if not 0 <= int(doc["index"]) < PRESET_COUNT:
        raise ValueError("unknown backup")
    return dict(doc)


def _block(change: dict[str, Any]) -> str:
    block = change.get("block")
    if block not in BLOCKS:
        raise ValueError(f"unknown block {block!r}")
    return str(block)


def _keep(index: int, old: bytes) -> Path:
    """Copy of a stored preset about to be overwritten, so a save can be undone by hand."""
    folder = _slots_folder()
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")  # never overwrites an earlier backup
    path = folder / f"{stamp}-{slot_label(index)}.json"
    document = {"slot": slot_label(index), "index": index, "name": preset_name(old)}
    path.write_text(json.dumps({**document, "raw": old.hex(" ")}, indent=1))
    return path


ACCOUNT = tone3000.Account()


def ir_name(text: str) -> str:
    """A name the pedal can show: printable ASCII (accents dropped: ñ → n), 13 characters."""
    plain = unicodedata.normalize("NFKD", text)
    return "".join(c for c in plain if c.isascii() and c.isprintable()).strip()[:13]


def _nam_change(change: dict[str, Any], data: bytes) -> dict[str, Any]:
    """A ``nam`` change with the pedal's buffer built from the ``.nam`` file ``data``."""
    try:
        nam = json.loads(data)
    except ValueError as err:
        raise ValueError("not a .nam file (it is not JSON)") from err
    if not isinstance(nam, dict):
        raise ValueError("not a .nam file")
    name = str(change["name"])
    return {"kind": "nam", "model": int(change["model"]), "buffer": nam_buffer(nam, name)}


def _from_tone3000(change: dict[str, Any]) -> dict[str, Any]:
    """Turn a ``t3k_ir`` / ``t3k_nam`` change into an ``ir`` / ``nam`` one: download the chosen
    file (before the USB session opens) and note its creator and license."""
    tone = tone3000.tone_with_models(ACCOUNT, int(change["tone_id"]))
    chosen = next((m for m in tone["models"] if m["id"] == int(change["model_id"])), None)
    if chosen is None:
        raise ValueError("that file is not part of the tone")
    data = ACCOUNT.download(chosen["url"])
    name = ir_name(str(change.get("name") or chosen["name"] or tone["title"])) or "TONE3000"
    nam = change["kind"] == "t3k_nam"
    model = int(change["model"])
    loaded = (
        _nam_change({"model": model, "name": name}, data)
        if nam
        else {"kind": "ir", "model": model, "name": name, "samples": read_ir_wav(data)}
    )
    from openvave.cli.files import default_backup_dir

    tone3000.keep_attribution(
        {
            ("amp" if nam else "cab"): model + 1,
            "name": name,
            "tone": tone["title"],
            "file": chosen["name"],
            "creator": tone["creator"],
            "license": tone["license"],
            "url": tone["url"],
        },
        default_backup_dir(),
    )
    return loaded


def handle(connect: Connect, change: dict[str, Any] | None) -> dict[str, Any]:
    """Apply ``change`` (if any) and return the preset read back afterwards."""
    if change is not None and change.get("kind") in ("t3k_ir", "t3k_nam"):
        change = _from_tone3000(change)
    elif change is not None and change.get("kind") == "nam" and "buffer" not in change:
        change = _nam_change(change, base64.b64decode(change["nam"]))

    async def run() -> tuple[bytes, int, bytes]:
        async with connect() as pedal:
            if change is not None:
                await _apply(pedal, change)
            index = (await pedal.global_block())[1]
            return await pedal.current_preset(), index, await pedal.read_stored(index)

    data, index, stored = asyncio.run(run())
    shown = {**preset_json(data), "index": index, "slot": slot_label(index)}
    return {**shown, "modified": data != stored}  # unsaved edits: the slot holds something else


def update_status() -> dict[str, Any]:
    current = installed_version()
    able = can_update()
    return {"current": current, "can_update": able, "offer": find_update(current) if able else None}


def apply_update() -> dict[str, Any]:
    """Install the newer release and restart the server on it."""
    if not can_update():
        raise ValueError("this copy is a development checkout; update it with git")
    offer = find_update(installed_version())
    if offer is None:
        raise ValueError("no newer release")
    install_update(offer)
    restart_later()
    return {"installed": offer["version"]}


def make_handler(connect: Connect) -> type[BaseHTTPRequestHandler]:
    pending: dict[str, str] = {}  # OAuth state → PKCE verifier, for sign-ins this app started

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            url = urllib.parse.urlsplit(self.path)
            query = urllib.parse.parse_qs(url.query)
            if url.path.startswith("/tone3000/"):
                try:
                    self._tone3000(url.path, query)
                except OpenvaveError as err:
                    message = f'<p>{html.escape(str(err))}</p><p><a href="/">Volver</a></p>'
                    self._send(502, message.encode(), "text/html; charset=utf-8")
            elif url.path == "/api/tone3000/search":
                arg = {k: v[0] for k, v in query.items()}
                self._answer(
                    lambda: tone3000.search(
                        ACCOUNT,
                        arg.get("q", ""),
                        arg.get("format", ""),
                        arg.get("gear", ""),
                        arg.get("sort", ""),
                        int(arg.get("page", "1")),
                    )
                )
            elif url.path == "/api/tone3000/tone":
                tone_id = int(query.get("id", ["0"])[0])
                self._answer(lambda: tone3000.tone_with_models(ACCOUNT, tone_id))
            elif url.path == "/tone3000.svg":
                logo = files("openvave").joinpath("tone3000_logo.svg").read_bytes()
                self._send(200, logo, "image/svg+xml")
            elif self.path == "/":
                page = files("openvave").joinpath("tank_pro_ui.html").read_bytes()
                self._send(200, page, "text/html; charset=utf-8")
            elif self.path == "/icon.svg":
                icon = files("openvave").joinpath("tank_pro_icon.svg").read_bytes()
                self._send(200, icon, "image/svg+xml")
            elif self.path == "/api/models":
                self._answer(lambda: models_json(connect))
            elif self.path == "/api/update":
                self._answer(update_status)
            elif self.path == "/api/export":
                self._answer(lambda: export_json(connect))
            elif self.path == "/api/backups":
                self._answer(backups_json)
            elif self.path == "/api/presets":
                self._answer(lambda: handle_presets(connect))
            elif self.path == "/api/preset":
                self._answer(lambda: handle(connect, None))
            else:
                self._send(404, b"not found", "text/plain")

        def do_POST(self) -> None:  # noqa: N802
            # Only this page may post: a JSON body needs a CORS preflight that other sites never
            # get past, and the Host check stops DNS rebinding.
            port = self.server.server_port  # type: ignore[attr-defined]
            json_body = self.headers.get("Content-Type", "").startswith("application/json")
            if not json_body or self.headers.get("Host") not in (
                f"127.0.0.1:{port}",
                f"localhost:{port}",
            ):
                self._send(403, b'{"error": "forbidden"}', "application/json")
                return
            if self.path == "/api/update":
                self._answer(apply_update)
                return
            if self.path != "/api/change":
                self._send(404, b"not found", "text/plain")
                return
            try:
                change = json.loads(self.rfile.read(int(self.headers["Content-Length"] or 0)))
            except (ValueError, TypeError):
                self._send(400, b'{"error": "body is not JSON"}', "application/json")
                return
            self._answer(lambda: handle(connect, change))

        def _tone3000(self, path: str, query: dict[str, list[str]]) -> None:
            """Sign in and pick a tone on TONE3000's page, then come back to the app."""
            redirect = f"http://127.0.0.1:{self.server.server_port}/tone3000/callback"  # type: ignore[attr-defined]
            if path == "/tone3000/login":
                state = secrets.token_urlsafe(16)
                verifier, challenge = tone3000.pkce()
                pending[state] = verifier
                fmt = query.get("format", ["ir"])[0]
                client = tone3000.client_id()
                self._go(tone3000.select_url(client, redirect, state, challenge, fmt))
            elif path == "/tone3000/callback":
                verifier = pending.pop(query.get("state", [""])[0], "")
                if not verifier:  # not a sign-in this app started
                    raise tone3000.Tone3000Error(
                        "respuesta de TONE3000 inesperada; vuelve a intentar"
                    )
                if "error" in query:
                    raise tone3000.Tone3000Error(f"TONE3000: {query['error'][0]}")
                if "code" in query:
                    ACCOUNT.sign_in(query["code"][0], verifier, redirect)
                tone = query.get("tone_id", [""])[0]
                self._go(
                    f"/#t3k={int(tone)}" if tone.isdigit() and "canceled" not in query else "/"
                )
            else:
                self._send(404, b"not found", "text/plain")

        def _go(self, location: str) -> None:
            self.send_response(302)
            self.send_header("Location", location)
            self.send_header("Content-Length", "0")
            self.end_headers()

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


# ---------- app window and launcher ----------

APP_ID = "openvave-tank-pro"


BROWSERS = (
    ("google-chrome", "chrome"),
    ("chromium", "chromium"),
    ("chromium-browser", "chromium"),
    ("brave-browser", "brave"),
)
"""App-mode browsers to try, in order, with the prefix of their windows' class."""


def _browser() -> tuple[str, str] | None:
    for name, prefix in BROWSERS:
        path = shutil.which(name)
        if path:
            return path, prefix
    return None


def window_class() -> str | None:
    """The class (Wayland app id) of the app window, so the dock shows the launcher's icon.

    shortcut: only google-chrome was checked on COSMIC (``chrome-127.0.0.1__-Default``: host
    without port, default profile); the other prefixes follow the same rule untested.
    """
    browser = _browser()
    return None if browser is None else f"{browser[1]}-127.0.0.1__-Default"


def open_window(url: str) -> None:
    """Show the page in its own window (Chrome/Chromium app mode), or in the default browser."""
    browser = _browser()
    if browser is None:
        webbrowser.open(url)
        return
    subprocess.Popen(  # noqa: S603
        [browser[0], f"--app={url}"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


def install_launcher(port: int, home: Path | None = None) -> Path:
    """Write a desktop-menu entry with the icon that runs this installation's ``openvave``."""
    data = (
        home / ".local" / "share"
        if home
        else Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    )
    icon = data / "icons" / "hicolor" / "scalable" / "apps" / f"{APP_ID}.svg"
    icon.parent.mkdir(parents=True, exist_ok=True)
    icon.write_bytes(files("openvave").joinpath("tank_pro_icon.svg").read_bytes())
    command = Path(sys.executable).parent / "openvave"
    entry = data / "applications" / f"{APP_ID}.desktop"
    entry.parent.mkdir(parents=True, exist_ok=True)
    wm_class = window_class()
    text = (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=TANK PRO\n"
        "Comment=Edita, carga y guarda los presets de la pedalera\n"
        f"Exec={command} ui --usb --open --port {port}\n"
        f"Icon={icon}\n"
        "Terminal=false\n"
        "Categories=AudioVideo;Audio;\n"
        + (f"StartupWMClass={wm_class}\n" if wm_class else "")
    )
    entry.write_text(text)
    if wm_class:
        # COSMIC names the window after the desktop file whose name is its app id (StartupWMClass
        # alone gives the icon but not the name), so a hidden twin carries that name.
        (entry.parent / f"{wm_class}.desktop").write_text(text + "NoDisplay=true\n")
    return entry


# ---------- updates from GitHub releases ----------

RELEASES = "https://api.github.com/repos/Hector0122/openvave/releases?per_page=30"
TAG_PREFIX = "tankpro-v"
Fetch = Callable[[str], bytes]


def _fetch(url: str) -> bytes:
    request = urllib.request.Request(url, headers={"Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(request, timeout=20) as answer:  # noqa: S310 (https only)
        return bytes(answer.read())


def _version(text: str) -> tuple[int, int, int] | None:
    found = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", text.strip())
    return (int(found[1]), int(found[2]), int(found[3])) if found else None


def is_newer(tag_version: str, current: str) -> bool:
    """``0.10.0`` vs ``0.9.2`` → True. Anything that is not x.y.z counts as not newer."""
    new, old = _version(tag_version), _version(current)
    return bool(new and old and new > old)


def installed_version() -> str:
    return metadata.version("openvave")


def can_update() -> bool:
    """Only an installed wheel updates itself; a development checkout (editable) never does."""
    try:
        direct = metadata.distribution("openvave").read_text("direct_url.json")
    except metadata.PackageNotFoundError:
        return False
    return not (direct and json.loads(direct).get("dir_info", {}).get("editable"))


def find_update(current: str, fetch: Fetch = _fetch) -> dict[str, Any] | None:
    """The newest ``tankpro-v*`` release with a wheel, when newer than ``current``; else None
    (also offline or when GitHub is rate-limiting)."""
    try:
        releases = json.loads(fetch(RELEASES))
    except (OSError, ValueError):
        return None
    for release in releases:
        tag = str(release.get("tag_name", ""))
        if release.get("draft") or release.get("prerelease") or not tag.startswith(TAG_PREFIX):
            continue
        wheels = [a for a in release.get("assets", []) if str(a.get("name", "")).endswith(".whl")]
        version = tag.removeprefix(TAG_PREFIX)
        if not wheels or not is_newer(version, current):
            return None
        wheel = wheels[0]
        return {
            "version": version,
            "url": wheel["browser_download_url"],
            "name": wheel["name"],
            "size": wheel.get("size", 0),
            "digest": wheel.get("digest") or "",
            "page": release.get("html_url", ""),
        }
    return None


def install_update(
    offer: dict[str, Any],
    fetch: Fetch = _fetch,
    run: Callable[[list[str]], int] = lambda cmd: subprocess.call(cmd),  # noqa: S603
) -> None:
    """Download the release wheel, check it, and install it into this Python environment."""
    if not str(offer["url"]).startswith(
        "https://github.com/Hector0122/openvave/releases/download/"
    ):
        raise ValueError("update url is not a release of Hector0122/openvave")
    wheel = fetch(offer["url"])
    if offer.get("size") and len(wheel) != offer["size"]:
        raise OpenvaveError("La descarga de la actualización llegó incompleta")
    digest = str(offer.get("digest", ""))
    if digest.startswith("sha256:") and hashlib.sha256(wheel).hexdigest() != digest[7:]:
        raise OpenvaveError("La actualización descargada no coincide con la publicada")
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / Path(str(offer["name"])).name
        path.write_bytes(wheel)
        if run([sys.executable, "-m", "pip", "install", "--quiet", "--upgrade", str(path)]):
            raise OpenvaveError("No se pudo instalar la actualización")


def restart_later(delay: float = 0.5) -> None:
    """Run this same command again (the new version) once the current answer has gone out."""
    argv = [sys.executable, "-m", "openvave", *(a for a in sys.argv[1:] if a != "--open")]
    threading.Timer(delay, lambda: os.execv(sys.executable, argv)).start()  # noqa: S606
