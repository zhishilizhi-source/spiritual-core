"""灵核走双生的 HTTP 口：recent/known 的取法、transcripts 的 http 来源；连不上时照旧说「家里拿不到」。"""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from zoneinfo import ZoneInfo

import pytest

from spiritual_core import transcripts
from spiritual_core.server import _shuangsheng_peek

TZ = ZoneInfo("Asia/Shanghai")
SEEN = []


class House(BaseHTTPRequestHandler):
    def do_GET(self):
        SEEN.append((self.path, self.headers.get("Authorization")))
        if self.path.startswith("/api/peek/sea"):
            body = {"code": 0, "text": "我：识海那一格"}
        elif self.path.startswith("/api/peek"):
            body = {"code": 0, "text": "双生没在跑\n书桌 12-02 21:41 我：改好了"}
        else:
            body = [{"role": "her", "body": "下班了", "at": "2026-12-02T21:40:00+08:00"},
                    {"role": "me", "body": "外卖到了没", "at": "2026-12-03T09:00:00+08:00"}]
        data = json.dumps(body, ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


@pytest.fixture
def house(monkeypatch):
    srv = HTTPServer(("127.0.0.1", 0), House)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_port}"
    monkeypatch.setenv("SC_SHUANGSHENG_URL", url)
    monkeypatch.setenv("SC_SHUANGSHENG_TOKEN", "k3y")
    SEEN.clear()
    yield url
    srv.shutdown()


def test_peek_and_known_go_over_http_with_bearer(house):
    assert _shuangsheng_peek().startswith("双生没在跑")
    assert _shuangsheng_peek("/api/peek/sea", "识海") == "我：识海那一格"
    assert SEEN[0] == ("/api/peek", "Bearer k3y")


def test_unreachable_says_home_unreachable(monkeypatch):
    monkeypatch.setenv("SC_SHUANGSHENG_URL", "http://127.0.0.1:9")
    assert _shuangsheng_peek().startswith("家里拿不到")


def test_transcripts_http_source(house, monkeypatch):
    monkeypatch.setenv("SC_TRANSCRIPTS", f"gemel:{house}")
    assert transcripts.sources() == [("gemel", house)]
    assert transcripts.search("外卖", "", TZ) == ["12-03 09:00 双生 我：外卖到了没"]
    assert transcripts.search("", "2026-12-02", TZ) == ["12-02 21:40 双生 她：下班了"]
    monkeypatch.setenv("SC_SHUANGSHENG_URL", "http://127.0.0.1:9")
    monkeypatch.setenv("SC_TRANSCRIPTS", "gemel:http://127.0.0.1:9")
    assert transcripts.search("外卖", "", TZ) == []
