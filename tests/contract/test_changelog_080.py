"""CHANGELOG 0.8.0 and the package version describe the TANK PRO app release.

The section sits under [Unreleased], opens with a summary, keeps ``schema_version`` 2, says what
was and was not tried on the real pedal, and the version printed by ``openvave --version``
matches it.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

import pytest

import openvave
from openvave.cli import main

ROOT = Path(__file__).resolve().parents[2]
CHANGELOG = ROOT / "CHANGELOG.md"
VERSION = "0.8.0"


def _section() -> str:
    text = CHANGELOG.read_text(encoding="utf-8")
    match = re.search(rf"^## \[{re.escape(VERSION)}\].*?(?=^## \[|\Z)", text, re.S | re.M)
    assert match is not None, f"CHANGELOG.md has no [{VERSION}] section"
    return match.group(0)


def test_section_sits_between_unreleased_and_070() -> None:
    text = CHANGELOG.read_text(encoding="utf-8")
    assert text.index("## [Unreleased]") < text.index(f"## [{VERSION}]") < text.index("## [0.7.0]")


def test_section_describes_the_release() -> None:
    section = _section()
    assert len(section.split("\n### ", 1)[0]) > 200  # a summary paragraph first
    assert "`schema_version` stays 2" in section
    assert "`openvave.tank_pro.TankPro`" in section and "TONE3000" in section
    tested = re.search(r"^### Tested\n.*?(?=^### |\Z)", section, re.S | re.M)
    assert tested is not None and "Not yet" in tested.group(0)


def test_versions_agree() -> None:
    assert openvave.__version__ == VERSION
    with (ROOT / "pyproject.toml").open("rb") as fh:
        assert tomllib.load(fh)["project"]["version"] == VERSION


def test_cli_version(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--version"]) == 0
    assert VERSION in capsys.readouterr().out
