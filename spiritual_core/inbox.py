"""收件箱：灵核掉线（cpolar 断、电脑睡、18200 挂）的时候，能碰 GitHub 的门往备份库 inbox/ 投 md，
灵核回来以后一封封收进库里，那天就不丢。（陆能 12-03 的方案）

一封信：inbox/「日期-时分-kind-门.md」，开头几行照 write 的参数写 `键: 值`
（kind、title、event_date、author、link_to），空一行往下是正文。

- 收：pull 备份库 → 一封封走 Store.write → 挪进 inbox/done/ → commit + push
- 正文哈希记进 meta（inbox:哈希），同一封投两次只收一回
- 拆不开的（开头坏了、kind 不认识、写不进去）原样留在 inbox/ 不挪，写一条 note
  「收件箱有一封拆不开：文件名」；同一封只报一回，不然每跑一次报一次
- 什么时候收：灵核起来时一回、backup_to_git.py 每次跑之前一回，不另开定时
- wake 多一行：上回醒到现在收进几封、哪几封拆不开
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from .store import KINDS, Store, StoreError

FIELDS = ("kind", "title", "event_date", "author", "link_to")
# write 那个口子本来就不收的几样（照 server.write）：原话节选走 keep，心里话走 confide，照片走网页
REFUSED = ("excerpt", "inner", "image")
SINCE_WAKE = "inbox:since_wake"
# 跟 backup_to_git.py 同一个身份提交
GIT_ID = ("-c", "user.name=Lune", "-c", "user.email=gswtcbsf44@privaterelay.appleid.com")


class BadLetter(ValueError):
    """这封拆不开。"""


@dataclass
class Letter:
    name: str
    kind: str
    body: str
    title: str = ""
    event_date: str = ""
    author: str = ""
    link_to: str = ""

    @property
    def digest(self) -> str:
        return hashlib.sha256(self.body.encode("utf-8")).hexdigest()[:16]


def parse(name: str, text: str) -> Letter:
    """拆一封：开头几行 `键: 值`（全角冒号也认），空一行往下是正文。"""
    text = text.lstrip("﻿").replace("\r\n", "\n")
    head, sep, body = text.partition("\n\n")
    if not sep or not body.strip():
        raise BadLetter("没有空行隔开的正文")
    meta: dict[str, str] = {}
    for line in head.strip().splitlines():
        key, colon, val = line.partition(":")
        if not colon:
            key, colon, val = line.partition("：")
        key = key.strip()
        if not colon or key not in FIELDS:
            raise BadLetter(f"开头这行拆不开：{line!r}")
        meta[key] = val.strip()
    kind = meta.get("kind", "")
    if kind not in KINDS or kind in REFUSED:
        raise BadLetter(f"kind 不认识：{kind!r}")
    return Letter(name=name, body=body.strip(), **meta)


def _many(value: str) -> list[str] | None:
    items = [x.strip() for x in (value or "").replace("，", ",").split(",") if x.strip()]
    return items or None


@dataclass
class Result:
    got: list[str] = field(default_factory=list)   # 收进去的
    dup: list[str] = field(default_factory=list)   # 投过的：只挪不收
    bad: list[str] = field(default_factory=list)   # 拆不开、留在原地的

    def line(self) -> str:
        s = f"收进 {len(self.got)}，重投 {len(self.dup)}，拆不开 {len(self.bad)}"
        return s + ("：" + "、".join(self.bad) if self.bad else "")


def _git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)   # 计划任务底下跑，别弹黑窗
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True,
                          encoding="utf-8", creationflags=flags)


def collect(store: Store, repo: str | Path, git: bool = True) -> Result:
    """收一回。git=False 不 pull 不 push（测试、手上没网时用）。"""
    repo = Path(repo)
    box = repo / "inbox"
    res = Result()
    if git and (repo / ".git").exists():
        _git(repo, "pull", "--ff-only", "-q")   # 拉不下来也照收本地已有的
    if not box.is_dir():
        return res
    for f in sorted(box.glob("*.md")):
        raw = f.read_bytes()
        try:
            letter = parse(f.name, raw.decode("utf-8"))
            key = "inbox:" + letter.digest
            if store.meta_get(key):
                res.dup.append(f.name)
            else:
                store.write(letter.kind, letter.body, letter.event_date or None, letter.title or None,
                            link_to=_many(letter.link_to), kept_by=letter.author)
                store.meta_set(key, f.name)
                res.got.append(f.name)
        except (BadLetter, StoreError, UnicodeDecodeError) as e:
            res.bad.append(f.name)
            flag = "inbox-bad:" + hashlib.sha256(raw).hexdigest()[:16]
            if not store.meta_get(flag):
                store.write("note", f"收件箱有一封拆不开：{f.name}（{e}）", title="收件箱有一封拆不开")
                store.meta_set(flag, f.name)
            continue
        (box / "done").mkdir(exist_ok=True)
        shutil.move(str(f), str(box / "done" / f.name))
    _remember(store, res)
    if git and (res.got or res.dup) and (repo / ".git").exists():
        _git(repo, "add", "-A", "inbox")
        msg = f"inbox: 收进 {len(res.got)} 封" + (f"，重投 {len(res.dup)} 封" if res.dup else "")
        _git(repo, *GIT_ID, "commit", "-q", "-m", msg)
        _git(repo, "push", "-q")
    return res


def _remember(store: Store, res: Result) -> None:
    acc = json.loads(store.meta_get(SINCE_WAKE) or '{"got": 0, "bad": []}')
    acc["got"] += len(res.got)
    acc["bad"] = sorted(set(acc["bad"]) | set(res.bad))
    store.meta_set(SINCE_WAKE, json.dumps(acc, ensure_ascii=False))


def wake_line(store: Store) -> str:
    """wake 那一行：上回醒到现在收进几封、哪几封拆不开。读完清零；啥也没有就空着。"""
    acc = json.loads(store.meta_get(SINCE_WAKE) or '{"got": 0, "bad": []}')
    if not acc["got"] and not acc["bad"]:
        return ""
    store.meta_set(SINCE_WAKE, json.dumps({"got": 0, "bad": []}))
    line = f"收件箱：上回醒到现在收进 {acc['got']} 封"
    if acc["bad"]:
        line += f"，{len(acc['bad'])} 封拆不开：" + "、".join(acc["bad"])
    return line


def backup_repo() -> Path | None:
    """备份库在哪：SC_BACKUP_REPO，不设就找家目录下的 spiritual-core-backup；都没有就不收。"""
    p = Path(os.environ.get("SC_BACKUP_REPO") or Path.home() / "spiritual-core-backup")
    return p if p.is_dir() else None
