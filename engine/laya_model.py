"""可选的本地 Laya 多语言分类器。仅在专用入口显式加载权重。"""
import logging
import math
import os
import threading

from .llm import ServiceError

LABELS = {
    "回家": "home", "离家": "away", "观影": "movie", "睡眠": "sleep",
    "晨起": "morning", "阅读": "read", "打开": "on", "关闭": "off",
    "调节": "set", "查询": "query", "其他": "other",
}
QUESTIONS = {"intent": {
    "type": "choice", "instructions": "用户想做什么？",
    "criteria": dict.fromkeys(LABELS, ""),
}}
_agent = None
_lock = threading.Lock()
_info = {}


def info():
    return dict(_info)


def load():
    global _agent
    with _lock:
        if _agent is None:
            os.environ["HF_HUB_OFFLINE"] = "1"
            os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
            from importlib.metadata import version
            import torch
            from laya import Agent
            from scripts.setup_laya import FOLDER, REPO, REV
            if not (FOLDER / "model.safetensors").is_file():
                raise FileNotFoundError("请先运行 scripts/setup_laya.py 下载多语言权重。")
            device = "cuda" if torch.cuda.is_available() else "cpu"
            _agent = Agent(str(FOLDER), device=device, vegaml=False)
            _info.update(model=REPO, revision=REV, device=device,
                         hardware=torch.cuda.get_device_name() if device == "cuda" else "CPU",
                         versions={p: version(p) for p in ("laya", "torch", "transformers", "vegaml")})
    return info()


def classify(text):
    if _agent is None:
        raise ServiceError("当前服务未加载 Laya，请使用 Laya 启动入口。")
    try:
        with _lock:
            answer = _agent.predict(text, QUESTIONS, lang="zh")["answers"]["intent"]
        label = answer["choice"]
        score = float(answer["probabilities"][label])
        if label not in QUESTIONS["intent"]["criteria"] or not math.isfinite(score) or not 0 <= score <= 1:
            raise ValueError("Invalid Laya prediction")
        return LABELS[label], score
    except Exception as exc:
        logging.exception("Laya inference failed")
        raise ServiceError("Laya 推理失败，未执行指令。") from exc
