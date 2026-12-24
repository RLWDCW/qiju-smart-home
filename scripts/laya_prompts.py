"""只在 train.csv 上比较 Laya 的分类问题。独立于最终实验，不自动改配置。"""
import csv
import json
from pathlib import Path
import random
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from engine import laya_model as model
from engine.model import normalize
from engine.decision import THRESHOLD


def candidates():
    zh = list(model.LABELS)
    expanded = "回家到家 离家出门 观影看电影 睡觉晚安 起床早安 读书学习 打开设备 关闭设备 调节参数 查询状态 其他".split()
    en = ["returning home", "leaving home", "watching a movie", "going to sleep", "waking up",
          "reading a book", "turn on a device", "turn off a device", "change settings", "check status", "other"]
    desc = ["回家场景，主人回来了、刚进家门", "离家场景，主人要出门或去上班", "观影场景，想看电影或追剧",
            "睡眠场景，困了、要睡觉或道晚安", "晨起场景，早安、醒了或起床", "阅读场景，想看书、读书或学习",
            "打开或启动某个设备", "关闭或停止某个设备", "设置或调节设备参数", "查询设备的当前状态", "其他需求或意图不明确"]
    empty = [""]*len(zh)
    yield list(model.LABELS.values()), desc, "判断这句中文智能家居指令的主要意图。选择最符合的一项。"
    yield zh, desc, "用户想做什么？"
    yield zh, empty, "用户想做什么？"
    yield expanded, empty, "这条指令表达了什么意图？"
    yield en, empty, "What is the user asking for?"
    yield zh, en, "What is the intent of the smart home command?"
    yield zh, expanded, "用户希望切换到哪个场景或执行什么设备操作？"
    for scene in ["回家 离家 观影 睡觉 起床 看书", "回家 离家 看电影 睡觉 起床 看书",
                  "回家 出门 看电影 睡觉 起床 看书", "回家模式 离家模式 观影模式 睡眠模式 晨起模式 阅读模式",
                  "回家 离家 观影 睡眠 晨起 阅读"]:
        for question in ["用户想做什么？", "将这条语音指令分类为场景模式、设备操作或其他意图。", "该指令属于哪种智能家居场景？"]:
            names = scene.split()+zh[6:]
            if names != zh or question != "用户想做什么？":
                yield names, empty, question


def run():
    model.load()
    rng = random.Random(42)
    with (ROOT/"data/train.csv").open(encoding="utf-8-sig") as f:
        data = list(csv.DictReader(f))
    labels = list(model.LABELS.values())
    rows = [(normalize(text), key) for key in labels
            for text in rng.sample(sorted({r["text"] for r in data if r["label"]==key}), 12)]
    results = []
    for names, values, question in candidates():
        remap = dict(zip(names, labels, strict=True))
        props = {"intent":{"type":"choice", "criteria":dict(zip(names, values, strict=True)), "instructions":question}}
        out = model._agent.predict_batch([r[0] for r in rows], props, batch_size=12, lang="zh")
        answers = [r["answers"]["intent"] for r in out]
        pairs = [(remap[a["choice"]]==label, a["probabilities"][a["choice"]]) for a,(_,label)
                 in zip(answers,rows,strict=True)]
        results.append(dict(question=props, selected=props==model.QUESTIONS, count=len(rows),
                            correct=sum(ok for ok,_ in pairs), scene_correct=sum(ok for ok,_ in pairs[:72]),
                            scene_above_threshold_correct=sum(ok and p>=THRESHOLD for ok,p in pairs[:72]),
                            scene_above_threshold_wrong=sum(not ok and p>=THRESHOLD for ok,p in pairs[:72])))
        print(len(results), results[-1]["correct"], results[-1]["scene_above_threshold_correct"], flush=True)
    (ROOT/"reports/laya-prompts.json").write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding="utf8")


if __name__ == "__main__":
    run()
