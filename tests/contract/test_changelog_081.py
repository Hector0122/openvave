"""CHANGELOG 0.8.1 and the package version: the launcher fix release."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

import pytest

import openvave
from openvave.cli import main

ROOT = Path(__file__).resolve().parents[2]
CHANGELOG = ROOT / "CHANGELOG.md"
VERSION = "0.8.1"


def test_section_sits_between_unreleased_and_080() -> None:
    text = CHANGELOG.read_text(encoding="utf-8")
    assert text.index("## [Unreleased]") < text.index(f"## [{VERSION}]") < text.index("## [0.8.0]")
    section = re.search(rf"^## \[{re.escape(VERSION)}\].*?(?=^## \[)", text, re.S | re.M)
    assert section is not None and "### Tested" in section.group(0)
    assert "`schema_version` stays 2" in section.group(0)


def test_versions_agree() -> None:
    assert openvave.__version__ == VERSION
    with (ROOT / "pyproject.toml").open("rb") as fh:
        assert tomllib.load(fh)["project"]["version"] == VERSION


def test_cli_version(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["--version"]) == 0
    assert VERSION in capsys.readouterr().out
