"""手动收一回收件箱：python scripts/inbox.py <data_dir> [备份库路径]

平时不用手动跑：灵核起来时收一回，backup_to_git.py 每次跑之前收一回。
信的格式和规矩见 spiritual_core/inbox.py 开头。
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from spiritual_core import inbox  # noqa: E402
from spiritual_core.store import Store  # noqa: E402

if __name__ == "__main__":
    data = Path(sys.argv[1] if len(sys.argv) > 1 else "data").resolve()
    repo = Path(sys.argv[2]) if len(sys.argv) > 2 else inbox.backup_repo()
    if repo is None:
        sys.exit("找不到备份库：传第二个参数，或者设 SC_BACKUP_REPO")
    store = Store(data / "core.db")
    try:
        print(inbox.collect(store, repo).line())
    finally:
        store.close()
