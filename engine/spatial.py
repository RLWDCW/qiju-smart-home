"""解析分句中的房间、并列目标、省略的设备名称和全屋范围。"""
import re
from dataclasses import dataclass
from .catalog import BY_ROOM, DEVICES, KIND, ROOM_OF, ROOMS, TYPES, Invalid
from .model import ALIASES, DEV_RE

ROOM_NAMES = {name: key for key, name in ROOMS.items()}
ROOM_NAMES.update({"卧室":"master", "主卧室":"master", "次卧室":"guest", "客卧":"guest",
                   "客房":"guest", "起居室":"living", "书斋":"study", "洗手间":"bath",
                   "厕所":"bath", "浴室":"bath", "卫浴间":"bath"})
ROOM_RE = re.compile("|".join(sorted(ROOM_NAMES, key=len, reverse=True)))
EXCLUDE = re.compile(r"除(?:了)?("+ROOM_RE.pattern+r")(?:以外|之外|外)[的,]*")
ALL = re.compile(r"全屋|全家所有|家里所有|所有房间|每个房间|全部房间|整套房|整屋")
GROUP = re.compile(r"所有|全部的?|统统|每一?个")
UNKNOWN = re.compile(r"阳台|餐厅|玄关|走廊|过道|储藏室|储物间|车库|花园|室外|地下室|阁楼|儿童房|衣帽间|影音室|楼上|楼下|一楼|二楼|客卫|主卫|洗衣房|露台|饭厅|门厅|院子|工作室|办公室|房间\d+")
JOIN = re.compile(r"(?:和|跟|及|还有|与|以及|还有把|跟着|的|、|里|再把|把|中|都|一起|同时)*")
SPLIT = re.compile(r"[,;。!]|、(?=开|关|打|把|拉|将)|然后|接着|同时(?=开|关|打|把|拉|将|调|设)|并且|(?:以及|并|再|又|和)(?=开|关|打|把|拉|将|调|设)")
SETTING = re.compile(r"(?:把它|将它|它|温度|湿度|亮度|开合度)?(?:调|设置|设为|改到|升高|降低|开到|降到|升到|\d)")
VERB = r"(?:打开|开启|关闭|关掉|开|关|拉开|拉上)"
SPECIAL = {"床头灯":"master","台灯":"study","落地灯":"living"}


@dataclass
class Clause:
    text: str
    room: str
    keys: list
    explicit: bool


def key_for(room, kind):
    if kind not in BY_ROOM[room]:
        raise Invalid(f"{ROOMS[room]}没有接入{TYPES[kind][0]}，请核对设备。")
    return BY_ROOM[room][kind]


def room_list(text):
    return list(dict.fromkeys(ROOM_NAMES[m[0]] for m in ROOM_RE.finditer(text)))


