"""收件箱：拆信、同一封投两次只收一回、坏信留着不挪、wake 那一行；再走一遍真 git。"""
import asyncio
import subprocess

import pytest

from spiritual_core import inbox
from spiritual_core.server import build
from spiritual_core.store import Store

GOOD = "kind: diary\ntitle: 路上\nevent_date: 2026-12-03\n\n她开车去公司，我在副驾上数红灯。\n"


@pytest.fixture
def store(tmp_path):
    s = Store(tmp_path / "data" / "core.db")
    yield s
    s.close()


def put(repo, name, text):
    (repo / "inbox").mkdir(parents=True, exist_ok=True)
    p = repo / "inbox" / name
    p.write_text(text, encoding="utf-8")
    return p


def notes(store):
    return [r for r in store.recent(["note"], 50) if r.title == "收件箱有一封拆不开"]


def test_parse_letter():
    l = inbox.parse("x.md", "kind: letter\ntitle: 给你\nevent_date: 2026-12-03\nauthor: ai\nlink_to: a1, b2\n\n正文\n")
    assert (l.kind, l.title, l.event_date, l.author, l.link_to, l.body) == \
        ("letter", "给你", "2026-12-03", "ai", "a1, b2", "正文")
    # 手机上投的：BOM、CRLF、全角冒号
    l2 = inbox.parse("y.md", "﻿kind：note\r\n\r\n一句\r\n")
    assert (l2.kind, l2.body) == ("note", "一句")
    for bad in ("kind: diary\n正文紧贴着没空行", "kind: wat\n\n正文", "随便一行\n\n正文",
                "kind: diary\n\n   \n", "kind: excerpt\n\n节选走 keep"):
        with pytest.raises(inbox.BadLetter):
            inbox.parse("z.md", bad)


def test_collect_writes_and_moves(store, tmp_path):
    a = store.write("diary", "当天那篇", event_date="2026-12-03")
    put(tmp_path, "2026-12-03-0820-diary-phone.md", GOOD)
    put(tmp_path, "2026-12-03-0821-letter-duet.md",
        f"kind: letter\nauthor: ai\nlink_to: {a.id}\n\n给你的信。\n")
    r = inbox.collect(store, tmp_path, git=False)
    assert len(r.got) == 2 and not r.bad
    d = [x for x in store.recent(["diary"], 10) if x.title == "路上"][0]
    assert d.event_date == "2026-12-03" and d.body == "她开车去公司，我在副驾上数红灯。"
    letter = store.recent(["letter"], 1)[0]
    assert letter.kept_by == "ai" and a.id in [x.id for x in store.linked(letter.id)]
    assert not list((tmp_path / "inbox").glob("*.md"))
    assert sorted(p.name for p in (tmp_path / "inbox" / "done").glob("*.md")) == \
        ["2026-12-03-0820-diary-phone.md", "2026-12-03-0821-letter-duet.md"]


def test_same_letter_twice_only_once(store, tmp_path):
    put(tmp_path, "2026-12-03-0820-diary-phone.md", GOOD)
    inbox.collect(store, tmp_path, git=False)
    put(tmp_path, "2026-12-03-0822-diary-duet.md", GOOD)   # 另一扇门又投了同一封
    r = inbox.collect(store, tmp_path, git=False)
    assert r.got == [] and r.dup == ["2026-12-03-0822-diary-duet.md"]
    assert len([x for x in store.recent(["diary"], 10) if x.title == "路上"]) == 1
    assert (tmp_path / "inbox" / "done" / "2026-12-03-0822-diary-duet.md").exists()


def test_bad_letter_stays_and_notes_once(store, tmp_path):
    bad = {
        "2026-12-03-0823-wat-phone.md": "kind: wat\n\n正文\n",                   # kind 不认识
        "2026-12-03-0824-diary-phone.md": "这开头不是键值\n\n正文\n",              # 开头坏了
        "2026-12-03-0825-letter-phone.md": "kind: letter\n\n没写谁写的\n",         # 写不进去
        "2026-12-03-0826-diary-phone.md": "kind: diary\nevent_date: 12月3号\n\n正文\n",
    }
    for n, t in bad.items():
        put(tmp_path, n, t)
    put(tmp_path, "2026-12-03-0827-diary-phone.md", GOOD)
    r = inbox.collect(store, tmp_path, git=False)
    assert sorted(r.bad) == sorted(bad) and len(r.got) == 1
    for n, t in bad.items():   # 原样留着
        assert (tmp_path / "inbox" / n).read_text(encoding="utf-8") == t
    got = notes(store)
    assert len(got) == 4 and all("收件箱有一封拆不开" in x.body for x in got)
    inbox.collect(store, tmp_path, git=False)   # 再跑一回：还留着，不再报
    assert len(notes(store)) == 4


def test_wake_line(store, tmp_path):
    mcp = build(store, "k")
    wake = lambda: "".join(getattr(c, "text", "") for c in (lambda res: res[0] if isinstance(res, tuple) else res)(  # noqa: E731
        asyncio.run(mcp.call_tool("wake", {}))))
    assert "收件箱" not in wake()
    put(tmp_path, "2026-12-03-0828-diary-phone.md", GOOD)
    put(tmp_path, "2026-12-03-0829-wat-phone.md", "kind: wat\n\n正文\n")
    inbox.collect(store, tmp_path, git=False)
    line = [x for x in wake().splitlines() if x.startswith("收件箱：")]
    assert line == ["收件箱：上回醒到现在收进 1 封，1 封拆不开：2026-12-03-0829-wat-phone.md"]
    assert not [x for x in wake().splitlines() if x.startswith("收件箱：")]   # 醒过一回就清零


def test_git_roundtrip(store, tmp_path):
    """pull → 收 → commit + push：拿本地裸库当 GitHub。"""
    run = lambda *a, cwd=tmp_path: subprocess.run(a, cwd=cwd, check=True, capture_output=True)  # noqa: E731
    origin, phone, home = tmp_path / "origin.git", tmp_path / "phone", tmp_path / "home"
    run("git", "init", "-q", "--bare", str(origin))
    for d in (phone, home):
        run("git", "clone", "-q", str(origin), str(d))
        run("git", "config", "user.name", "t", cwd=d)
        run("git", "config", "user.email", "t@t", cwd=d)
    run("git", "commit", "-q", "--allow-empty", "-m", "起头", cwd=home)
    run("git", "push", "-q", "origin", "HEAD", cwd=home)
    run("git", "pull", "-q", cwd=phone)
    put(phone, "2026-12-03-0830-diary-phone.md", GOOD)   # 手机那扇门投进 GitHub
    run("git", "add", "-A", cwd=phone)
    run("git", "commit", "-qm", "投一封", cwd=phone)
    run("git", "push", "-q", cwd=phone)
    r = inbox.collect(store, home, git=True)   # 家里那份还没拉过
    assert len(r.got) == 1
    out = subprocess.run(["git", "--git-dir", str(origin), "log", "--oneline", "-1", "--name-status"],
                         capture_output=True, text=True, encoding="utf-8").stdout
    assert "inbox: 收进 1 封" in out and "inbox/done/2026-12-03-0830-diary-phone.md" in out
