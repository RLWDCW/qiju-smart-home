"""栖居 · 本机模拟调度服务。运行 python server.py --open。"""
import argparse
import json
import os
import sqlite3
import webbrowser
from contextlib import closing
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

from engine import laya_model, llm
from engine.catalog import INITIAL, SCENES, ROOMS, Invalid, devices_for_ui, plan
from engine.decision import available_modes, default_mode, decide
from engine.model import ROOT

STATIC = {
    "/": ("web/index.html", "text/html; charset=utf-8"),
    "/app.js": ("web/app.js", "application/javascript; charset=utf-8"),
    "/icons.js": ("web/icons.js", "application/javascript; charset=utf-8"),
    "/style.css": ("web/style.css", "text/css; charset=utf-8"),
    "/room.png": ("web/room.png", "image/png"),
    "/logo.svg": ("web/logo.svg", "image/svg+xml"),
    "/api/offline": ("reports/offline.json", "application/json"),
    "/api/challenge": ("reports/offline-challenge.json", "application/json"),
    "/api/http": ("reports/http.json", "application/json"),
    "/reports/http-timings.csv": ("reports/http-timings.csv", "text/csv; charset=utf-8"),
    "/api/http-laya": ("reports/http-laya.json", "application/json"),
    "/reports/http-laya-timings.csv": ("reports/http-laya-timings.csv", "text/csv; charset=utf-8"),
    "/data/challenge.csv": ("data/challenge.csv", "text/csv; charset=utf-8"),
    "/data/rooms.csv": ("data/rooms.csv", "text/csv; charset=utf-8"),
    "/data/test.csv": ("data/test.csv", "text/csv; charset=utf-8"),
    "/data/holdout.csv": ("data/holdout.csv", "text/csv; charset=utf-8"),
    "/reports/offline-errors.csv": ("reports/offline-errors.csv", "text/csv; charset=utf-8"),
}
for room in ROOMS.keys() - {"living"}:
    STATIC[f"/{room}.png"] = (f"web/{room}.png", "image/png")
for tag in ("http-rooms","http-rooms-laya"):
    STATIC[f"/api/{tag}"] = (f"reports/{tag}.json","application/json")
    name = f"reports/{tag}-timings.csv"
    STATIC["/"+name] = (name,"text/csv; charset=utf-8")
for experiment in ("live-rooms", "laya-rooms", "live", "live-challenge", "live-holdout",
                   "laya", "laya-challenge", "laya-holdout"):
    STATIC[f"/api/{experiment}"] = (f"reports/{experiment}.json", "application/json")
    for suffix in ("errors", "predictions"):
        name = f"reports/{experiment}-{suffix}.csv"
        STATIC["/" + name] = (name, "text/csv; charset=utf-8")


class Conflict(Exception):
    pass


def selected_room(body):
    room = body.get("room", "living")
    if type(room) is not str or room not in ROOMS:
        raise Invalid("房间不存在。")
    return room


