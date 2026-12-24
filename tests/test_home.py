import csv
import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from engine.catalog import INITIAL, KIND, BY_ROOM, SCENES, Invalid, plan
from engine.decision import decide
from engine.model import ROOT
from scripts.evaluate import measure
from server import Store, Conflict, create_server


@patch.dict(os.environ, {"HOME_LLM_URL": "", "HOME_LLM_MODEL": ""})
class LogicTests(unittest.TestCase):
    def test_each_preset(self):
        for key, scene in SCENES.items():
            output = decide(scene["name"] + "模式", INITIAL)
            self.assertEqual(output["scene"], key)
            self.assertEqual(output["actions"], scene["values"])
            self.assertLessEqual(set(output["actions"]), set(INITIAL))

    def test_compound(self):
        result = decide("我要看电影，把空调调到二十四度", INITIAL)
        self.assertEqual(result["scene"], "movie")
        self.assertEqual(result["actions"], {**SCENES["movie"]["values"], "ac": 24})

    def test_local_language(self):
        for text, actions in [
            ("打开空调并调到二十五度", {"ac": 25}),
            ("把灯调到百分之六十", {"light": 60}),
            ("把窗帘拉开一半", {"curtain": 50}),
            ("窗帘全开", {"curtain": 100}),
            ("请把加湿器的湿度调到55%", {"humidifier": 55}),
            ("打开主灯、空调和电视", {"light": 80, "ac": 26, "tv": 1}),
            ("能帮我打开电视吗", {"tv": 1}),
            ("关闭所有灯", {k:0 for k,t in KIND.items() if t in ("lamp","light")}),
            ("空调调低两度", {"ac": 24}),
            ("把灯光调到六成", {"light": 60}),
            ("空调再降两度", {"ac": 24}),
            ("打开电视并关闭扫地机器人", {"tv": 1, "vacuum": 0}),
            ("开电视关窗帘", {"tv": 1, "curtain": 0}),
            ("打开音箱，音量调到50%", {"speaker": 50}),
        ]:
            with self.subTest(text=text):
                self.assertEqual(decide(text, INITIAL)["actions"], actions)

    def test_guards_and_atomicity(self):
        for text in ["今晚八点开灯", "等我回家后打开窗帘", "如果天黑就开灯", "明天打开空调",
                     "不要开电视", "开灯并关闭厨房空调", "开启观影模式并关闭洗衣机", "关灯时再把灯打开",
                     "同时进入观影和阅读模式", "打开电视，空调调到40度", "空调调成0度",
                     "把灯调至-50%", "把空调设为26.5度", "电视调到30%", "加湿器调成75%",
                     "打开空调再关闭空调", "主灯亮度调为110%", "空调温度调到50%", "播放天气预报",
                     "等天黑再帮我打开灯", "推荐一部电影给我", "空调多少度，关闭音箱", "", "x"*201]:
            with self.subTest(text=text):
                p = decide(text, INITIAL)
                self.assertTrue(p["error"])
                self.assertFalse(p["actions"] or p["query"])

    def test_no_model_offline(self):
        self.assertEqual(decide("打开电视", INITIAL)["route"], "rules")
        self.assertEqual(decide("屋里太热了", INITIAL)["failure"], "refused")
        self.assertEqual(decide("开灯", INITIAL, "llm")["failure"], "service")

    def test_queries(self):
        for text in ["电视是不是开着的", "电视开着吗", "查一下电视状态", "电视开着没有"]:
            out = decide(text, INITIAL)
            self.assertEqual(out["query"], ["tv"])
            self.assertFalse(out["actions"])
        self.assertEqual(set(decide("查询全部设备状态", INITIAL)["query"]), set(INITIAL))

    def test_untrusted_plans(self):
        for args in [{"actions": {"ac": True}}, {"actions": {"tv": 2}}, {"scene": "cinema"},
                     {"query": ["lock"]}, {"actions": {"ac": 25.0}}, {"actions": {"air": 1}},
                     {"scene": "home", "query": ["tv"]}, {"query": "tv"}, {"actions": {}}]:
            with self.assertRaises(Invalid):
                plan(**args)

    def test_dataset(self):
        with (ROOT / "data/rooms.csv").open(encoding="utf-8-sig") as f:
            rows = list(csv.DictReader(f))
        texts = {r["text"] for r in rows}
        self.assertEqual(len(texts), len(rows))
        self.assertEqual({r["room"] for r in rows},set(BY_ROOM))
        self.assertGreaterEqual(len(rows), 2000)
        self.assertEqual({r["scene"] for r in rows if r["scene"]}, set(SCENES))
        self.assertEqual({k for r in rows if r["group"] == "switch" for k in json.loads(r["actions"])}, set(INITIAL))
        metrics, _ = measure(rows, "rules")
        self.assertEqual(metrics["count"],len(rows))
        self.assertTrue(set(metrics["routes"]) <= {"rules","guard"})
        result = json.loads((ROOT/"reports/laya-rooms.json").read_text("utf8"))["results"]["laya_policy"]
        self.assertEqual(result["count"],len(rows))
        self.assertGreaterEqual(result["accuracy"],90)


