#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Nancy 工作台 · 本机数据同步服务
- 电脑与手机在同一局域网时，浏览器直接读写本服务，实现两端同一份数据。
- 接口：
    GET  /api/ping          健康检查
    GET  /api/data          取数据 {updated_at, payload}
    POST /api/data          存数据 {updated_at, payload}（body 为 JSON）
- 存储：data/sync_store.json
- 日志：data/sync.log
- 可选令牌：data/sync_config.json 内 {"token": "xxx"}，非空时请求需带 X-Token 头。
"""

import datetime as dt
import json
import os
import socket
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT, "data")
STORE = os.path.join(DATA_DIR, "sync_store.json")
CONF = os.path.join(DATA_DIR, "sync_config.json")
LOG = os.path.join(DATA_DIR, "sync.log")
PORT = int(os.environ.get("WB_SYNC_PORT", "8931"))
MAX_BODY = 8 * 1024 * 1024


def ensure_dir():
    os.makedirs(DATA_DIR, exist_ok=True)


def read_conf():
    try:
        with open(CONF, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def log(msg):
    ensure_dir()
    line = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S") + " " + msg + "\n"
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(line)
    except Exception:
        pass


def read_store():
    try:
        with open(STORE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {"updated_at": "", "payload": {}}


def write_store(obj):
    ensure_dir()
    tmp = STORE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)
    os.replace(tmp, STORE)


class Handler(BaseHTTPRequestHandler):
    server_version = "WorkbenchSync/1.0"

    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Token")
        self.send_header("Access-Control-Max-Age", "86400")
        self.send_header("Cache-Control", "no-store")

    def _json(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self._cors()
        self.end_headers()
        self.wfile.write(body)

    def _auth_ok(self):
        token = (read_conf().get("token") or "").strip()
        if not token:
            return True
        return (self.headers.get("X-Token") or "").strip() == token

    def do_OPTIONS(self):
        self.send_response(204)
        self._cors()
        self.end_headers()

    def do_GET(self):
        path = self.path.split("?")[0]
        if path == "/api/ping":
            self._json(200, {"ok": True, "time": dt.datetime.now().isoformat(timespec="seconds")})
            return
        if path == "/api/data":
            if not self._auth_ok():
                self._json(401, {"ok": False, "error": "token 不匹配"})
                log("GET /api/data 401 token")
                return
            d = read_store()
            log("GET /api/data %d bytes" % len(json.dumps(d.get("payload") or {}, ensure_ascii=False)))
            self._json(200, {"ok": True, "updated_at": d.get("updated_at", ""), "payload": d.get("payload") or {}})
            return
        self._json(404, {"ok": False, "error": "not found"})

    def do_POST(self):
        path = self.path.split("?")[0]
        if path != "/api/data":
            self._json(404, {"ok": False, "error": "not found"})
            return
        if not self._auth_ok():
            self._json(401, {"ok": False, "error": "token 不匹配"})
            log("POST /api/data 401 token")
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0 or length > MAX_BODY:
                raise ValueError("body 长度异常")
            raw = self.rfile.read(length)
            obj = json.loads(raw.decode("utf-8"))
            payload = obj.get("payload")
            if not isinstance(payload, dict):
                raise ValueError("payload 必须是对象")
            updated = obj.get("updated_at") or dt.datetime.now().isoformat(timespec="seconds")
            write_store({"updated_at": updated, "payload": payload})
            log("POST /api/data ok %d bytes" % length)
            self._json(200, {"ok": True, "updated_at": updated})
        except Exception as e:
            log("POST /api/data 400 %s" % e)
            self._json(400, {"ok": False, "error": str(e)})

    def log_message(self, fmt, *args):
        pass


def local_ips():
    ips = []
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("223.5.5.5", 80))
        ips.append(s.getsockname()[0])
        s.close()
    except Exception:
        pass
    return ips


def main():
    ensure_dir()
    httpd = ThreadingHTTPServer(("0.0.0.0", PORT), Handler)
    ips = local_ips()
    log("service start port=%d ips=%s" % (PORT, ",".join(ips)))
    print("Nancy 工作台同步服务已启动")
    print("  端口: %d" % PORT)
    for ip in ips:
        print("  手机端填写: http://%s:%d" % (ip, PORT))
    print("  本机: http://127.0.0.1:%d" % PORT)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        log("service stop")


if __name__ == "__main__":
    main()