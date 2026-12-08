"""TONE3000 sign-in (OAuth + PKCE) and tone lookup, against a fake TONE3000."""

from __future__ import annotations

import base64
import hashlib
import json
import stat
import urllib.parse
import urllib.request
from pathlib import Path

import pytest

from openvave import tone3000
from openvave.tank_pro_ui import ir_name

CLIENT = "t3k_pub_TEST"


@pytest.fixture(autouse=True)
def config(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    (tmp_path / "openvave").mkdir()
    (tmp_path / "openvave" / "tone3000.json").write_text(json.dumps({"client_id": CLIENT}))
    return tmp_path / "openvave"


class FakeTone3000:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict[str, str] | None, str | None]] = []
        self.token_answers = [{"access_token": "A1", "refresh_token": "R1", "expires_in": 3600}]

    def __call__(
        self, method: str, url: str, form: dict[str, str] | None, token: str | None
    ) -> bytes:
        self.calls.append((method, url, form, token))
        if url.endswith("/oauth/token"):
            return json.dumps(self.token_answers.pop(0)).encode()
        if url.endswith("/tones/5"):
            user = {"username": "cabguy", "display_name": None}
            return json.dumps(
                {
                    "id": 5,
                    "title": "Mesa 4x12",
                    "user": user,
                    "license": "cc-by",
                    "url": "https://www.tone3000.com/tones/5",
                    "images": ["https://img/x.png"],
                }
            ).encode()
        if "/models?tone_id=5" in url:
            page = int(urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)["page"][0])
            data = [
                {
                    "id": 70 + page,
                    "name": f"SM57 {page}",
                    "model_url": f"https://www.tone3000.com/api/v1/models/{70 + page}/download",
                }
            ]
            return json.dumps({"data": data, "page": page, "total_pages": 2}).encode()
        if "/tones/search?" in url:
            user = {"username": "ampguy", "display_name": "Amp Guy"}
            data = [
                {"id": 1, "title": "Plexi", "user": user, "models_count": 3, "gear": "amp"},
                {"id": 2, "title": "Only A1", "user": user, "models_count": 0, "gear": "amp"},
            ]
            return json.dumps({"data": data, "page": 2, "total_pages": 4}).encode()
        raise AssertionError(url)


def test_pkce_challenge_is_s256_of_the_verifier() -> None:
    verifier, challenge = tone3000.pkce()
    expected = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=")
    assert challenge == expected.decode() and 43 <= len(verifier) <= 128


def test_select_url_asks_for_an_ir_with_pkce() -> None:
    url = tone3000.select_url(CLIENT, "http://127.0.0.1:8765/tone3000/callback", "S", "C")
    parts = urllib.parse.urlsplit(url)
    query = dict(urllib.parse.parse_qsl(parts.query))
    assert (
        f"{parts.scheme}://{parts.netloc}{parts.path}"
        == "https://www.tone3000.com/api/v1/oauth/authorize"
    )
    assert query == {
        "client_id": CLIENT,
        "redirect_uri": "http://127.0.0.1:8765/tone3000/callback",
        "response_type": "code",
        "code_challenge": "C",
        "code_challenge_method": "S256",
        "state": "S",
        "prompt": "select_tone",
        "format": "ir",
    }


def test_client_id_must_be_the_publishable_key(config: Path) -> None:
    assert tone3000.client_id() == CLIENT
    (config / "tone3000.json").write_text(json.dumps({"client_id": "t3k_cs_SECRET"}))
    with pytest.raises(tone3000.Tone3000Error, match="publishable"):
        tone3000.client_id()
    (config / "tone3000.json").unlink()
    with pytest.raises(tone3000.Tone3000Error, match="tone3000.com/settings"):
        tone3000.client_id()


def test_sign_in_keeps_a_private_token_and_refreshes_it(config: Path) -> None:
    fake = FakeTone3000()
    account = tone3000.Account(fake, config)
    account.sign_in("CODE", "VERIFIER", "http://127.0.0.1:8765/tone3000/callback")
    assert fake.calls[0][2] == {
        "grant_type": "authorization_code",
        "code": "CODE",
        "code_verifier": "VERIFIER",
        "redirect_uri": "http://127.0.0.1:8765/tone3000/callback",
        "client_id": CLIENT,
    }
    saved = config / "tone3000-token.json"
    assert stat.S_IMODE(saved.stat().st_mode) == 0o600
    assert account.token() == "A1" and len(fake.calls) == 1  # still valid: no request
    expired = json.loads(saved.read_text()) | {"expires_at": 0}
    saved.write_text(json.dumps(expired))
    fake.token_answers.append({"access_token": "A2", "refresh_token": "R2", "expires_in": 3600})
    assert account.token() == "A2"
    assert fake.calls[-1][2] == {
        "grant_type": "refresh_token",
        "refresh_token": "R1",
        "client_id": CLIENT,
    }


