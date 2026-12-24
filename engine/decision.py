"""先检查约束，再进行意图识别、槽位提取和全量计划校验。"""
import os
import re
import time

from . import laya_model, llm
from .catalog import DEVICES, KIND, ROOM_OF, ROOMS, SCENES, Invalid, plan
from .model import normalize
from .spatial import resolve, ROOM_RE, key_for

MODES = ("rules", "laya", "llm", "laya_policy")
THRESHOLD = .62
KEYWORDS = {
    "home": "回家|到家|回来了|进门", "away": "离家|外出|出门|去上班",
    "movie": "观影|电影|影院|追剧", "sleep": "睡眠|睡觉|晚安",
    "morning": "晨起|起床|早安|早上好", "read": "阅读|读书|看书",
}
# Laya 未能确定操作时，混合方案先检查六种固定偏好。
LOCAL = [
    ("(?:屋里|房间|家里|客厅|我)?(?:感觉|觉得)?(?:有点|好|太|很)?(?:闷热|热)(?:了|啊|呀)?", {"ac": 24}),
    ("(?:屋里|客厅|空气|房间)(?:有点|太|很|好)?闷(?:了)?", {"purifier": 1}),
    ("(?:外头|外面)?(?:太阳|阳光|外面)(?:有点|太|很)?(?:刺眼|晃眼)(?:了)?", {"curtain": 0}),
    ("(?:地板|地上|地面)(?:有点|太|很)?脏(?:了)?", {"vacuum": 1}),
    ("(?:这里|屋里|客厅|家里)(?:有点|太|很|好)?(?:黑|暗)(?:了)?", {"light": 80}),
    ("(?:客厅|屋里|这里)(?:有点|太|很)?吵(?:了)?", {"speaker": 0, "tv": 0}),
]
QUERY = re.compile(r"查询|状态|查看|查一下|多少|几度|有没有|是否|是不是|[开关着了]没|[吗么?]|怎么样|哪些|什么情况")
OFF = re.compile(r"拉上|拉拢|合上|闭合|停止|停机|暂停|熄灭|关|静音|停掉|灭掉|合拢")
ON = re.compile(r"启动|点亮|亮一下|开|运行|工作|打扫")
UP = re.compile(r"调高|调亮|调大|升高|提高|升温|加大|亮一点|大一点|增大|升(?=\d)")
DOWN = re.compile(r"调低|调暗|调小|降低|降温|小一点|暗一点|减小|低一点|降(?=\d)")
TRIM = re.compile(r"^(?:(?:小管家|管家|嘿|嗨|听我说|你好|小栖|好的),?)+|,?(?:谢谢|麻烦了|多谢)$")


class Unclear(Exception):
    """可能需要生成式推理，和明确的约束冲突分开处理。"""


def guard(t):
    if re.search(r"(?:打开|开启|开|启动|关闭|关掉|关|停止|拉开|拉上)(?:和|并且?|同时|或|又|再|然后|,|、)(?:打开|开启|开|启动|关闭|关掉|关|停止|拉开|拉上)", t):
        raise Invalid("同一设备的动作存在冲突或缺少操作目标。")
    if not t:
        raise Invalid("请输入想要执行的指令。")
    if re.search(r"推荐|介绍|搜索|找一部|查找|哪部|讲个|笑话|讲故事|预报|歌词|片单|电影票|电影名|怎么用|多少钱", t):
        raise Invalid("目前只支持设备操作和状态查询。")
    if re.search(r"如果|只要|等到|等.+(?:再|就|后)|当.+时|要是|假如|明天|后天|定时|延迟|稍后|过一会|一会儿后|每天|小时|分钟|秒后|\d+[:点时]|半夜|等我|之后再|下周|下个星期|路上|明早|明晚|到家后|离家后", t):
        raise Invalid("当前只支持即时调度，无法处理定时或条件指令。")
    if re.search(r"没说|还没|不|勿|别|禁止|取消|停止.{0,3}模式|保持不变", t.replace("是不是", "").replace("看不清", "").replace("分别","")):
        raise Invalid("指令含否定或排除条件，请直接说明希望执行的动作。")
    if re.search(r"冰箱|热水器|门锁|解锁|燃气|(?<!排)风扇|电扇|插座|投影仪|洗衣机|烤箱|窗户|制热|除湿|风速|色温|频道|换台|饭煲|豆浆机|饮水机|微波炉", t):
        raise Invalid("该设备或功能未接入，请检查房间和设备名称。")
    if re.search(r"[-+负]\d|\d+\.\d|百[^分]|万|千", t):
        raise Invalid("参数需要使用范围内的非负整数。")


