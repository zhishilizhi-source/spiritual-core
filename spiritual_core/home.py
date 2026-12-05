"""Read-only HTTP client for the 双生 house (a separate process).

SC_SHUANGSHENG_URL    default http://127.0.0.1:18300
SC_SHUANGSHENG_TOKEN  Bearer token (双生 config.local.json -> peek_token)
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request

TIMEOUT = 5
DEFAULT_URL = "http://127.0.0.1:18300"


def get_json(path: str, params: dict | None = None, base: str = "", token: str = "", timeout: float = TIMEOUT):
    """GET base+path and decode JSON. Raises OSError (URLError/timeouts included) or ValueError on failure."""
    base = (base or os.environ.get("SC_SHUANGSHENG_URL", "").strip() or DEFAULT_URL).rstrip("/")
    token = token or os.environ.get("SC_SHUANGSHENG_TOKEN", "").strip()
    url = base + path + ("?" + urllib.parse.urlencode({k: v for k, v in (params or {}).items() if v not in ("", None)}) if params else "")
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"} if token else {})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))
