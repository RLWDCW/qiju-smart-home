"""轻量测试不下载权重。实际模型的脚本测试见 run_laya.py --check。"""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock

from engine import laya_model, llm
from engine.catalog import INITIAL, Invalid, plan
from engine.decision import decide
from engine.catalog import SCENES
from server import Store


class LayaTest(unittest.TestCase):
    def test_unloaded(self):
        with patch.object(laya_model, "_info", {}):
            self.assertEqual(decide("回家模式", INITIAL, "laya")["failure"], "service")
            with tempfile.TemporaryDirectory() as folder:
                store = Store(Path(folder) / "db.sqlite3")
                with self.assertRaises(Invalid):
                    store.dispatch("command", dict(mode="laya", text="回家模式", version=0))
                self.assertEqual(store.history(), [])

    def test_choice_maps_to_intent_classes(self):
        self.assertEqual(set(laya_model.LABELS.values()), set(SCENES) | {"on", "off", "set", "query", "other"})
        agent = Mock()
        agent.predict.return_value = {"answers":{"intent":{"choice":"阅读", "probabilities":{"阅读":.88}}}}
        with patch.object(laya_model, "_agent", agent):
            self.assertEqual(laya_model.classify("开启阅读模式"), ("read",.88))
            agent.predict.assert_called_once_with("开启阅读模式", laya_model.QUESTIONS, lang="zh")

    @patch.object(laya_model, "_info", {"model": "test"})
    def test_guard_slots_and_scene(self):
        with patch.object(laya_model, "classify", return_value=("home", .98)) as predict:
            for text in ("别开电视", "明天晚上看电影", "打开阳台的灯"):
                result = decide(text, INITIAL, "laya_policy")
                self.assertEqual(result["route"], "guard")
                self.assertFalse(result["actions"])
            predict.assert_not_called()
            self.assertTrue(decide("空调调到45度", INITIAL, "laya")["error"])
            self.assertEqual(decide("打开电视", INITIAL, "laya")["actions"], {"tv":1})
            res = decide("我回来了", INITIAL, "laya")
            self.assertEqual((res["route"], res["scene"]), ("laya","home"))
            self.assertEqual(res["trace"][0]["confidence"], .98)

    @patch.object(laya_model, "_info", {"model": "test"})
    @patch.dict(os.environ, {"HOME_LOCAL_BUILD":"test", "HOME_LLM_MODEL":"test",
                             "HOME_LLM_URL":"http://127.0.0.1:1/v1/chat/completions"})
    def test_preference_and_fallback(self):
        with patch.object(laya_model, "classify", return_value=("movie", .45)), \
                patch.object(llm, "generate", return_value=plan(scene="movie")) as gen:
            self.assertEqual(decide("我想看电影", INITIAL, "laya")["failure"], "refused")
            self.assertEqual(decide("屋里太热了", INITIAL, "laya_policy")["route"], "local")
            gen.assert_not_called()
            result = decide("我想看电影", INITIAL, "laya_policy")
            self.assertEqual((result["route"], result["scene"]), ("llm","movie"))
            gen.assert_called_once()
            with tempfile.TemporaryDirectory() as folder:
                store = Store(Path(folder) / "db.sqlite3")
                before = store.snapshot()
                out = store.compare(dict(text="我想看电影",version=0))
                self.assertEqual(list(out["results"]), ["rules", "laya", "llm", "laya_policy"])
                self.assertEqual(store.snapshot(), before)
                self.assertEqual(store.history(), [])
                for removed in ("fast", "local", "policy", "hybrid"):
                    with self.subTest(removed=removed), self.assertRaises(Invalid):
                        store.dispatch("command", dict(text="打开电视", mode=removed, version=0))
                self.assertEqual(store.snapshot(), before)
                store.dispatch("command", dict(text="打开电视", version=0))
                self.assertEqual(store.history()[0]["mode"], "laya_policy")
                self.assertEqual(store.history()[0]["model"], "test")
                self.assertEqual(store.snapshot()["state"]["tv"], 1)