def test_without_sign_in_the_app_says_to_sign_in(config: Path) -> None:
    with pytest.raises(tone3000.Tone3000Error, match="entra a TONE3000"):
        tone3000.Account(FakeTone3000(), config).token()


def test_tone_with_models_reads_every_page_and_keeps_attribution(config: Path) -> None:
    fake = FakeTone3000()
    account = tone3000.Account(fake, config)
    account.sign_in("CODE", "V", "R")
    tone = tone3000.tone_with_models(account, 5)
    assert (tone["title"], tone["creator"], tone["license"]) == ("Mesa 4x12", "cabguy", "cc-by")
    assert [m["name"] for m in tone["models"]] == ["SM57 1", "SM57 2"]
    assert tone["image"] == "https://img/x.png"
    assert all(call[3] == "A1" for call in fake.calls[1:])  # every API call carries the token


def test_only_tone3000_addresses_are_fetched() -> None:
    with pytest.raises(tone3000.Tone3000Error, match="not a TONE3000 address"):
        tone3000._http("GET", "https://evil.example/x", None, "TOKEN")


def test_the_token_is_not_sent_along_a_redirect_to_another_host() -> None:
    handler = tone3000._KeepTokenHome()
    request = urllib.request.Request("https://www.tone3000.com/api/v1/models/7/download")
    request.add_header("Authorization", "Bearer A1")
    away = handler.redirect_request(request, None, 302, "Found", {}, "https://cdn.example/f.wav")
    home = handler.redirect_request(request, None, 302, "Found", {}, "https://www.tone3000.com/f")
    assert away is not None and not away.has_header("Authorization")
    assert home is not None and home.get_header("Authorization") == "Bearer A1"


@pytest.mark.parametrize(
    ("text", "name"),
    [("Mesa 4x12 SM57 cap edge", "Mesa 4x12 SM5"), ("Cañón ñ", "Canon n"), ("  x  ", "x")],
)
def test_ir_name_fits_the_pedal(text: str, name: str) -> None:
    assert ir_name(text) == name


def test_requests_name_the_app_not_python(monkeypatch: pytest.MonkeyPatch) -> None:
    # Cloudflare in front of TONE3000's files answers 403 (error 1010) to Python's default agent.
    seen: list[urllib.request.Request] = []

    class Answer:
        def __enter__(self) -> Answer:
            return self

        def __exit__(self, *exc: object) -> None:
            pass

        def read(self) -> bytes:
            return b"{}"

    class Opener:
        def open(self, request: urllib.request.Request, timeout: float) -> Answer:
            seen.append(request)
            return Answer()

    monkeypatch.setattr(tone3000, "_opener", Opener())
    tone3000._http("GET", "https://www.tone3000.com/api/v1/tones/1", None, "TOKEN")
    agent = seen[0].get_header("User-agent")
    assert agent == tone3000.AGENT and "Python" not in agent


def test_search_asks_for_a2_nam_with_the_filters_and_drops_empty_tones(config: Path) -> None:
    fake = FakeTone3000()
    account = tone3000.Account(fake, config)
    account.sign_in("CODE", "V", "R")
    found = tone3000.search(account, " marshall ", "nam", "amp", "trending", 2)
    sent = urllib.parse.parse_qs(urllib.parse.urlsplit(fake.calls[-1][1]).query)
    assert sent == {
        "query": ["marshall"],
        "page": ["2"],
        "page_size": ["24"],
        "format": ["nam"],
        "architecture": ["2"],
        "gears": ["amp"],
        "sort": ["trending"],
    }
    assert fake.calls[-1][3] == "A1"  # signed in
    assert (found["page"], found["pages"]) == (2, 4)
    assert [(t["title"], t["creator"], t["models"]) for t in found["tones"]] == [
        ("Plexi", "Amp Guy", 3)
    ]
    assert found["tones"][0]["url"] == "https://www.tone3000.com/tones/1"
    # an IR search takes no gear or architecture; unknown filters are left out
    tone3000.search(account, "4x12", "ir", "amp", "random", 1)
    sent = urllib.parse.parse_qs(urllib.parse.urlsplit(fake.calls[-1][1]).query)
    assert sent == {"query": ["4x12"], "page": ["1"], "page_size": ["24"], "format": ["ir"]}
    with pytest.raises(ValueError):
        tone3000.search(account, "x", "zip")
