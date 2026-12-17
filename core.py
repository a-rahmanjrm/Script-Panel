"""Script Panel: pure logic (storage, recipient checks, draft files).

No Qt or Windows imports here, so it can be unit-tested on any machine.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import time
from email import policy
from email.message import EmailMessage

APP_NAME = "ScriptPanel"
DEFAULT_SETTINGS = {"edge": "right", "transparent": True}
VALID_EDGES = ("right", "left")
EMAIL_RE = re.compile(r"[^@\s,;<>]+@[^@\s,;<>]+\.[^@\s,;<>]+")


def app_dir() -> str:
    """Folder for the data file and log (%APPDATA%\\ScriptPanel on Windows)."""
    base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), ".config")
    path = os.path.join(base, APP_NAME)
    os.makedirs(path, exist_ok=True)
    return path


# ---------------------------------------------------------------- storage

def _clean_profile(p):
    if isinstance(p, dict):
        name, sig = p.get("name"), p.get("signature")
        if isinstance(name, str) and isinstance(sig, str) and name.strip() and sig.strip():
            return {"name": name.strip(), "signature": sig.strip()}
    return None


def _clean_scripts(items):
    """Keep only well-formed scripts. Returns None if `items` is not a list."""
    if not isinstance(items, list):
        return None
    out = []
    for s in items:
        if not isinstance(s, dict):
            continue
        if not all(isinstance(s.get(k), str) and s[k].strip() for k in ("cat", "title", "body")):
            continue
        sid = s.get("id")
        if not isinstance(sid, int) or isinstance(sid, bool):
            sid = int(time.time() * 1000) + len(out)
        uses = s.get("uses", 0)
        item = {
            "id": sid,
            "cat": s["cat"],
            "title": s["title"],
            "body": s["body"],
            "uses": max(0, int(uses)) if isinstance(uses, (int, float)) and not isinstance(uses, bool) else 0,
            "fav": bool(s.get("fav", False)),
        }
        if isinstance(s.get("subject"), str) and s["subject"].strip():
            item["subject"] = s["subject"]
        out.append(item)
    return out


def _clean_settings(s):
    out = dict(DEFAULT_SETTINGS)
    if isinstance(s, dict):
        if s.get("edge") in VALID_EDGES:
            out["edge"] = s["edge"]
        if isinstance(s.get("transparent"), bool):
            out["transparent"] = s["transparent"]
    return out


class Store:
    """data.json: {"profile": {...}|null, "scripts": [...]|null, "settings": {...}}"""

    def __init__(self, path: str | None = None):
        self.path = path or os.path.join(app_dir(), "data.json")

    def _read_raw(self) -> dict:
        try:
            with open(self.path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except FileNotFoundError:
            return {}
        except (OSError, ValueError):
            self._quarantine()
            return {}
        return data if isinstance(data, dict) else {}

    def _quarantine(self) -> None:
        """A damaged file is moved aside, never silently overwritten."""
        try:
            os.replace(self.path, f"{self.path}.corrupt-{int(time.time())}")
        except OSError:
            pass

    def _write(self, data: dict) -> None:
        folder = os.path.dirname(self.path) or "."
        os.makedirs(folder, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=folder, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)  # atomic: a crash never leaves half a file
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def load(self) -> dict:
        raw = self._read_raw()
        return {
            "profile": _clean_profile(raw.get("profile")),
            "scripts": _clean_scripts(raw.get("scripts")),
            "settings": _clean_settings(raw.get("settings")),
        }

    def save(self, profile, scripts) -> None:
        raw = self._read_raw()
        cur = self.load()
        cleaned = _clean_scripts(scripts)
        raw["profile"] = _clean_profile(profile) if profile is not None else cur["profile"]
        raw["scripts"] = cleaned if cleaned is not None else cur["scripts"]
        raw["settings"] = cur["settings"]
        self._write(raw)

    def save_settings(self, **changes) -> None:
        raw = self._read_raw()
        current = _clean_settings(raw.get("settings"))
        valid = {k: v for k, v in _clean_settings({**changes}).items() if k in changes and
                 (k != "edge" or changes[k] in VALID_EDGES) and (k != "transparent" or isinstance(changes[k], bool))}
        raw["settings"] = {**current, **valid}
        self._write(raw)


# ---------------------------------------------------------------- email drafts

def split_addresses(text: str) -> list[str]:
    return [p.strip() for p in re.split(r"[;,]", text or "") if p.strip()]


def validate_recipients(to: str, cc: str):
    """Returns (to_list, cc_list, error). error is None when everything is valid."""
    to_list, cc_list = split_addresses(to), split_addresses(cc)
    if not to_list:
        return None, None, "Add at least one address in To."
    for addr in to_list + cc_list:
        if not EMAIL_RE.fullmatch(addr):
            return None, None, f"“{addr}” is not a valid email address."
    return to_list, cc_list, None


def build_eml(to: list[str], cc: list[str], subject: str, body: str) -> bytes:
    """An .eml with X-Unsent: 1, which mail apps open as an editable draft."""
    msg = EmailMessage(policy=policy.SMTP)
    msg["To"] = ", ".join(to)
    if cc:
        msg["Cc"] = ", ".join(cc)
    msg["Subject"] = " ".join(subject.split())  # a subject is one line
    msg["X-Unsent"] = "1"
    msg.set_content(body.replace("\r\n", "\n"))
    return msg.as_bytes()


def write_draft_file(to, cc, subject, body, folder: str | None = None) -> str:
    folder = folder or os.path.join(tempfile.gettempdir(), APP_NAME)
    os.makedirs(folder, exist_ok=True)
    cutoff = time.time() - 86400
    for name in os.listdir(folder):  # tidy up drafts older than a day
        if name.startswith("draft-") and name.endswith(".eml"):
            p = os.path.join(folder, name)
            try:
                if os.path.getmtime(p) < cutoff:
                    os.unlink(p)
            except OSError:
                pass
    path = os.path.join(folder, f"draft-{int(time.time() * 1000)}.eml")
    with open(path, "wb") as f:
        f.write(build_eml(to, cc, subject, body))
    return path
