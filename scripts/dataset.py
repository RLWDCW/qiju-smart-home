"""可复现的合成语料。预期动作从模板的语义槽生成，不调用解析器。"""
import csv
import itertools
import json
import random
from pathlib import Path

DATA = Path(__file__).resolve().parents[1] / "data"
# 独立保存期望状态，设备目录调整时由标注者同步审核。
DEV = ["light", "ac", "curtain", "tv", "lamp", "speaker", "purifier", "vacuum", "humidifier"]
NAMES = ["主灯", "空调", "窗帘", "电视", "落地灯", "音箱", "空气净化器", "扫地机器人", "加湿器"]
ON = dict(zip(DEV, [80, 26, 100, 1, 45, 30, 1, 1, 50]))
GOLD = {
    "home": [80, 26, 100, 0, 45, 0, 1, 0, 0],
    "away": [0, 0, 0, 0, 0, 0, 0, 1, 0],
    "movie": [0, 25, 0, 1, 15, 35, 1, 0, 0],
    "sleep": [0, 26, 0, 0, 0, 0, 1, 0, 50],
    "morning": [55, 0, 100, 0, 0, 20, 1, 0, 0],
    "read": [65, 26, 70, 0, 100, 0, 1, 0, 45],
}
TRAIN = {
    "home": "回家模式 欢迎回家 到家模式 我回来了 我到家了 刚回到家 回家啦 我进门了 下班回来了 有人回家 回家场景 已经到家 我回家了 我刚进家门",
    "away": "离家模式 我要走了 我要出门了 离开家 我出去了 全家外出 我去上班了 准备出门 离家场景 没人在家 外出模式 出门模式 出去上班 我要离家",
    "movie": "观影模式 看电影 影院模式 追剧模式 播放电影 我想追剧 我要看大片 家庭影院 看电影模式 电影时间 准备观影 放电影 我要看剧 看个电影",
    "sleep": "睡眠模式 该睡觉了 我要睡了 晚安 准备睡觉 休息模式 睡觉模式 我要休息了 准备入睡 睡眠场景 去睡了 我困了 上床睡觉 睡个觉 我准备上床 上床休息",
    "morning": "晨起模式 早上好 我起床了 早安 起床模式 该起床了 叫醒我 清晨模式 早晨好 天亮了 我醒了 唤醒模式 新的一天 早起模式",
    "read": "阅读模式 看书模式 学习模式 我要看书 一起读书 读书时间 开始阅读 看会儿书 我要学习 写作业 看书时间 阅读场景 读书模式 看小说",
    "on": "打开{} 开{} 开启{} {}打开 {}开启 把{}打开 启动{} 拉开{} 点亮{} 打开一下{} {}开一下 让{}工作",
    "off": "关掉{} 关{} 关闭{} {}关闭 {}关掉 把{}关上 停止{} 拉上{} 关一下{} 关上{} 熄灭{} {}停机",
    "set": "{}调到20度 把{}调成60% 设置{}为28度 {}调低一点 {}调高一点 {}亮度50% 将{}设置为25度 {}开到70% {}调暗些 {}调亮些 {}设为23度 {}开一半",
    "query": "{}开着吗 查询{}状态 {}关了吗 {}多少度 {}现在怎么样 查看{} {}的状态 {}开了没 {}有没有开 {}现在多少 {}还在运行吗 {}是否打开",
    "other": "你好 今天天气怎么样 外面下雨了吗 播放周杰伦 现在几点 讲个故事 打开冰箱 关热水器 你是谁 饿了 听音乐 打开门锁 明天天气预报 帮帮我",
}
TEST_SCENE = {
    "home": "我刚刚回来了 咱们到家了 切换到回家场景 我已经进门啦 设置成到家模式 下班到家啦 我刚回家呢 帮我开启回家模式 全家人都回来了 我从公司回来了",
    "away": "我们都要出门了 去上班啦 开一下离家模式 马上离开家了 家里没人啦 调成外出模式 我这就走了 准备离家啦 我现在要出去一趟 换成出门模式",
    "movie": "想看一部电影 切换到观影场景 准备看大片了 咱们追剧吧 开个影院模式 进入看电影模式 把家里变成家庭影院 陪我看个电影吧 今晚要看剧 设置成观影模式",
    "sleep": "我要去睡觉了 大家晚安啦 开启睡眠场景 该上床了 该休息啦 切换到睡觉模式 我们准备入睡了 我有点困了呢 要睡觉啦 换成睡眠模式",
    "morning": "起床啦 早上好呀 开始晨起场景 大家早安啦 现在就要起床了 切换到唤醒模式 我已经醒了 新的一天开始了 启用起床模式 早晨好啊",
    "read": "我想读本书 准备看会书 切换到阅读场景 一块儿学习吧 打算看小说了 我来写作业了 该读书啦 进入学习模式 我要开始阅读了 开一下看书模式",
}
TEST_CMD = {
    "on": "给我开一下{} 麻烦打开{}吧 让{}开启吧 请把{}打开一下 现在开{}吧 把{}给我开启 打开客厅的{} {}开起来吧",
    "off": "快关掉{} 把{}关掉吧 帮我关闭{} 现在关{}吧 让{}关闭一下 关上客厅的{} 请把{}关了 {}关一下吧",
    "query": "查一下{}的状态 {}现在开着吗 帮忙看下{}开了没 我想知道{}是否开启 {}有没有打开呢 {}目前关了吗 看看{}的状态 {}现在是不是开着的",
}


def save(file, keys, rows):
    with (DATA / file).open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(keys)
        w.writerows(rows)


