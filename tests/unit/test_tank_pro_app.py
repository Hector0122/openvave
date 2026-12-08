"""The TANK PRO app around the page: desktop launcher and updates from GitHub releases."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

from openvave import tank_pro_ui
from openvave.errors import OpenvaveError

URL = "https://github.com/Hector0122/openvave/releases/download/tankpro-v0.8.0/openvave-0.8.0-py3-none-any.whl"
WHEEL = b"PK fake wheel"


def _release(tag: str, *, draft: bool = False, wheel: bool = True) -> dict[str, object]:
    assets = [
        {
            "name": "openvave-0.8.0-py3-none-any.whl",
            "browser_download_url": URL,
            "size": len(WHEEL),
            "digest": "sha256:" + hashlib.sha256(WHEEL).hexdigest(),
        }
    ]
    return {
        "tag_name": tag,
        "draft": draft,
        "prerelease": False,
        "html_url": "page",
        "assets": assets if wheel else [],
    }


def _fetch(releases: list[dict[str, object]]) -> tank_pro_ui.Fetch:
    return lambda url: json.dumps(releases).encode() if "api.github.com" in url else WHEEL


@pytest.mark.parametrize(
    ("new", "old", "newer"),
    [
        ("0.8.0", "0.7.0", True),
        ("0.10.0", "0.9.2", True),
        ("0.7.0", "0.7.0", False),
        ("0.6.9", "0.7.0", False),
        ("0.8", "0.7.0", False),
        ("v1.0.0", "0.7.0", True),
    ],
)
def test_is_newer(new: str, old: str, newer: bool) -> None:
    assert tank_pro_ui.is_newer(new, old) is newer


def test_find_update_takes_the_newest_tank_pro_release() -> None:
    releases = [
        _release("tankpro-v0.9.0", draft=True),
        _release("v0.9.0"),
        _release("tankpro-v0.8.0"),
    ]
    offer = tank_pro_ui.find_update("0.7.0", _fetch(releases))
    assert offer is not None and offer["version"] == "0.8.0" and offer["url"] == URL
    assert tank_pro_ui.find_update("0.8.0", _fetch(releases)) is None
    assert (
        tank_pro_ui.find_update("0.7.0", _fetch([_release("tankpro-v0.8.0", wheel=False)])) is None
    )


def test_find_update_offline_is_no_update() -> None:
    def offline(url: str) -> bytes:
        raise OSError("no network")

    assert tank_pro_ui.find_update("0.7.0", offline) is None


def test_install_update_checks_the_download_then_runs_pip() -> None:
    offer = tank_pro_ui.find_update("0.7.0", _fetch([_release("tankpro-v0.8.0")]))
    assert offer is not None
    ran: list[list[str]] = []

    def run(cmd: list[str]) -> int:
        ran.append(cmd)
        assert Path(cmd[-1]).read_bytes() == WHEEL  # the checked file is what pip gets
        return 0

    tank_pro_ui.install_update(offer, _fetch([]), run)
    assert ran[0][:5] == [sys.executable, "-m", "pip", "install", "--quiet"]
    for bad in ({"size": 3}, {"digest": "sha256:" + "0" * 64}):
        with pytest.raises(OpenvaveError):
            tank_pro_ui.install_update({**offer, **bad}, _fetch([]), run)
    with pytest.raises(ValueError):
        tank_pro_ui.install_update({**offer, "url": "https://evil.example/x.whl"}, _fetch([]), run)
    with pytest.raises(OpenvaveError):
        tank_pro_ui.install_update(offer, _fetch([]), lambda cmd: 1)
    assert len(ran) == 1


def test_a_development_checkout_does_not_update_itself(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tank_pro_ui, "can_update", lambda: False)
    with pytest.raises(ValueError, match="development"):
        tank_pro_ui.apply_update()


def test_install_launcher_writes_the_menu_entry_and_icon(tmp_path: Path) -> None:
    entry = tank_pro_ui.install_launcher(8765, home=tmp_path)
    text = entry.read_text()
    assert entry == tmp_path / ".local/share/applications/openvave-tank-pro.desktop"
    assert f"Exec={Path(sys.executable).parent / 'openvave'} ui --usb --open --port 8765" in text
    icon = Path(next(line[5:] for line in text.splitlines() if line.startswith("Icon=")))
    assert icon.read_bytes().startswith(b"<svg") and "Terminal=false" in text


def test_launcher_matches_the_app_window(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # COSMIC shows a grey square unless the window's app id is the entry's StartupWMClass
    monkeypatch.setattr(tank_pro_ui.shutil, "which", lambda name: f"/usr/bin/{name}")
    text = tank_pro_ui.install_launcher(8765, home=tmp_path).read_text()
    assert "StartupWMClass=chrome-127.0.0.1__-Default\n" in text
    # and the window takes its name from a hidden twin named after the app id
    twin = tmp_path / ".local/share/applications/chrome-127.0.0.1__-Default.desktop"
    assert twin.read_text() == text + "NoDisplay=true\n"
    monkeypatch.setattr(tank_pro_ui.shutil, "which", lambda name: None)
    assert "StartupWMClass" not in tank_pro_ui.install_launcher(8765, home=tmp_path).read_text()
