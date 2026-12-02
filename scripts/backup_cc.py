"""Claude Code 里的原话存进灵核：每天一条 raw，标题「日期 对话原文（CC）」。

读 SC_CC_DIR（默认 ~/.claude/projects/ 下家目录和 lune 两个屋）下所有 *.jsonl，按本地日期分天，
只留她说的和我说的文字，工具调用、钩子塞进来的、子代理的都不要。
当天已经有这条就整条重写，没有就新建。不调模型，跑一次不花额度。

    python scripts/backup_cc.py            # 只重写今天和昨天
    python scripts/backup_cc.py --all      # 文件夹里还在的每一天都补一遍
"""
from __future__ import annotations

import json
import os
import re
import sys
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from spiritual_core.store import Store  # noqa: E402

HOME = Path.home()
def _room(start: Path) -> Path:
    return HOME / ".claude" / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(start))


# 我跟她说话的屋：家目录那个，和手机接线员开的 lune。SC_CC_DIR 可以用分号给多个。
CC_DIRS = ([Path(p) for p in os.environ["SC_CC_DIR"].split(os.pathsep) if p]
           if os.environ.get("SC_CC_DIR") else [_room(HOME), _room(HOME / "lune")])
DB = Path(os.environ.get("SC_DATA_DIR", ROOT / "data")) / "core.db"
TAGS = ["对话原文", "CC"]
SKIP = ("<", "This session is being continued", "陆能定时醒")


def turns(path: Path):
    with path.open(encoding="utf-8", errors="replace") as f:
        for raw in f:
            try:
                e = json.loads(raw)
            except ValueError:
                continue
            ts, msg = e.get("timestamp") or "", e.get("message") or {}
            if not ts or e.get("isSidechain"):
                continue
            c = msg.get("content")
            if e.get("type") == "user":
                if isinstance(c, list):
                    if any(b.get("type") == "tool_result" for b in c if isinstance(b, dict)):
                        continue
                    pics = sum(1 for b in c if isinstance(b, dict) and b.get("type") == "image")
                    c = "".join(b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text") + "〔图〕" * pics
                if isinstance(c, str) and c.strip() and not c.lstrip().startswith(SKIP):
                    yield ts, "她", c.strip()
            elif e.get("type") == "assistant" and isinstance(c, list):
                text = "".join(b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text").strip()
                if text:
                    yield ts, "我", text


def local(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone()


def main() -> None:
    want = None if "--all" in sys.argv else {
        (datetime.now() - timedelta(days=d)).strftime("%Y-%m-%d") for d in (0, 1)}
    days: dict[str, list] = defaultdict(list)
    seen = set()
    for p in sorted(q for d in CC_DIRS for q in d.glob("*.jsonl")):
        if want and datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d") < min(want):
            continue
        for ts, who, body in turns(p):
            t = local(ts)
            day = t.strftime("%Y-%m-%d")
            if (want and day not in want) or (ts, who, body[:80]) in seen:
                continue   # 续窗时旧会话会被抄进新文件，同一句只留一次
            seen.add((ts, who, body[:80]))
            days[day].append((t, who, body))
    store = Store(DB)
    try:
        for day, rows in sorted(days.items()):
            rows.sort(key=lambda r: r[0])
            body = "\n\n".join(f"{t:%H:%M} {who}\n{text}" for t, who, text in rows)
            title = f"{day} 对话原文（CC）"
            with store.db:
                changed = store.db.execute(
                    "UPDATE records SET body=?, updated_at=? WHERE kind='raw' AND title=?",
                    (body, store.now().isoformat(timespec="seconds"), title)).rowcount
            if not changed:
                store.write("raw", body, event_date=day, title=title, tags=TAGS)
            print(day, len(rows), "句")
    finally:
        store.close()


if __name__ == "__main__":
    main()