class StorageTests(unittest.TestCase):
    def test_undo_and_conflict(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "test.db"
            store = Store(p)
            first = store.dispatch("command", {"text": "观影模式", "version": 0})
            self.assertEqual(first["state"], {**INITIAL,**SCENES["movie"]["values"]})
            with self.assertRaises(Conflict):
                store.dispatch("reset", {"version": 0})
            self.assertEqual(Store(p).snapshot(), first)
            restored = store.dispatch("undo", {"version": 1})
            self.assertEqual(restored["state"], INITIAL)
            with self.assertRaises(Invalid):
                store.dispatch("undo", {"version": 2})
            last = store.dispatch("command", {"text": "打开电视，打开空调并调到42度", "version": 2})
            self.assertTrue(last["last"]["error"])
            self.assertEqual(last["state"], INITIAL)
            self.assertEqual(len(store.history()), 3)

    def test_http(self):
        with tempfile.TemporaryDirectory() as d, create_server(0, Path(d) / "test.db") as service:
            threading.Thread(target=service.serve_forever, daemon=True).start()
            url = f"http://127.0.0.1:{service.server_port}"
            try:
                for path in ("/", "/app.js", "/icons.js", "/room.png", "/api/state", "/api/history", "/api/metrics"):
                    with urllib.request.urlopen(url + path, timeout=4) as r:
                        self.assertEqual(r.status, 200)
                        self.assertTrue(r.read())
                req = urllib.request.Request(url+"/api/control", b'{"version":0,"device":"tv","value":1}',
                                             {"Content-Type": "application/json"})
                with urllib.request.urlopen(req, timeout=4) as res:
                    self.assertEqual(json.load(res)["state"]["tv"], 1)
                with self.assertRaises(urllib.error.HTTPError) as cm:
                    urllib.request.urlopen(req, timeout=4)
                self.assertEqual(cm.exception.code, 409)
                req.add_header("Origin", "https://example.org")
                with self.assertRaises(urllib.error.HTTPError) as cm:
                    urllib.request.urlopen(req, timeout=4)
                self.assertEqual(cm.exception.code, 403)
            finally:
                service.shutdown()


class MockModel(BaseHTTPRequestHandler):
    def do_POST(self):
        item = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.calls.append(item["messages"][-1]["content"])
        envelope = {"choices": [{"message": {"content": self.server.content}}]}
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps(envelope).encode())


class ModelTests(unittest.TestCase):
    def test_llm_explicit_selection_and_validation(self):
        with ThreadingHTTPServer(("127.0.0.1", 0), MockModel) as service:
            service.calls = []
            service.content = '{"actions":{"ac":24}}'
            threading.Thread(target=service.serve_forever, daemon=True).start()
            env = {"HOME_LLM_URL": f"http://127.0.0.1:{service.server_port}/v1/chat/completions",
                   "HOME_LLM_MODEL": "fixture", "HOME_LLM_KEY": ""}
            try:
                with patch.dict(os.environ, env):
                    self.assertEqual(decide("打开电视", INITIAL)["route"], "rules")
                    self.assertTrue(decide("如果下雨就开灯", INITIAL)["error"])
                    self.assertEqual(service.calls, [])
                    out = decide("屋里太热了", INITIAL, "llm")
                    self.assertEqual(out["route"], "llm")
                    self.assertEqual(out["actions"], {"ac": 24})
                    self.assertEqual(len(service.calls),1)
                    self.assertTrue(service.calls[0].endswith("屋里太热了"))
                    for invalid in ['{"actions":{"ac":99}}', '{"actions":{"lock":1}}',
                                    '{"actions":{"tv":true}}', 'garbage', '{"cmd":"run"}']:
                        service.content = invalid
                        bad = decide("屋里太热了", INITIAL, "llm")
                        self.assertTrue(bad["error"])
                        self.assertFalse(bad["actions"])
            finally:
                service.shutdown()


if __name__ == "__main__":
    unittest.main()
