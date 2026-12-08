"""TONE3000 (https://www.tone3000.com/api): sign in with the user's account and fetch the IR they
pick in TONE3000's own "Select" page. Powered by TONE3000.

OAuth 2 with PKCE and a publishable key (``client_id``) the user generates in their TONE3000
settings and keeps in ``~/.config/openvave/tone3000.json`` (``{"client_id": "t3k_pub_…"}``); no
secret key is used. Tokens are kept next to it, readable by the user only. Files are downloaded
only when the user asks for one (TONE3000's API terms: no catalogue cache).
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

from openvave.errors import OpenvaveError

API = "https://www.tone3000.com/api/v1"
SITE = "https://www.tone3000.com"
AGENT = "openvave-tankpro/1 (TONE3000 API client)"
# (method, url, form or None, bearer token or None) → response body
Http = Callable[[str, str, dict[str, str] | None, str | None], bytes]


class Tone3000Error(OpenvaveError):
    """TONE3000 refused or could not be reached; the message says what to do."""


def config_dir() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "openvave"


def client_id() -> str:
    try:
        value = json.loads((config_dir() / "tone3000.json").read_text())["client_id"]
    except (OSError, ValueError, KeyError) as err:
        raise Tone3000Error(
            "falta la clave de TONE3000: genera la publishable key en tone3000.com/settings y "
            'guárdala en ~/.config/openvave/tone3000.json como {"client_id": "t3k_pub_…"}'
        ) from err
    if not str(value).startswith("t3k_pub_"):
        raise Tone3000Error(
            "tone3000.json must hold the publishable key (t3k_pub_…), never the secret"
        )
    return str(value)


class _KeepTokenHome(urllib.request.HTTPRedirectHandler):
    """Follow redirects, but never send the TONE3000 token to another host (e.g. a file CDN)."""

    def redirect_request(  # type: ignore[no-untyped-def]
        self, req, fp, code, msg, headers, newurl
    ):
        new = super().redirect_request(req, fp, code, msg, headers, newurl)
        if (
            new is not None
            and urllib.parse.urlsplit(newurl).netloc != urllib.parse.urlsplit(req.full_url).netloc
        ):
            new.remove_header("Authorization")
        return new


_opener = urllib.request.build_opener(_KeepTokenHome)


def _http(method: str, url: str, form: dict[str, str] | None, token: str | None) -> bytes:
    if not url.startswith(SITE + "/"):
        raise Tone3000Error(f"not a TONE3000 address: {url}")
    data = urllib.parse.urlencode(form).encode() if form is not None else None
    # Cloudflare in front of TONE3000's files refuses Python's default User-Agent (error 1010).
    request = urllib.request.Request(url, data=data, method=method, headers={"User-Agent": AGENT})
    if token:
        request.add_header("Authorization", f"Bearer {token}")
    try:
        with _opener.open(request, timeout=30) as answer:
            return bytes(answer.read())
    except urllib.error.HTTPError as err:
        detail = err.read()[:300].decode("utf-8", "replace")
        raise Tone3000Error(f"TONE3000 answered {err.code}: {detail}") from err
    except OSError as err:
        raise Tone3000Error(f"no se pudo conectar con TONE3000 ({err})") from err


def pkce() -> tuple[str, str]:
    """A PKCE ``code_verifier`` and its S256 ``code_challenge``."""
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode()).digest()
    return verifier, base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def select_url(client: str, redirect: str, state: str, challenge: str, fmt: str = "ir") -> str:
    """TONE3000's page where the user signs in and picks a tone; it comes back to ``redirect``
    with ``code``, ``state`` and ``tone_id``."""
    query = {
        "client_id": client,
        "redirect_uri": redirect,
        "response_type": "code",
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "state": state,
        "prompt": "select_tone",
        "format": fmt,
    }
    return f"{API}/oauth/authorize?{urllib.parse.urlencode(query)}"


class Account:
    """The signed-in user's tokens (refreshed when they expire)."""

    def __init__(self, http: Http = _http, folder: Path | None = None) -> None:
        self._http = http
        self._file = (folder or config_dir()) / "tone3000-token.json"

    def sign_in(self, code: str, verifier: str, redirect: str) -> None:
        form = {
            "grant_type": "authorization_code",
            "code": code,
            "code_verifier": verifier,
            "redirect_uri": redirect,
            "client_id": client_id(),
        }
        self._keep(json.loads(self._http("POST", f"{API}/oauth/token", form, None)))

    def token(self) -> str:
        try:
            saved = json.loads(self._file.read_text())
        except (OSError, ValueError) as err:
            raise Tone3000Error("entra a TONE3000 desde la app primero") from err
        if saved.get("expires_at", 0) > time.time() + 60:
            return str(saved["access_token"])
        form = {
            "grant_type": "refresh_token",
            "refresh_token": saved.get("refresh_token", ""),
            "client_id": client_id(),
        }
        try:
            self._keep(json.loads(self._http("POST", f"{API}/oauth/token", form, None)))
        except Tone3000Error as err:
            raise Tone3000Error("la sesión de TONE3000 venció: vuelve a entrar") from err
        return str(json.loads(self._file.read_text())["access_token"])

    def get(self, path: str) -> Any:
        return json.loads(self._http("GET", f"{API}/{path}", None, self.token()))

    def download(self, url: str) -> bytes:
        return self._http("GET", url, None, self.token())

    def _keep(self, answer: dict[str, Any]) -> None:
        if "access_token" not in answer:
            raise Tone3000Error(f"TONE3000 gave no token: {answer}")
        answer["expires_at"] = time.time() + float(answer.get("expires_in", 3600))
        self._file.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(self._file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as out:
            json.dump(answer, out)


def tone_with_models(account: Account, tone_id: int) -> dict[str, Any]:
    """A tone with what attribution needs (title, creator, license, page) and its files."""
    tone = account.get(f"tones/{int(tone_id)}")
    models: list[dict[str, Any]] = []
    page = 1
    while True:
        answer = account.get(f"models?tone_id={int(tone_id)}&page={page}&page_size=100")
        models += answer.get("data", [])
        if page >= int(answer.get("total_pages", 1)):
            break
        page += 1
    user = tone.get("user") or {}
    return {
        "id": tone["id"],
        "title": tone.get("title", ""),
        "creator": user.get("display_name") or user.get("username", ""),
        "license": tone.get("license", ""),
        "format": tone.get("format", ""),
        "url": tone.get("url") or f"{SITE}/tones/{tone['id']}",
        "image": _image(tone.get("images")),
        "models": [
            {
                "id": m["id"],
                "name": m.get("name", ""),
                "size": m.get("size"),
                "architecture": m.get("architecture_version"),  # NAM: "1" (A1) or "2" (A2)
                "url": m["model_url"],
            }
            for m in models
        ],
    }


GEARS = ("amp", "amp-cab", "pedal")  # what a NAM can capture; an IR search takes none
SORTS = ("best-match", "trending", "downloads-all-time", "newest")


def search(
    account: Account, query: str, fmt: str, gear: str = "", sort: str = "", page: int = 1
) -> dict[str, Any]:
    """One page of TONE3000's tone search, as the user typed it (nothing is cached). NAM searches
    ask for A2 only (``models_count`` then counts A2 files) and drop tones without any."""
    if fmt not in ("nam", "ir"):
        raise ValueError("search NAM or IR tones")
    params: dict[str, str | int] = {"query": query.strip()[:100], "page": max(1, page)}
    params |= {"page_size": 24, "format": fmt}
    if fmt == "nam":
        params["architecture"] = "2"
        if gear in GEARS:
            params["gears"] = gear
    if sort in SORTS:
        params["sort"] = sort
    answer = account.get(f"tones/search?{urllib.parse.urlencode(params)}")
    tones = []
    for t in answer.get("data", []):
        if not t.get("models_count"):
            continue
        user = t.get("user") or {}
        tones.append(
            {
                "id": t["id"],
                "title": t.get("title", ""),
                "creator": user.get("display_name") or user.get("username", ""),
                "gear": t.get("gear", ""),
                "models": t["models_count"],
                "downloads": t.get("downloads_count", 0),
                "license": t.get("license", ""),
                "image": _image(t.get("images")),
                "url": t.get("url") or f"{SITE}/tones/{t['id']}",
            }
        )
    pages = int(answer.get("total_pages", 1))
    return {"page": int(answer.get("page", page)), "pages": pages, "tones": tones}


def _image(images: Any) -> str | None:
    first = images[0] if isinstance(images, list) and images else None
    url = first.get("url") if isinstance(first, dict) else first
    return url if isinstance(url, str) and url.startswith("https://") else None


def keep_attribution(entry: dict[str, Any], folder: Path) -> None:
    """Append what was loaded where, with its creator and license (the pedal keeps 13 letters)."""
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / "tone3000-loaded.jsonl").open("a") as out:
        out.write(json.dumps({**entry, "at": time.strftime("%Y-%m-%d %H:%M:%S")}) + "\n")
