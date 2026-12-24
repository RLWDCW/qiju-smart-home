"""离线验证生成模型的故障分类、超时边界和混合模型路由。"""
import csv
import json
import os
import tempfile
import unittest
from unittest.mock import patch

from engine import llm, laya_model
from engine.catalog import INITIAL, Invalid, plan
from engine.decision import decide
from engine.model import ROOT
from scripts.evaluate import exact
from server import Store, Conflict
from pathlib import Path


@patch.dict(os.environ, {"HOME_LLM_MODEL":"stub", "HOME_LLM_URL":"http://127.0.0.1:1/v1/chat/completions"})
class LocalTests(unittest.TestCase):
    def test_compare_is_read_only(self):
        with tempfile.TemporaryDirectory() as folder:
            store=Store(Path(folder)/"x.sqlite3")
            body={"text":"今天好累，准备睡了","version":0}
            before=store.snapshot()
            with patch.dict(os.environ, {"HOME_LOCAL_BUILD":"test"}), patch.object(llm, "generate", return_value=plan(scene="sleep")):
                output=store.compare(body)
            self.assertEqual(set(output["results"]),{"rules","llm"})
            self.assertEqual(output["results"]["llm"]["scene"],"sleep")
            self.assertEqual(store.snapshot(),before)
            self.assertEqual(store.history(),[])
            with self.assertRaises(Conflict):
                store.compare(dict(body,version=42))

    def test_compare_does_not_call_external_model(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {"HOME_LLM_URL":"https://example.org/model"}):
            store=Store(Path(folder)/"x.sqlite3")
            with patch.object(llm, "generate") as gen:
                result=store.compare({"version":0,"text":"我想舒舒服服歇一会"})
                self.assertEqual(set(result["results"]),{"rules"})
                gen.assert_not_called()

    @patch.object(laya_model, "_info", {"model":"test"})
    @patch.object(laya_model,"classify",return_value=("other",.2))
    def test_route_policy(self, predict):
        with patch.object(llm, "generate", return_value=plan(scene="movie")) as gen:
            self.assertEqual(decide("打开电视",INITIAL,"laya_policy")["route"],"laya")
            hot=decide("屋里太热了",INITIAL,"laya_policy")
            self.assertEqual(hot["actions"],{"ac":24})
            self.assertEqual(hot["route"],"local")
            self.assertEqual(decide("屋里太热了",INITIAL,"laya")["failure"],"refused")
            self.assertEqual(decide("别开电视",INITIAL,"laya_policy")["route"],"guard")
            gen.assert_not_called()
            h=decide("现在想看个片子放松放松",INITIAL,"laya_policy")
            self.assertEqual(h["scene"],"movie")
            gen.assert_called_once()
            self.assertEqual(gen.call_args.kwargs["timeout"],.42)
            self.assertEqual(gen.call_args.kwargs["room"],"living")
            self.assertEqual(decide("屋里太热了",INITIAL,"llm")["route"],"llm")

    def test_invalid_response_types(self):
        for item in ['{"scene":"read","actions":null}', '{"actions":{"tv":1,"tv":0}}',
                     '{"scene":"sleep","scene":"movie"}', '{"query":"ac"}', '{"unknown":1}',
                     '{"actions":{"ac":true}}', 'bad', 'null', '[]', '{"actions":{"oven":1}}']:
            with self.subTest(item=item), self.assertRaises(llm.OutputError):
                llm.decode(item)
        self.assertEqual(llm.decode('{"scene":"movie","actions":{"ac":22}}')["actions"]["ac"],22)
        with self.assertRaises(Invalid) as cm:
            llm.decode("{}")
        self.assertNotIsInstance(cm.exception, llm.OutputError)

    def test_dont_credit_failed_inference(self):
        for err, failure in [(llm.ServiceError('timeout'),"service"),
                             (llm.OutputError('invalid'),"output"),(Invalid('unclear'),"refused")]:
            with self.subTest(failure=failure), patch.object(llm,"generate",side_effect=err):
                pred=decide('屋里太热了',INITIAL,'llm')
                self.assertEqual(pred["failure"],failure)
                self.assertEqual(exact({"reject":"1"},pred),failure=="refused")
                self.assertEqual(pred["actions"],{})

    @patch.object(laya_model, "_info", {"model":"test"})
    @patch.object(laya_model,"classify",return_value=("other",.2))
    def test_deadline_drops_late_actions(self, predict):
        with patch("engine.decision.time.perf_counter_ns",side_effect=[0,455_000_000,455_500_000]), \
             patch.object(llm,"generate",return_value=plan(scene='home')):
            result=decide("地上好多饼干屑",INITIAL,"laya_policy")
            self.assertFalse(result["actions"] or result["scene"])
            self.assertEqual(result["failure"],"service")
            self.assertGreater(result["ms"],450)

    def test_no_identical_fewshot_questions(self):
        samples={q for q,_ in llm.EXAMPLES}
        for name in ["test.csv","challenge.csv","holdout.csv","rooms.csv"]:
            with (ROOT/"data"/name).open(encoding="utf-8-sig") as f:
                self.assertFalse(samples & {r["text"] for r in csv.DictReader(f)})

    def test_explicit_scene_query_conflict(self):
        with self.assertRaises(llm.OutputError):
            llm.decode(json.dumps({"scene":"read","query":["ac"]}))