def generate():
    train, test = {}, {}
    for label, templates in TRAIN.items():
        for seed in templates.split():
            if "模式" in seed or "场景" in seed:
                prefixes = ["", "帮我开启", "切换到", "开启", "进入", "请启用", "打开", "设置为"]
                suffixes = ["", "吧", "。"]
            elif "{}" in seed:
                prefixes = ["", "帮我", "请", "现在", "麻烦", "给我"] if label != "query" else ["", "请问", "我想知道", "现在", "帮我看看"]
                suffixes = ["", "吧", "一下"] if label != "query" else ["", "？"]
            else:
                prefixes = ["", "小栖，", "嗨，", "管家，", "你好，", "嘿，"]
                suffixes = ["", "！", "～"]
            for prefix, suffix in itertools.product(prefixes, suffixes):
                if "{}" in seed:
                    candidates = NAMES
                    if "度" in seed and "亮度" not in seed:
                        candidates = ["空调"]
                    elif any(word in seed for word in ("拉开", "拉上", "一半")):
                        candidates = ["窗帘"]
                    elif any(word in seed for word in ("亮", "暗", "熄灭")):
                        candidates = ["主灯", "落地灯"]
                    elif label == "set" or "多少" in seed:
                        candidates = ["音箱", "窗帘", "主灯", "落地灯"]
                    if suffix and ("一下" in seed or label=="set" and suffix=="一下"):
                        continue
                    text = prefix + seed.format(candidates[len(train) % len(candidates)]) + suffix
                else:
                    text = prefix + seed + suffix
                if text.endswith(("一下吧吧", "吧吧")):
                    continue
                train[text] = label

    def add(group, text, scene="", actions=None, query=None, reject=False):
        assert text not in test, text
        expected = dict(zip(DEV, GOLD[scene])) if scene else {}
        expected.update(actions or {})
        test[text] = [group, text, scene, json.dumps(expected, ensure_ascii=False),
                      ",".join(query or []), int(reject)]

    frames = ["{}", "小管家，{}", "嘿，{}", "听我说，{}", "{}，谢谢", "嗨，{}", "{}哦", "{}呀", "管家，{}！", "{}，麻烦了"]
    for key, seeds in TEST_SCENE.items():
        for seed, frame in itertools.product(seeds.split(), frames):
            add("scene", frame.format(seed), scene=key)

    for k, name in zip(DEV, NAMES):
        for action, seeds in TEST_CMD.items():
            for seed, frame in itertools.product(seeds.split(), frames[:5]):
                t = frame.format(seed.format(name))
                if action == "query":
                    add("query", t, query=[k])
                else:
                    add("switch", t, actions={k: ON[k] if action == "on" else 0})

    for k in ["ac", "light", "lamp", "curtain", "speaker"]:
        name = NAMES[DEV.index(k)]
        for i, pattern in enumerate(["把{}调到{}", "请将{}设成{}", "{}给我设置为{}", "调一下{}到{}", "让{}保持在{}", "{}调成{}吧", "麻烦将{}设为{}", "{}改到{}"]):
            for j in range(10):
                value = 18+j if k == "ac" else 5 + j*10 + i % 5
                add("value", pattern.format(name, str(value) + ("度" if k == "ac" else "%")), actions={k: value})

    for v in range(30, 70):
        add("value", f"把加湿器的目标湿度设到{v}%", actions={"humidifier": v})

    for key, name in zip(GOLD, ["回家", "离家", "观影", "睡眠", "晨起", "阅读"]):
        for i, dev in enumerate(["ac", "light", "speaker"]):
            for j in range(10):
                v = 19+j if dev == "ac" else 10+8*j
                t = f"切到{name}模式，再把{NAMES[DEV.index(dev)]}调到{v}" + ("度" if dev == "ac" else "%")
                add("compound", t, scene=key, actions={dev: v})

    for i, (a, b) in enumerate(itertools.permutations(range(len(DEV)), 2)):
        for join in (["，同时", "并且", "，接着"] if i < 8 else ["，同时", "并且"]):
            add("compound", "打开"+NAMES[a]+join+"关闭"+NAMES[b], actions={DEV[a]: ON[DEV[a]], DEV[b]: 0})

    for t in ("不要打开电视", "空调调到38度", "明天早上打开主灯", "关闭洗衣机", "打开电视又关闭电视", "如果下雨就关窗帘"):
        for f in frames:
            add("guard", f.format(t), reject=True)
    for t, a in [("屋里太热了", {"ac": 24}), ("空气有点闷", {"purifier": 1}),
                 ("外面太刺眼了", {"curtain": 0}), ("地板脏了", {"vacuum": 1}),
                 ("这里太黑了", {"light": 80}), ("客厅太吵了", {"speaker": 0, "tv": 0})]:
        for f in frames:
            add("indirect", f.format(t), actions=a)

    # 删除与测试集完全同文的训练样本。测试意图种子独立编写，同类同义词仍可能重合。
    with (DATA / "challenge.csv").open(encoding="utf-8-sig") as f:
        extra = {row["text"] for row in csv.DictReader(f)}
    assert not (extra & set(test)), "duplicate between evaluation sets"
    train = [(t, label) for t, label in train.items() if t not in test and t not in extra]
    rows = list(test.values())
    random.Random(42).shuffle(rows)
    save("train.csv", ["text", "label"], train)
    save("test.csv", ["id", "group", "text", "scene", "actions", "query", "reject"],
         [[f"T{i:04d}", *r] for i, r in enumerate(rows, 1)])
    print(len(train), "training and", len(rows), "unique synthetic test examples")


if __name__ == "__main__":
    generate()
