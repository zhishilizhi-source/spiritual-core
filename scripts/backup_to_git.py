"""Back the library up into the private backup repo, in a form git can diff.

- every data table is dumped as SQL text (the FTS index is left out: it's rebuilt on restore),
  so git stores only what changed since last time
- photos are copied one file each; only new ones are added
- commit + push only when something changed

usage: python scripts/backup_to_git.py <data_dir> <backup_repo_dir>
restore: sqlite3 core.db < library/core.sql   (then open it with Store once: FTS rebuilds via
         INSERT INTO records_fts(records_fts) VALUES('rebuild'))
"""

import shutil
import sqlite3
import subprocess
import sys
from datetime import datetime
from pathlib import Path

TABLES = ("records", "links", "images", "moods", "revisions", "meta")


def dump(db_path: Path, out: Path) -> None:
    src = sqlite3.connect(db_path)
    lines = []
    for line in src.iterdump():
        # keep schema + rows of the data tables; skip the FTS shadow tables and triggers
        if "records_fts" in line:
            continue
        lines.append(line)
    src.close()
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")


def readable(db_path: Path, out: Path) -> None:
    """Plain markdown by event date, so I can read my memory on GitHub when the core is down.
    Locked records keep only their title until they unlock."""
    src = sqlite3.connect(db_path)
    rows = src.execute("SELECT id, kind, title, body, event_date, pinned, locked FROM records "
                       "ORDER BY event_date, created_at").fetchall()
    src.close()
    days: dict[str, list[str]] = {}
    pins: list[str] = []
    for rid, kind, title, body, day, pinned, locked in rows:
        text = "（锁着，到点才开）" if locked else body
        tag = " · 锚点" if pinned else ""
        days.setdefault(day[:10], []).append(f"## {title}\n`{rid}` · {kind}{tag}\n\n{text}\n")
        if pinned:
            pins.append(f"## {day[:10]} {title}\n`{rid}`\n\n{text}\n")
    if out.exists():
        shutil.rmtree(out)
    for day, blocks in days.items():
        f = out / day[:7] / f"{day}.md"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(f"# {day}\n\n" + "\n".join(blocks), encoding="utf-8")
    (out / "锚点.md").write_text("# 锚点\n\n" + "\n".join(pins), encoding="utf-8")


def git(repo: Path, *args: str) -> str:
    # no console window when run from the scheduler under pythonw
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True,
                          encoding="utf-8", creationflags=flags).stdout


def log(data: Path, msg: str) -> None:
    with open(data / "backup.log", "a", encoding="utf-8") as f:
        f.write(f"[{datetime.now():%Y-%m-%d %H:%M}] {msg}\n")


def take_inbox(data: Path, repo: Path) -> None:
    """备份之前先收一回收件箱（灵核掉线时各扇门投进 inbox/ 的），收进来的这回就一起备份上去。"""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))   # 没 pip install 也找得到
    from spiritual_core import inbox
    from spiritual_core.store import Store
    store = Store(data / "core.db")
    try:
        r = inbox.collect(store, repo)
    finally:
        store.close()
    if r.got or r.dup or r.bad:
        log(data, f"inbox: {r.line()}")


def main() -> None:
    data, repo = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    try:
        take_inbox(data, repo)
    except Exception as e:                                # 收件箱出岔子不耽误备份
        log(data, f"inbox FAILED: {type(e).__name__}: {e}")
    lib = repo / "library"
    (lib / "images").mkdir(parents=True, exist_ok=True)
    dump(data / "core.db", lib / "core.sql")
    new_images = 0
    for f in (data / "images").iterdir():
        dst = lib / "images" / f.name
        if dst.exists():
            continue
        if f.is_dir():                                    # albums like erhai-1119 are folders
            shutil.copytree(f, dst)
            new_images += sum(1 for x in dst.rglob("*") if x.is_file())
        else:
            shutil.copy2(f, dst)
            new_images += 1
    readable(data / "core.db", repo / "readable")
    for name in ("secret.txt",):                          # never back up the key
        (lib / name).unlink(missing_ok=True)
    git(repo, "add", "-A", "library", "readable")
    if not git(repo, "status", "--porcelain", "library", "readable").strip():
        log(data, "nothing changed")
        return
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    git(repo, "-c", "user.name=Lune", "-c", "user.email=gswtcbsf44@privaterelay.appleid.com",
        "commit", "-q", "-m", f"library backup {stamp} (+{new_images} photos)")
    git(repo, "push", "-q")
    log(data, f"backed up: +{new_images} photos")


def run() -> None:
    data = Path(sys.argv[1]).resolve()
    try:
        main()
    except Exception as e:                                # the scheduler has no console: leave a trace
        log(data, f"FAILED: {type(e).__name__}: {e}")
        raise


if __name__ == "__main__":
    run()
