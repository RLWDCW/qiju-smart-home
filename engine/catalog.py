"""模拟设备目录。0 统一表示关闭，正整数表示开启后的目标值。"""

TYPES = {
    "light": ("主灯", "亮度", "%", 1, 100, 80, "主灯|顶灯|大灯|照明灯|吊灯|灯光|电灯|灯"),
    "ac": ("空调", "温度", "℃", 16, 30, 26, "空调机|冷气|空调|制冷机"),
    "curtain": ("窗帘", "开合度", "%", 1, 100, 100, "电动窗帘|遮光帘|布帘|窗帘|帘子"),
    "tv": ("电视", "", "", 1, 1, 1, "电视机|电视|大屏幕|大屏|tv"),
    "lamp": ("落地灯", "亮度", "%", 1, 100, 45, "落地灯|床头灯|阅读灯|台灯|氛围灯|小灯"),
    "speaker": ("音箱", "音量", "%", 1, 100, 30, "智能音箱|音箱|音响|扬声器|音量"),
    "purifier": ("空气净化器", "", "", 1, 1, 1, "空气净化器|净化器|新风机|净化机"),
    "vacuum": ("扫地机器人", "", "", 1, 1, 1, "扫地机器人|扫地机|扫拖机器人|扫地车|清洁机器人"),
    "humidifier": ("加湿器", "目标湿度", "%", 30, 70, 50, "空气加湿器|加湿机|加湿器"),
    "fan": ("排风扇", "", "", 1, 1, 1, "换气扇|排风扇|排气扇|排风机|换气机"),
}

# 客厅沿用原始设备 ID，已保存的调度记录可以原样读取。
ROOMS = {"living": "客厅", "master": "主卧", "guest": "次卧",
         "study": "书房", "kitchen": "厨房", "bath": "卫生间"}
ROOM_TYPES = {
    "living": ("light", "ac", "curtain", "tv", "lamp", "speaker", "purifier", "vacuum", "humidifier"),
    "master": ("light", "lamp", "ac", "curtain", "humidifier"),
    "guest": ("light", "ac", "curtain"),
    "study": ("light", "lamp", "ac", "purifier"),
    "kitchen": ("light", "fan"),
    "bath": ("light", "fan"),
}
NAMES = {("master","lamp"): "床头灯", ("study","lamp"): "台灯",
         ("kitchen","light"): "照明灯", ("bath","light"): "照明灯"}
BY_ROOM, DEVICES, KIND, ROOM_OF = {}, {}, {}, {}
for room, types in ROOM_TYPES.items():
    BY_ROOM[room] = {}
    for kind in types:
        key = kind if room == "living" else f"{room}_{kind}"
        BY_ROOM[room][kind] = key
        KIND[key], ROOM_OF[key] = kind, room
        name = NAMES.get((room,kind), TYPES[kind][0])
        DEVICES[key] = (ROOMS[room]+name, *TYPES[kind][1:])

INITIAL = dict.fromkeys(DEVICES, 0)
INITIAL.update(light=80, ac=26, curtain=100, lamp=45, master_curtain=100, guest_curtain=100)
# 场景只更新列出的设备。未参与场景的房间维持当前状态。
def living(*values):
    return dict(zip(BY_ROOM["living"].values(), values, strict=True))


SCENES = {
    "home": {"name":"回家", "values":living(80, 26, 100, 0, 45, 0, 1, 0, 0)},
    "away": {"name":"离家", "values":{**dict.fromkeys(DEVICES, 0), "vacuum":1}},
    "movie": {"name":"观影", "values":living(0, 25, 0, 1, 15, 35, 1, 0, 0)},
    "sleep": {"name":"睡眠", "values":{**dict.fromkeys(BY_ROOM["living"].values(), 0),
              "master_light":0, "master_lamp":10, "master_ac":26, "master_curtain":0, "master_humidifier":50}},
    "morning": {"name":"晨起", "values":{**living(55, 0, 100, 0, 0, 20, 1, 0, 0),
                "master_light":50, "master_lamp":0, "master_curtain":100, "master_humidifier":0}},
    "read": {"name":"阅读", "values":{"study_light":65,"study_lamp":100,"study_ac":26,"study_purifier":1}},
}


class Invalid(ValueError):
    """可直接展示给用户的计划校验错误。"""


def devices_for_ui():
    return {k: dict(zip(("name", "param", "unit", "min", "max", "normal"), v),
                    room=ROOM_OF[k], kind=KIND[k], short=v[0][len(ROOMS[ROOM_OF[k]]):])
            for k, v in DEVICES.items()}


def validate(actions):
    if type(actions) is not dict or not actions or actions.keys() - DEVICES.keys():
        raise Invalid("指令包含未接入的设备或缺少动作。")
    for k, v in actions.items():
        name, _, unit, lo, hi, *_ = DEVICES[k]
        if type(v) is not int or (v != 0 and not lo <= v <= hi):
            if hi == 1:
                raise Invalid(f"{name}只支持打开或关闭。")
            raise Invalid(f"{name}的有效范围是 {lo}–{hi} {unit}，请重新设置。")
    return actions


def plan(scene="", actions=None, query=None):
    """统一校验来自分类器、手动开关与生成模型的提案。"""
    actions = {} if actions is None else actions
    query = [] if query is None else query
    if type(scene) is not str or (scene and scene not in SCENES):
        raise Invalid("场景不在支持列表中。")
    if type(query) is not list or not all(type(k) is str and k in DEVICES for k in query):
        raise Invalid("查询对象不明确。")
    if type(actions) is not dict:
        raise Invalid("设备动作格式不正确。")
    if query:
        if actions or scene:
            raise Invalid("请将状态查询和控制分成两次发送。")
        return {"scene": "", "actions": {}, "query": list(dict.fromkeys(query))}
    values = SCENES[scene]["values"].copy() if scene else {}
    values.update(actions)
    return {"scene": scene, "actions": validate(values), "query": []}
