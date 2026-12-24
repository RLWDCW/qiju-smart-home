"""加载本机 Laya 和 Qwen。实验只计算计划，不写入演示数据库。"""
import argparse
import csv
import hashlib
import json
import os
import platform
import socket
import subprocess
import sys
import time
import urllib.request
import webbrowser
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from engine import laya_model, llm
from engine.catalog import INITIAL
from engine.decision import decide, THRESHOLD
from scripts.evaluate import measure
from scripts.local import inference


def benchmark(name, warmup):
    path = ROOT / "data" / name
    tag = "laya" + ("" if name == "test.csv" else "-" + path.stem)
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    report = dict(time=datetime.now().isoformat(timespec="seconds"), python=platform.python_version(),
                  dataset=name, dataset_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                  model=os.environ["HOME_LLM_MODEL"], build=os.environ["HOME_LOCAL_BUILD"],
                  device=os.environ["HOME_LOCAL_DEVICE"], temperature=0, initial_state=INITIAL,
                  prompt_sha256=hashlib.sha256(json.dumps(llm.messages("", INITIAL)).encode()).hexdigest(),
                  laya=laya_model.info(), questions=laya_model.QUESTIONS, threshold=THRESHOLD,
                  warmup_ms=warmup, results={})
    target = ROOT / "reports" / tag
    errors = []
    details = target.with_name(tag+"-predictions.csv")
    partial = details.with_suffix(".part")
    with partial.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(["mode", "id", "group", "text", "route", "correct", "ms", "scene",
                         "actions", "query", "failure", "message", "trace"])
        for mode in ("laya", "laya_policy"):
            print(name, mode, flush=True)
            metrics, missed = measure(rows, mode, writer, include_trace=True)
            if metrics["routes"].get("laya", 0) == 0:
                raise RuntimeError("未获得有效的 Laya 结果。")
            report["results"][mode] = metrics
            errors.extend(missed)
            print(mode, metrics["accuracy"], metrics["p95"], metrics["scene_top1"], metrics["failures"], flush=True)
            f.flush()
    partial.replace(details)
    with target.with_name(tag+"-errors.csv").open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(["mode", "id", "text", "scene", "actions", "query", "reject",
                         "pred_scene", "pred_actions", "pred_query", "message", "route"])
        writer.writerows(errors)
    target.with_suffix(".json").write_text(json.dumps(report, ensure_ascii=False, indent=2), "utf-8")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8767)
    parser.add_argument("--open", action="store_true")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--benchmark", action="store_true")
    group.add_argument("--full", action="store_true", help="Run all four multi-room baselines")
    group.add_argument("--http", action="store_true", help="Replay the Laya + Qwen HTTP benchmark")
    group.add_argument("--check", action="store_true")
    args = parser.parse_args()
    url = f"http://127.0.0.1:{args.port}/"
    if not (args.benchmark or args.full or args.http or args.check):
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", args.port)) == 0:
                try:
                    with urllib.request.urlopen(url+"api/state", timeout=2) as resp:
                        if json.load(resp).get("laya_model") and args.open:
                            webbrowser.open(url)
                            return
                except (OSError, ValueError, AttributeError):
                    pass
                raise SystemExit("Port busy. Choose another --port.")
    print(laya_model.load(), flush=True)
    warmup = {}
    sample = decide("回家模式", INITIAL, "laya")
    print("laya", sample, flush=True)
    if not sample["trace"]:
        raise RuntimeError(sample["error"])
    warmup["laya"] = sample["ms"]
    if args.check:
        for text in ["我出门上班啦", "准备睡觉了", "早安", "我想看书", "切到观影模式",
                     "把主灯调到65%", "打开电视", "关掉空调", "窗帘开着吗", "有些热", "别开电视"]:
            print(text, decide(text, INITIAL, "laya"), flush=True)
        return
    with inference("laya-benchmark.log" if args.benchmark or args.full or args.http else "laya-server.log"):
        # 首次启动 Vulkan 可能编译内核。只为预热延长等待，计分时仍走原决策时限。
        start = time.perf_counter()
        llm.generate("把主灯调到55%", INITIAL, timeout=90)
        warmup["llm"] = round((time.perf_counter()-start)*1000, 3)
        print("Warmup (ms)", warmup, flush=True)
        if args.http:
            from scripts.http_bench import replay
            replay(with_laya=True)
        elif args.benchmark or args.full:
            if args.full:
                os.environ["HOME_WARMUP_MS"] = str(warmup["llm"])
                subprocess.run([sys.executable, "-X", "utf8", "-u", "scripts/evaluate.py", "--live"], check=True,cwd=ROOT)
            benchmark("rooms.csv", warmup)
        else:
            from server import create_server
            with create_server(args.port, ROOT / "runtime/laya-house.sqlite3") as app:
                print(f"Laya + Qwen | {url} | Ctrl+C to stop", flush=True)
                if args.open:
                    webbrowser.open(url)
                app.serve_forever()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
