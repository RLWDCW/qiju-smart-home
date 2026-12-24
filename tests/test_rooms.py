"""房间范围、分句继承、场景、事务、旧数据兼容性。全部使用模拟状态。"""
import json
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from engine import laya_model, llm
from engine.catalog import BY_ROOM, INITIAL, KIND, ROOMS, ROOM_OF, SCENES, Invalid, devices_for_ui, plan
from engine.decision import decide
from server import Store, Conflict


class RoomTests(unittest.TestCase):
    def test_registry(self):
        devices = devices_for_ui()
        self.assertEqual(list(map(len,BY_ROOM.values())), [9,5,3,4,2,2])
        self.assertEqual(len(set(d["name"] for d in devices.values())),25)
        for room, types in BY_ROOM.items():
            for kind,key in types.items():
                d=devices[key]
                self.assertEqual((d["room"],d["kind"]),(room,kind))
                self.assertEqual(d["name"], ROOMS[room]+d["short"])
                self.assertEqual(plan(actions={key:d["normal"]})["actions"][key],d["normal"])

    def test_canonical_multiclause(self):
        cases = [
            ("打开卧室的灯，关闭客厅的电视",{"master_light":80,"tv":0}),
            ("把客厅空调调到26度，卧室调到24度",{"ac":26,"master_ac":24}),
            ("把次卧和书房空调分别调到二十二度和二十五度",{"guest_ac":22,"study_ac":25}),
            ("主卧打开空调，再调到24度",{"master_ac":24}),
            ("打开主卧灯和次卧灯",{"master_light":80,"guest_light":80}),
            ("打开厨房和卫生间的排风扇",{"kitchen_fan":1,"bath_fan":1}),
            ("关掉客厅电视再把书房台灯调到三成",{"tv":0,"study_lamp":30}),
            ("开主卧床头灯，然后关掉窗帘",{"master_lamp":45,"master_curtain":0}),
            ("书房空气净化器打开，卫生间照明灯调到50%",{"study_purifier":1,"bath_light":50}),
        ]
        for text, expected in cases:
            with self.subTest(text=text):
                self.assertEqual(decide(text,INITIAL,"rules")["actions"],expected)

    def test_current_room(self):
        for room,device in BY_ROOM.items():
            self.assertEqual(decide("打开灯",INITIAL,"rules",room)["actions"],{device["light"]:80})
            self.assertEqual(decide("打开主卧的灯",INITIAL,"rules",room)["actions"],{"master_light":80})
        state={**INITIAL, "master_ac":24, "guest_ac":28}
        self.assertEqual(decide("空调调低两度",state,"rules","guest")["actions"],{"guest_ac":26})
        self.assertEqual(decide("窗帘全开",INITIAL,"rules","master")["actions"],{"master_curtain":100})

    def test_scope_and_query(self):
        all_lights={k for k,t in KIND.items() if t in ("light","lamp")}
        self.assertEqual(len(all_lights),9)
        for r,name in ROOMS.items():
            keys=set(BY_ROOM[r].values())
            self.assertEqual(set(decide(f"查询{name}所有设备状态",INITIAL,"rules")["query"]),keys)
            pred=decide(f"关闭除{name}以外的所有灯",INITIAL,"rules")
            self.assertEqual(pred["actions"],dict.fromkeys(all_lights-keys,0))
        self.assertEqual(decide("查询主卧空调和书房台灯的状态",INITIAL,"rules")["query"],["master_ac","study_lamp"])
        self.assertEqual(decide("关闭全屋设备",INITIAL,"rules")["actions"],dict.fromkeys(INITIAL,0))
        self.assertEqual(set(decide("打开所有空调",INITIAL,"rules")["actions"]),{"ac","study_ac","master_ac","guest_ac"})

    def test_reject_whole_plan(self):
        for text in ["打开客厅电视，主卧空调调到35度","打开厨房空调","打开阳台灯","把卫生间排风扇设为20%",
                     "主卧空调调到26度，次卧空调调到17度，主卧空调调到27度","打开厨房灯，查询书房台灯状态",
                     "打开厨房灯，关闭次卧净化器","打开和关闭厨房灯","关闭除书房以外的所有灯，不要关主卧的灯"]:
            with self.subTest(text=text):
                p=decide(text,INITIAL,"rules")
                self.assertEqual(p["failure"],"refused")
                self.assertFalse(p["actions"] or p["query"])

    def test_scene_scope(self):
        sleep=decide("我要睡觉了",INITIAL,"rules")
        self.assertEqual(sleep["scene"],"sleep")
        self.assertTrue(all(sleep["actions"][k]==0 for k in BY_ROOM["living"].values()))
        self.assertEqual(sleep["actions"]["master_ac"],26)
        self.assertEqual(sleep["actions"]["master_lamp"],10)
        self.assertEqual({ROOM_OF[k] for k in SCENES["read"]["values"]},{"study"})
        self.assertEqual(set(SCENES["away"]["values"]),set(INITIAL))

    @patch.dict(os.environ,{"HOME_LLM_URL":"http://127.0.0.1:1/","HOME_LLM_MODEL":"test"})
    @patch.object(laya_model, "_info", {"model":"test"})
    def test_policy_local_and_safety(self):
        with patch.object(laya_model,"classify",return_value=("sleep",.98)),patch.object(llm,"generate") as gen:
            for text,actions in [("次卧太暗了",{"guest_light":80}),("帮我主卧有点热",{"master_ac":24})]:
                result=decide(text,INITIAL,"laya_policy")
                self.assertEqual(result["actions"],actions)
                self.assertEqual(result["route"],"local")
            for mode in ("llm","laya_policy"):
                self.assertEqual(decide("打开和关闭厨房灯",INITIAL,mode)["failure"],"refused")
            gen.assert_not_called()
            for answer in (plan(actions={"light":80}),plan(actions={"study_light":0}),plan(scene="movie")):
                gen.return_value=answer
                rejected=decide("打开书房主灯",INITIAL,"llm")
                self.assertEqual(rejected["failure"],"output")
                self.assertFalse(rejected["actions"])

    def test_store_upgrade_undo_compare(self):
        with tempfile.TemporaryDirectory() as tmp:
            db=Path(tmp)/"demo.sqlite3"
            store=Store(db)
            old={k:INITIAL[k] for k in BY_ROOM["living"].values()}
            record=json.dumps({"kind":"control","before":old,"after":dict(old,tv=1)})
            with closing(sqlite3.connect(db)) as conn, conn:
                conn.execute("INSERT INTO events(payload) VALUES (?)",(record,))
            snap=store.snapshot()
            self.assertEqual(snap["state"],dict(INITIAL,tv=1))
            self.assertEqual(store.history(),[json.loads(record)])
            body={"text":"打开灯，关闭客厅电视","room":"study","version":1,"mode":"rules"}
            preview=store.compare(body)
            self.assertEqual(preview["results"]["rules"]["actions"],{"study_light":80,"tv":0})
            self.assertEqual(store.snapshot(),snap)
            applied=store.dispatch("command",body)
            self.assertEqual(applied["state"],dict(INITIAL,study_light=80))
            with self.assertRaises(Conflict):
                store.dispatch("command",body)
            self.assertEqual(store.dispatch("undo",{"version":2})["state"],snap["state"])
            scene=store.dispatch("scene",{"version":3,"scene":"read"})
            self.assertEqual(scene["state"],{**snap["state"],**SCENES["read"]["values"]})
            self.assertEqual(store.dispatch("reset",{"version":4})["state"],INITIAL)
            with self.assertRaises(Invalid):
                store.dispatch("command",dict(body,room="balcony",version=5))
            with self.assertRaises(Invalid):
                store.dispatch("scene",dict(scene="unknown",version=5))