def slot(k, chunk, state, intent):
    name, _, _, lo, hi, normal, _ = DEVICES[k]
    kind = KIND[k]
    nums = re.findall(r"\d+", chunk)
    plus, minus = UP.search(chunk), DOWN.search(chunk)
    off, on = OFF.search(chunk), ON.search(chunk)
    if len(nums) > 1 or (plus and minus) or (off and on):
        raise Invalid(f"{name}的动作或目标值有冲突，请给出一个明确目标。")
    if nums or plus or minus or "一半" in chunk or "半开" in chunk:
        if (("亮度" in chunk and kind not in ("light", "lamp")) or ("温度" in chunk and kind != "ac")
                or ("湿度" in chunk and kind != "humidifier") or ("开合度" in chunk and kind != "curtain")):
            raise Invalid(f"参数与{name}的功能不匹配。")
        if hi == 1 or (kind == "ac" and "%" in chunk) or (kind != "ac" and re.search(r"\d(?:度|°)", chunk)):
            raise Invalid(f"参数与{name}的功能不匹配。")
        if off and not (kind == "curtain" and "一半" in chunk):
            raise Invalid(f"请分别说明{name}的开关和参数。")
        if (plus or minus) and not re.search(r"到|为|至|成", chunk):
            step = int(nums[0]) if nums else (1 if kind == "ac" else 10)
            v = (state[k] or normal) + (step if plus else -step)
            if kind in ("ac", "humidifier") and not lo <= v <= hi:
                raise Invalid(f"{name}调节后会超出 {lo}–{hi} 的范围。")
            return min(hi, max(0, v))
        if nums:
            value = int(nums[0])
            if kind == "humidifier" and value == 0:
                raise Invalid("目标湿度应为 30–70%。")
            if kind == "ac" and value == 0:
                raise Invalid("空调温度应为 16–30 ℃。")
            return value
        if kind != "ac":
            return 50
        raise Unclear()
    if re.search(r"调[成为到至]|设置为|设为|改到|温度|亮度|开合度|湿度", chunk):
        raise Invalid(f"请说明{name}要调到的数值。")
    if off:
        return 0
    if on:
        return normal
    if intent in ("on", "off") and re.search("点亮|点着|启动|熄|停掉|灭掉|合拢|关掉", chunk):
        return normal if intent == "on" else 0
    raise Unclear()


def parse_plan(parts, state, rules, trace, *, confirm_scene=False):
    selected, actions, query = "", {}, []
    just_opened = set()
    for part in parts:
        chunk, targets = part.text, part.keys
        label, conf = ("", 0) if rules else laya_model.classify(chunk)
        if not rules:
            trace.append({"text":chunk,"label":label,"confidence":conf,"room":part.room,"targets":targets})
        request = re.search(r"^(?:能|可以|请|麻烦).*(?:打开|关掉|关闭|开启|调|拉开|合上)",chunk)
        if QUERY.search(chunk) and not request:
            if not targets:
                raise Unclear()
            query.extend(targets)
            continue
        if targets:
            if any(re.search(p, chunk) for p in KEYWORDS.values()):
                raise Unclear()
            for k in targets:
                v = slot(k, chunk, {**state, **(SCENES[selected]["values"] if selected else {})}, label)
                setting = re.search(r"\d|一半|半开", chunk) or UP.search(chunk) or DOWN.search(chunk)
                override = k in just_opened and setting and v > 0
                if k in actions and actions[k] != v and not override:
                    raise Invalid(f"{DEVICES[k][0]}收到相互冲突的设置。")
                actions[k] = v
                if not setting and v > 0:
                    just_opened.add(k)
                else:
                    just_opened.discard(k)
            continue
        cue = ROOM_RE.sub("",chunk)
        match = next((k for k,p in KEYWORDS.items() if re.search(p,cue)), "")
        if rules or (confirm_scene and match and re.fullmatch(r"(?:请|帮我|麻烦)?(?:打开|切换到?|开启|进入|启动)?(?:回家|离家|观影|睡眠|晨起|阅读|影院)(?:模式|场景)|(?:我)?(?:要|准备|该)?睡觉了|晚安",cue)):
            label = match
        elif conf < THRESHOLD or (match and label != match):
            raise Unclear()
        if label not in SCENES:
            raise Unclear()
        if not rules and not re.search(r"家|进门|回来|走了|出门|出去|上班|外出|离开|观影|电影|影院|追剧|看剧|大片|睡|上床|困|晚安|休息|起床|晨|清早|早安|早上|醒|天亮|新的一天|学习|阅读|读|看书|书|作业|小说", cue):
            raise Unclear()
        if part.explicit and part.room not in {ROOM_OF[k] for k in SCENES[label]["values"]}:
            raise Invalid("该房间未参与此场景，请直接指定设备。")
        if OFF.search(cue) or re.search(r"退出|结束",cue):
            raise Invalid("请指定要切换到的场景，或直接控制具体设备。")
        if selected and selected != label:
            raise Invalid("请一次选择一种场景。")
        selected = label
    return plan(selected, actions, query)