class Store:
    def __init__(self, path):
        self.path = path
        path.parent.mkdir(exist_ok=True, parents=True)
        with closing(self.db()) as db, db:
            db.execute("CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, payload TEXT NOT NULL)")

    def db(self):
        return sqlite3.connect(self.path, timeout=4)

    @staticmethod
    def current(db):
        row = db.execute("SELECT id,payload FROM events ORDER BY id DESC LIMIT 1").fetchone()
        if not row:
            return {"version": 0, "state": INITIAL.copy(), "last": None}
        event = json.loads(row[1])
        return {"version": row[0], "state": {**INITIAL, **event["after"]}, "last": event}

    def snapshot(self):
        with closing(self.db()) as db:
            return self.current(db)

    def history(self):
        with closing(self.db()) as db:
            return [json.loads(r[0]) for r in db.execute("SELECT payload FROM events ORDER BY id DESC LIMIT 200")]

    def compare(self, body):
        """同一状态下只生成计划，不写入历史或修改设备。"""
        snap = self.snapshot()
        if type(body.get("version")) is not int or snap["version"] != body["version"]:
            raise Conflict()
        text = body.get("text")
        if type(text) is not str or not text.strip() or len(text) > 200:
            raise Invalid("请输入 1–200 个字符。")
        # 批量演示只允许本机模型，不向外部端点发送内容。
        modes = available_modes(compare=True)
        room = selected_room(body)
        predictions = {mode: decide(text.strip(), snap["state"], mode, room) for mode in modes}
        return {"text": text.strip(), "room":room, "state": snap["state"], "results": predictions, "version": snap["version"]}

    def dispatch(self, kind, body):
        snap = self.snapshot()
        v, before = snap["version"], snap["state"]
        if type(body.get("version")) is not int or body["version"] != v:
            raise Conflict()
        room = selected_room(body)
        if kind == "command":
            text = body.get("text")
            if type(text) is not str or not text.strip() or len(text) > 200:
                raise Invalid("请输入 1–200 个字符。")
            text = text.strip()
            mode = body.get("mode", default_mode())
            if mode not in available_modes():
                raise Invalid("不支持的决策模式。")
            result = decide(text, before, mode, room)
            if result["route"] == "laya":
                result["model"] = laya_model.info()["model"]
            if result["route"] == "llm" and os.getenv("HOME_LOCAL_BUILD"):
                result["model"] = os.getenv("HOME_LLM_MODEL")
        else:
            mode = "manual"
            if kind == "control":
                k, value = body.get("device"), body.get("value")
                if type(k) is not str:
                    raise Invalid("请选择设备。")
                actions = plan(actions={k: value})
                device = devices_for_ui()[k]
                arg = f"{value}{device['unit']}" if value and device["unit"] else ("打开" if value else "关闭")
                text = f"{device['name']} · {arg}"
            elif kind == "scene":
                scene = body.get("scene")
                if type(scene) is not str or scene not in SCENES:
                    raise Invalid("请指定有效场景。")
                actions, text = plan(scene=scene), SCENES[scene]["name"]+"模式"
            elif kind == "reset":
                actions, text = plan(actions=INITIAL), "恢复初始状态"
            elif kind == "undo":
                last = snap["last"]
                if not last or {**INITIAL, **last["before"]} == before or last["kind"] == "undo":
                    raise Invalid("暂无可撤销的变化。")
                actions, text = plan(actions={**INITIAL, **last["before"]}), "撤销上次操作"
            else:
                raise Invalid("未知操作。")
            result = dict(actions, route="manual", trace=[], ms=None, error="")
        after = {**before, **result["actions"]}
        event = dict(result, text=text, mode=mode, kind=kind, room=room, before=before, after=after,
                     time=datetime.now().astimezone().isoformat(timespec="seconds"))
        # 耗时的生成请求放在事务外。提交时核对版本，防止旧计划覆盖新状态。
        with closing(self.db()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if self.current(db)["version"] != v:
                raise Conflict()
            db.execute("INSERT INTO events(payload) VALUES (?)", (json.dumps(event, ensure_ascii=False),))
            return self.current(db)


class Handler(BaseHTTPRequestHandler):
    def send(self, data, status=200, mime="application/json; charset=utf-8"):
        if not isinstance(data, bytes):
            data = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "public,max-age=3600" if mime.startswith("image/") else "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'")
        self.end_headers()
        self.wfile.write(data)

    def local(self):
        hosts = {f"{host}:{self.server.server_port}" for host in ("127.0.0.1", "localhost")}
        host = self.headers.get("Host")
        return host in hosts and self.headers.get("Origin", "http://"+str(host)) == "http://"+str(host)

    def do_GET(self):
        if not self.local():
            return self.send({"error": "仅支持本机访问。"}, 403)
        path = urlsplit(self.path).path
        if path == "/api/state":
            return self.send(dict(self.server.store.snapshot(), devices=devices_for_ui(),
                                  rooms=ROOMS, scenes=SCENES, modes=available_modes(), default_mode=default_mode(),
                                  compare_modes=available_modes(compare=True), llm=llm.configured(), laya_model=laya_model.info() or None,
                                  local_model=os.getenv("HOME_LLM_MODEL") if os.getenv("HOME_LOCAL_BUILD") else None))
        if path == "/api/metrics":
            try:
                live, laya = [json.loads((ROOT/f"reports/{tag}-rooms.json").read_text("utf8"))
                              for tag in ("live","laya")]
                for k in ("dataset_sha256","model","prompt_sha256","build","initial_state"):
                    if live[k] != laya[k]:
                        return self.send({"error":"两批实验的输入或配置不一致。"},409)
                return self.send(dict(dataset=live["dataset"],dataset_sha256=live["dataset_sha256"],
                                      times=[live["time"],laya["time"]],
                                      results={**live["results"], **laya["results"]}))
            except (OSError,ValueError,KeyError):
                return self.send({"error":"六房间评测尚未生成。"},503)
        if path == "/api/history":
            return self.send(self.server.store.history())
        if path in STATIC:
            file, mime = STATIC[path]
            if (ROOT / file).is_file():
                return self.send((ROOT / file).read_bytes(), mime=mime)
        return self.send({"error": "没有这个资源。"}, 404)

    def do_POST(self):
        if not self.local() or self.headers.get_content_type() != "application/json":
            return self.send({"error": "需要同源 JSON 请求。"}, 403)
        if self.path not in ("/api/command", "/api/scene", "/api/control", "/api/reset", "/api/undo", "/api/compare"):
            return self.send({"error": "未知操作。"}, 404)
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 8192:
                raise Invalid("请求大小无效。")
            body = json.loads(self.rfile.read(size))
            if not isinstance(body, dict):
                raise Invalid("需要 JSON 对象。")
            if self.path == "/api/compare":
                return self.send(self.server.store.compare(body))
            return self.send(self.server.store.dispatch(self.path[5:], body))
        except Conflict:
            return self.send({"error": "家庭状态已更新，请核对后重新操作。"}, 409)
        except Invalid as exc:
            return self.send({"error": str(exc)}, 400)
        except (ValueError, RecursionError):
            return self.send({"error": "请求格式有误。"}, 400)


def create_server(port, path):
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.store = Store(path)
    return server


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description="本机智能家居演示")
    cli.add_argument("--port", type=int, default=8765)
    cli.add_argument("--open", action="store_true")
    cli.add_argument("--db", type=Path, default=ROOT / "runtime/house.sqlite3")
    args = cli.parse_args()
    try:
        server = create_server(args.port, args.db)
    except OSError:
        if args.open:
            import urllib.request
            address = f"http://127.0.0.1:{args.port}/"
            try:
                with urllib.request.urlopen(address+"api/state", timeout=1) as response:
                    existing = json.load(response)
                if existing.get("devices") == devices_for_ui() and existing.get("scenes") == SCENES:
                    webbrowser.open(address)
                    raise SystemExit(0)
            except (OSError, ValueError, AttributeError):
                pass
        print(f"Port {args.port} unavailable. If already running, open http://127.0.0.1:{args.port}/")
        raise SystemExit(1)
    address = f"http://127.0.0.1:{server.server_port}/"
    print(f"Smart Home | {address} | Ctrl+C to exit", flush=True)
    if args.open:
        webbrowser.open(address)
    with server:
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
