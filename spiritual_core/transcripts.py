"""Raw transcripts outside the library: Claude Code session files and a Gemel (双生) chat database.

Optional. Point SC_TRANSCRIPTS at them, separated by ";":
  cc:C:/Users/me/.claude/projects/C--Users-me      a folder of Claude Code *.jsonl sessions
  gemel:C:/path/to/shuangsheng.db                    a Gemel database (messages table), read directly
  gemel:http://127.0.0.1:18300                       a running Gemel, read over HTTP (/api/transcripts;
                                                     key in SC_SHUANGSHENG_TOKEN, see home.py)
Nothing configured, nothing searched. Read-only; the library itself never stores these.
"""

from __future__ import annotations

import json
import os
import sqlite3
from datetime import date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

CLIP = 300
SKIP = ("<", "This session is being continued")


def sources() -> list[tuple[str, Path | str]]:
    out = []
    for part in os.environ.get("SC_TRANSCRIPTS", "").split(";"):
        kind, _, where = part.strip().partition(":")
        if kind in ("cc", "gemel") and where:
            out.append((kind, where if where.startswith(("http://", "https://")) else Path(where)))
    return out


def _clip(s: str) -> str:
    s = " ".join(s.split())
    return s if len(s) <= CLIP else s[:CLIP] + "…"


def _cc_text(e: dict) -> tuple[str, str] | None:
    c = (e.get("message") or {}).get("content")
    if e.get("isSidechain"):
        return None
    if e.get("type") == "user":
        if isinstance(c, list):
            if any(b.get("type") == "tool_result" for b in c):
                return None
            pics = sum(b.get("type") == "image" for b in c)
            c = "".join(b.get("text", "") for b in c if b.get("type") == "text") + "〔图〕" * pics
        if isinstance(c, str) and c.strip() and not c.lstrip().startswith(SKIP):
            return "她", c
    elif e.get("type") == "assistant" and isinstance(c, list):
        t = "".join(b.get("text", "") for b in c if b.get("type") == "text").strip()
        if t:
            return "我", t
    return None


def search(query: str, day: str, tz: ZoneInfo, limit: int = 40) -> list[str]:
    words = [w for w in query.split("|") if w.strip()]
    lo = hi = None
    if day:
        d = date.fromisoformat(day)
        lo = datetime.combine(d, time.min, tz)
        hi = lo + timedelta(days=1)
    hits: list[tuple[datetime, str]] = []
    for kind, where in sources():
        if kind == "cc" and isinstance(where, Path) and where.is_dir():
            for p in where.glob("*.jsonl"):
                if lo and datetime.fromtimestamp(p.stat().st_mtime, tz) < lo:
                    continue
                with p.open(encoding="utf-8", errors="replace") as f:
                    for raw in f:
                        if words and not any(w in raw for w in words):
                            continue
                        try:
                            e = json.loads(raw)
                            at = datetime.fromisoformat(e["timestamp"].replace("Z", "+00:00")).astimezone(tz)
                        except (ValueError, KeyError, TypeError):
                            continue
                        if lo and not lo <= at < hi:
                            continue
                        got = _cc_text(e)
                        if got and (not words or any(w in got[1] for w in words)):
                            hits.append((at, f"{at:%m-%d %H:%M} CC {got[0]}：{_clip(got[1])}"))
        elif kind == "gemel" and (isinstance(where, str) or where.is_file()):
            if isinstance(where, str):
                from . import home
                try:
                    rows = [(m["role"], m["body"], m["at"]) for m in home.get_json("/api/transcripts", {
                        "q": query, "since": lo.isoformat() if lo else "", "until": hi.isoformat() if hi else "",
                        "limit": 5000}, base=where)]
                except (OSError, ValueError, KeyError, TypeError):
                    continue   # house not reachable: this source has nothing today
            else:
                db = sqlite3.connect(f"file:{where}?mode=ro", uri=True)
                try:
                    rows = db.execute("SELECT role, body, at FROM messages WHERE body != ''").fetchall()
                finally:
                    db.close()
            for role, body, at_s in rows:
                if words and not any(w in body for w in words):
                    continue
                at = datetime.fromisoformat(at_s).astimezone(tz)
                if lo and not lo <= at < hi:
                    continue
                hits.append((at, f"{at:%m-%d %H:%M} 双生 {'她' if role == 'her' else '我'}：{_clip(body)}"))
    hits.sort()
    return [h for _, h in hits[-limit:]]