def preference(parts):
    if len(parts)!=1 or parts[0].keys:
        return None
    part = parts[0]
    plain = re.sub(r"^(?:请|帮我|麻烦你?)", "", ROOM_RE.sub("客厅",part.text)).rstrip("哦呀")
    found = next((a for p,a in LOCAL if re.fullmatch(p,plain)),None)
    if not found:
        return None
    return plan(actions={key_for(part.room,kind):v for kind,v in found.items()})


def generate_checked(text, state, parts, room, timeout):
    # 生成模型可决定动作，但不可跨出已识别的房间、遗漏明确目标或引入额外设备。
    targets = {k for part in parts for k in part.keys}
    expected = None
    try:
        expected = parse_plan(parts,state,True,[])
    except Unclear:
        pass
    candidate = llm.generate(text,state,timeout=timeout,room=room,parts=parts)
    actual = set(candidate["actions"]) | set(candidate["query"])
    if expected:
        if (candidate["scene"]!=expected["scene"] or actual!=set(expected["actions"])|set(expected["query"])
                or bool(candidate["query"])!=bool(expected["query"])):
            raise llm.OutputError("生成计划与指令中的场景或设备不符，已取消执行。")
        if candidate["actions"] != expected["actions"]:
            raise llm.OutputError("生成计划与明确的动作或数值不符，已取消执行。")
    elif targets:
        if candidate["scene"] or actual!=targets:
            raise llm.OutputError("模型未准确覆盖指定的设备，已取消执行。")
    elif not candidate["scene"]:
        if any(ROOM_OF[k] not in {p.room for p in parts} for k in actual):
            raise llm.OutputError("模型返回了其他房间的设备，已取消执行。")
    elif any(p.explicit for p in parts) and not any(
            re.search(pattern,ROOM_RE.sub("",text)) for pattern in KEYWORDS.values()):
        raise llm.OutputError("房间指令不能自动扩展为全屋场景。")
    return candidate


def available_modes(*, compare=False):
    """自动对比只使用本机模型。外部模型需要用户明确选择。"""
    has_laya = bool(laya_model.info())
    local = bool(os.getenv("HOME_LOCAL_BUILD")) and os.getenv("HOME_LLM_URL", "").startswith("http://127.0.0.1:")
    enabled = ["rules"]
    if has_laya:
        enabled.append("laya")
    if llm.configured() and (local or not compare):
        enabled.append("llm")
        if local and has_laya:
            enabled.append("laya_policy")
    return enabled


def default_mode():
    return available_modes(compare=True)[-1]


def decide(text, state, mode=None, room="living"):
    start = time.perf_counter_ns()
    trace, route, error, failure = [], "guard", "", ""
    result = {"scene": "", "actions": {}, "query": []}
    try:
        if mode is None:
            mode = default_mode()
        if mode not in MODES or type(text) is not str or len(text) > 200:
            raise Invalid("模式无效或指令长度超过 200 个字符。")
        t = TRIM.sub("", normalize(text)).strip(",")
        guard(t)
        parts = resolve(t,room)
        if sum(bool(re.search(p,ROOM_RE.sub("",t))) for p in KEYWORDS.values())>1:
            raise Invalid("检测到多个场景，请一次选择一种场景。")
        if mode == "llm":
            route = "llm"
            if not llm.configured():
                raise llm.ServiceError("未配置大模型接口。")
            result = generate_checked(text,state,parts,room,10)
        else:
            route = "rules" if mode == "rules" else "laya"
            if route == "laya" and not laya_model.info():
                raise llm.ServiceError("此服务未加载 Laya，请使用 Laya 启动入口。")
            if mode == "laya_policy" and not llm.configured():
                raise llm.ServiceError("此服务未加载大模型。")
            try:
                result = parse_plan(parts, state, mode == "rules", trace, confirm_scene=mode=="laya_policy")
            except Unclear:
                if mode != "laya_policy":
                    raise Invalid("未能确定动作，请明确场景名称或设备和开关。")
                found = preference(parts)
                if found:
                    route = "local"
                    result = found
                else:
                    route = "llm"
                    candidate = generate_checked(text,state,parts,room,.42)
                    if time.perf_counter_ns() - start > 450_000_000:
                        raise llm.ServiceError("决策超时，未执行。请用明确的场景或设备名称重试。")
                    result = candidate
    except Invalid as exc:
        error = str(exc)
        failure = "service" if isinstance(exc, llm.ServiceError) else "output" if isinstance(exc, llm.OutputError) else "refused"
    elapsed = (time.perf_counter_ns() - start) / 1e6
    return dict(result, route=route, trace=trace, error=error, failure=failure, ms=round(elapsed, 3))