def _resolve(chunk, current, previous):
    exclude = EXCLUDE.search(chunk)
    if exclude:
        excluded = ROOM_NAMES[exclude[1]]
        chunk = EXCLUDE.sub("",chunk)
    else:
        excluded = None
    rooms = room_list(chunk)
    matches = list(DEV_RE.finditer(chunk))
    explicit = bool(rooms or excluded or ALL.search(chunk))
    shared = bool(GROUP.search(chunk) or excluded or ALL.search(chunk) or re.search(r"灯(?:具|光)?全(?:部)?(?:开|关)",chunk))
    if excluded and rooms:
        raise Invalid("排除房间与指定房间不能混用。")
    all_devices = bool(re.search(r"设备|电器|家电", chunk))
    if not matches and re.fullmatch(r"(?:把)?(?:设备|电器)?全(?:部)?(?:关掉|关|关闭|开|打开|开启)(?:了|吧)?",ROOM_RE.sub("",chunk)):
        all_devices = True
    if not matches and (all_devices or "状态" in chunk or (rooms and re.search("全关|全部关|都关",chunk))):
        scope = rooms or (list(ROOMS) if shared else [current])
        keys = [k for r in scope if r != excluded for k in BY_ROOM[r].values()]
    elif shared and matches:
        if len(matches)!=1:
            raise Invalid("全屋指令请一次指定一种设备。")
        name = matches[0][0]
        kinds = ("light","lamp") if name in ("灯","灯具","灯光","电灯") else (ALIASES[name],)
        scope = rooms or list(ROOMS)
        if name in SPECIAL:
            scope = [r for r in scope if r==SPECIAL[name]]
        keys = [k for r in scope if r != excluded for t,k in BY_ROOM[r].items() if t in kinds]
        if not keys:
            raise Invalid("指定范围内没有匹配的设备。")
        if rooms and not set(rooms).issubset({ROOM_OF[k] for k in keys}):
            raise Invalid("部分房间没有接入指定设备，未执行。")
    elif excluded:
        raise Invalid("请明确要排除房间后控制的设备。")
    elif not matches:
        plain = ROOM_RE.sub("", chunk).lstrip("的把将")
        if previous and len(previous.keys)==1 and SETTING.match(plain):
            kind = KIND[previous.keys[0]]
            keys = [key_for(r,kind) for r in (rooms or [previous.room])]
        else:
            keys = []
    else:
        keys, start, scope = [], 0, [current]
        for m in matches:
            gap = chunk[start:m.start()]
            mentioned = room_list(gap)
            if start and not JOIN.fullmatch(ROOM_RE.sub("",gap)):
                raise Invalid("请用逗号分隔不同的设备动作。")
            if mentioned:
                scope = mentioned
            if m[0] in SPECIAL:
                special = SPECIAL[m[0]]
                if rooms and scope != [special]:
                    raise Invalid(f"{m[0]}只在{ROOMS[special]}接入。")
                scope = [special]
            for r in scope:
                keys.append(key_for(r, ALIASES[m[0]]))
            start = m.end()
        if ROOM_RE.search(chunk[start:]):
            raise Invalid("请将房间名放在对应设备前。")
    room = rooms[-1] if rooms else (ROOM_OF[keys[-1]] if keys and not shared else current)
    return Clause(chunk,room,list(dict.fromkeys(keys)),explicit)


def resolve(text, room):
    if type(room) is not str or room not in ROOMS:
        raise Invalid("请选择已接入的房间。")
    if UNKNOWN.search(text) or re.search(r"\d楼|\d号房|客餐厅|走道|门口|储藏间|茶室|健身房|花房|影音房|游戏房|阁楼|地下车库|儿童卧室|老人房",text):
        raise Invalid("该房间尚未接入，请选择家庭列表中的房间。")
    text = re.sub(r"除了("+ROOM_RE.pattern+r")(?=,|的|全部|所有)", r"除\1以外",text)
    # 允许单个明确排除范围，其余否定形式仍交给入口约束拒绝。
    if len(EXCLUDE.findall(text))>1 or "除" in EXCLUDE.sub("",text):
        raise Invalid("仅支持排除一个明确的房间。")
    text = EXCLUDE.sub(lambda m:"除"+m[1]+"以外",text)
    # “客厅和主卧空调分别调到26度和24度”按出现顺序一一对应。
    pair = re.fullmatch(r"(?:请|帮我|麻烦)?(?:把|将)?("+ROOM_RE.pattern+r")(?:和|与|、)("+ROOM_RE.pattern+r")的?("+DEV_RE.pattern+r")分别(?:调到|设置为|调为|设为)?(\d+)(度|%|℃)?(?:和|与|、|,)(\d+)(度|%|℃)?",text)
    if pair:
        a,b,device,x,ux,y,uy = pair.groups()
        text = f"{a}{device}调到{x}{ux or uy or ''}，{b}{device}调到{y}{uy or ux or ''}".replace("，",",")
    elif "分别" in text:
        raise Invalid("请按房间分别说明目标设备和数值。")
    next_action = re.compile(VERB+r"(?:(?:"+ROOM_RE.pattern+r")的?)?(?:"+DEV_RE.pattern+r")")
    text = DEV_RE.sub(lambda m:m[0]+("," if next_action.match(text,m.end()) else ""),text)
    chunks = []
    for part in filter(None,SPLIT.split(text)):
        if (chunks and SETTING.match(part) and not ROOM_RE.search(part) and not DEV_RE.search(part)
                and len(DEV_RE.findall(chunks[-1]))==1 and not re.search(r"\d",chunks[-1])):
            chunks[-1] += part
        else:
            chunks.append(part)
    if not 1<=len(chunks)<=10:
        raise Invalid("请一次提交 1 至 10 个分句。")
    parts = []
    for chunk in chunks:
        clause = _resolve(chunk, room, parts[-1] if parts else None)
        parts.append(clause)
        room = clause.room
    return parts
