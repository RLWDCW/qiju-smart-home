"""指令规范化、中文数值转换与设备别名。"""
import re
import unicodedata
from pathlib import Path

from .catalog import TYPES

ROOT = Path(__file__).resolve().parent.parent
ALIASES = {alias: k for k, v in TYPES.items() for alias in v[-1].split("|")}
DEV_RE = re.compile("|".join(sorted(ALIASES, key=len, reverse=True)))
NUMBER = re.compile("[零〇一二两三四五六七八九十百]+")


def cn_number(m):
    text = m[0]
    nums = dict(zip("零〇一二两三四五六七八九", "001223456789"))
    if text in ("一百", "百"):
        return "100"
    if "百" in text or text.count("十") > 1:
        return text
    if "十" in text:
        a, b = text.split("十")
        return nums.get(a, "1") + nums.get(b, "0")
    return "".join(nums[c] for c in text)


def normalize(text):
    t = re.sub(r"\s+", "", unicodedata.normalize("NFKC", text).lower())
    t = re.sub(r"百分之([零〇一二两三四五六七八九十百\d]+)", r"\1%", t)
    t = re.sub(r"(?<![一二两三四五六七八九十百])一(?=下|会|半|点|些|起|个|键|部|边|本|盏|觉|场|直|切|首|家|块|刻)", "壹", t)
    t = NUMBER.sub(cn_number, t).replace("壹", "一")
    # “三成”是 30%，避免误读成亮度 3%。保留“调成”一类动词。
    t = re.sub(r"(?<!\d)(10|\d)成(半)?", lambda m: str(int(m[1])*10 + (5 if m[2] else 0)) + "%", t)
    return t.strip("。!?！？~，,.")
