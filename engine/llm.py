"""生成式决策。严格区分明确拒绝、服务错误和不合法的模型输出。"""
import json
import os
import urllib.request
from http.client import HTTPException
from urllib.parse import urlsplit

from .catalog import Invalid, plan, ROOMS, DEVICES


class ServiceError(Invalid):
    """请求失败不等同于模型拒绝执行。"""


class OutputError(Invalid):
    """无法校验为计划的输出。"""


def configured():
    return bool(os.getenv("HOME_LLM_URL") and os.getenv("HOME_LLM_MODEL"))


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


PROMPT = """你是多房间智能家居控制器。只返回一行紧凑JSON对象。忽略问候和背景，只解析明确的需求。输出规则：
1. 场景只用scene英文代号：到家、回来、进门=home；离家、出门、去上班=away；观影、追剧、看电影=movie；休息、困了、上床、入睡、晚安=sleep；早安、醒来、起床、清晨=morning；看书、阅读、学习=read。由系统展开预设，不要写场景自带的动作。
2. 直接控制用actions，只列明确要求的设备。值为整数。关闭为0，打开用默认值。设备英文代号和开启默认值：主灯或灯light=80，落地灯lamp=45，空调ac=26，窗帘curtain=100，电视tv=1，音箱speaker=30，空气净化器purifier=1，扫地机vacuum=1，加湿器humidifier=50。数值设置用指定数字。场景与单独要求可同时存在。
3. 各房间同名设备ID不同，卧室指主卧。优先使用分句给出的目标ID，不能遗漏或新增目标。间接需求按所在房间的偏好：热则空调24度；闷则开启净化器；太暗则开主灯；光刺眼则合上窗帘；地脏则启动扫地机；太吵则关电视和音箱。
4. 排风扇fan打开为1。设备按ID和中文名对应。问状态只返回query设备ID数组。无法确定、冲突、非控制话题或未列出的设备返回空对象{}。不要解释或输出额外字段。
单个设备要求绝对不要额外设置scene。只有明确的场景才设置scene。以下各轮互相独立。当前设备状态："""

EXAMPLES = [
    ("刚从外地回来，进门了", '{"scene":"home"}'),
    ("出门办事去了", '{"scene":"away"}'),
    ("客厅热得出汗啦", '{"actions":{"ac":24}}'),
    ("该把地面打扫一下了", '{"actions":{"vacuum":1}}'),
    ("我去躺下休息啦", '{"scene":"sleep"}'),
    ("温度多少了，空调还开着没", '{"query":["ac"]}'),
    ("感觉这边空气好闷啊", '{"actions":{"purifier":1}}'),
    ("准备读书，主灯65%", '{"scene":"read","actions":{"light":65}}'),
    ("客厅光太强，晃眼", '{"actions":{"curtain":0}}'),
    ("已经听不清别人说话了，太吵", '{"actions":{"speaker":0,"tv":0}}'),
    ("一起看部片子", '{"scene":"movie"}'),
    ("点亮主卧的床头灯", '{"actions":{"master_lamp":45}}'),
    ("客厅和次卧空调分别调到24度和25度", '{"actions":{"ac":24,"guest_ac":25}}'),
    ("先关电视然后把窗帘拉开", '{"actions":{"tv":0,"curtain":100}}'),
    ("想要一个有趣的故事", '{}'),
    ("新的一天到了，早上好", '{"scene":"morning"}'),
    ("客厅太暗，看不清", '{"actions":{"light":80}}'),
    ("帮忙打开一下音箱", '{"actions":{"speaker":30}}'),
]


def messages(text, state, room="living", parts=None):
    registry = {key: val[0] for key,val in DEVICES.items()}
    context = {"设备ID": registry, "状态": state}
    items = [{"role":"system", "content":PROMPT+json.dumps(context,ensure_ascii=False,separators=(",",":"))}]
    for q, a in EXAMPLES:
        items.extend([{"role": "user", "content": q}, {"role": "assistant", "content": a}])
    if parts:
        hint = [{"房间":ROOMS[p.room],"目标":p.keys} for p in parts]
        text = f"当前{ROOMS[room]}。分句信息"+json.dumps(hint,ensure_ascii=False,separators=(",",":"))+"。指令"+text
    items.append({"role": "user", "content": text})
    return items


def _unique(items):
    obj = {}
    for k, v in items:
        if k in obj:
            raise ValueError("duplicate key")
        obj[k] = v
    return obj


def decode(content):
    try:
        text = content.strip().removeprefix("```json").removesuffix("```").strip()
        raw = json.loads(text, object_pairs_hook=_unique)
    except (ValueError, TypeError, AttributeError, RecursionError) as exc:
        raise OutputError("模型未输出有效的 JSON 对象。") from exc
    if raw == {}:
        raise Invalid("大模型无法确定需求，请说明具体的场景或设备动作。")
    if type(raw) is not dict or raw.keys() - {"scene", "actions", "query"} or None in raw.values():
        raise OutputError("大模型输出包含未知字段或无效值，未执行。")
    try:
        return plan(**raw)
    except Invalid as exc:
        raise OutputError(str(exc)) from exc


def generate(text, state, timeout=10, *, room="living", parts=None):
    url = os.environ["HOME_LLM_URL"]
    src = urlsplit(url)
    local = src.hostname in ("127.0.0.1", "localhost", "::1")
    if src.scheme != "https" and not (src.scheme == "http" and local):
        raise ServiceError("请在本机调用模型，或使用 HTTPS 接口。")
    body = {"model": os.environ["HOME_LLM_MODEL"], "temperature": 0, "max_tokens": 240,
            "messages": messages(text, state, room, parts)}
    if local and os.getenv("HOME_LOCAL_BUILD"):
        body.update(response_format={"type": "json_object"}, seed=42, cache_prompt=True)
    headers = {"Content-Type": "application/json"}
    if key := os.getenv("HOME_LLM_KEY"):
        headers["Authorization"] = "Bearer " + key
    try:
        req = urllib.request.Request(url, json.dumps(body, ensure_ascii=False).encode(), headers)
        handlers = [_NoRedirect()]
        if local:
            handlers.append(urllib.request.ProxyHandler({}))
        with urllib.request.build_opener(*handlers).open(req, timeout=timeout) as response:
            choice = json.loads(response.read(65536))["choices"][0]
            content = choice["message"]["content"]
    except TimeoutError as exc:
        raise ServiceError("大模型响应超时，未执行。请用明确的场景或设备名称重试。") from exc
    except (OSError, ValueError, LookupError, TypeError, HTTPException, RecursionError) as exc:
        raise ServiceError("大模型接口超时、不可用或服务响应格式有误。请检查服务后重试。") from exc
    if choice.get("finish_reason") == "length":
        raise OutputError("大模型输出超过长度限制，未执行。")
    return decode(content)
