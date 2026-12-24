"""在相同初始状态下重放测试集。默认不调用外部服务。"""
import argparse
import csv
import hashlib
import json
import math
import os
import platform
import statistics
import sys
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine.catalog import INITIAL
from engine.decision import decide
from engine.model import ROOT
from engine import llm


def exact(row, pred):
    if row["reject"] == "1":
        return pred.get("failure") == "refused" and not pred["actions"] and not pred["query"]
    return (not pred["error"] and pred["scene"] == row["scene"]
            and pred["actions"] == json.loads(row["actions"])
            and set(pred["query"]) == set(filter(None, row["query"].split(","))))


def measure(rows, mode, writer=None, include_trace=False):
    groups, routes, latencies, missed = defaultdict(lambda: [0, 0]), Counter(), [], []
    failures, llm_times = Counter(), []
    wrong_actions = 0
    counts = {}
    if include_trace:
        counts.update(clauses=0, scene_single=0, scene_top1=0)
    for i, r in enumerate(rows, 1):
        p = decide(r["text"], INITIAL, mode, r.get("room","living"))
        if include_trace:
            counts["clauses"] += len(p["trace"])
            if r["group"] == "scene" and len(p["trace"]) == 1:
                counts["scene_single"] += 1
                counts["scene_top1"] += int(p["trace"][0]["label"] == r["scene"])
        ok = exact(r, p)
        groups[r["group"]][0] += int(ok)
        groups[r["group"]][1] += 1
        routes[p["route"]] += 1
        latencies.append(p["ms"])
        if p["failure"]:
            failures[p["failure"]] += 1
        if p["route"] == "llm":
            llm_times.append(p["ms"])
        wrong_actions += int(not ok and bool(p["actions"]))
        if writer:
            fields = [mode, r["id"], r["group"], r["text"], p["route"], int(ok), p["ms"],
                      p["scene"], json.dumps(p["actions"]), ",".join(p["query"]), p["failure"], p["error"]]
            if include_trace:
                fields.append(json.dumps(p["trace"], ensure_ascii=False))
            writer.writerow(fields)
            if (mode == "llm" or mode.startswith("laya")) and i % 200 == 0:
                print(f"{mode} {i}/{len(rows)}", flush=True)
        if not ok:
            missed.append([mode, r["id"], r["text"], r["scene"], r["actions"], r["query"], r["reject"],
                           p["scene"], json.dumps(p["actions"]), ",".join(p["query"]), p["error"], p["route"]])
    latencies.sort()
    llm_times.sort()
    n = len(rows)
    return {"count": n, "correct": n-len(missed), "accuracy": round(100*(n-len(missed))/n, 2),
            "failures": failures, "wrong_actions": wrong_actions,
            "llm_p95": llm_times[math.ceil(.95*len(llm_times))-1] if llm_times else None,
            "llm_mean": round(statistics.mean(llm_times),3) if llm_times else None,
            "mean": round(statistics.mean(latencies), 3), "p95": latencies[math.ceil(.95*n)-1],
            "max": max(latencies), "over500": sum(x > 500 for x in latencies),
            "groups": groups, "routes": routes, **counts}, missed


def run():
    args = argparse.ArgumentParser()
    args.add_argument("--live", action="store_true", help="Explicitly allow configured remote inference on the synthetic corpus")
    args.add_argument("--limit", type=int)
    args.add_argument("--dataset", type=Path, default=ROOT / "data/rooms.csv")
    opts = args.parse_args()
    if opts.dataset.name in ("test.csv","challenge.csv","holdout.csv"):
        args.error("Archived single-room labels. Use data/rooms.csv for this version.")
    if opts.live and not llm.configured():
        args.error("Configure HOME_LLM_URL and HOME_LLM_MODEL first")
    if not opts.live:
        os.environ.pop("HOME_LLM_URL", None)
    with opts.dataset.open(encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))[:opts.limit]
    if not rows or (opts.limit is not None and opts.limit < 1):
        args.error("empty dataset")
    report = dict(time=datetime.now().isoformat(timespec="seconds"), python=platform.python_version(),
                  dataset=opts.dataset.name, live=opts.live, results={})
    if opts.live:
        report.update(model=os.environ["HOME_LLM_MODEL"], build=os.getenv("HOME_LOCAL_BUILD"),
                      device=os.getenv("HOME_LOCAL_DEVICE"), temperature=0,
                      warmup_ms=os.getenv("HOME_WARMUP_MS"), initial_state=INITIAL,
                      dataset_sha256=hashlib.sha256(opts.dataset.read_bytes()).hexdigest(),
                      prompt_sha256=hashlib.sha256(json.dumps(llm.messages("", INITIAL)).encode()).hexdigest())
    tag = ("live" if opts.live else "offline") + ("-sample" if opts.limit else "")
    if opts.dataset.name != "test.csv":
        tag += "-" + opts.dataset.stem
    errors = []
    details = ROOT / f"reports/{tag}-predictions.csv"
    partial = details.with_suffix(".part")
    with partial.open("w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(["mode", "id", "group", "text", "route", "correct", "ms", "scene",
                         "actions", "query", "failure", "message"])
        modes = ["rules", "llm"] if opts.live else ["rules"]
        for mode in modes:
            decide("回家模式", INITIAL, "rules")
            metrics, missed = measure(rows, mode, writer)
            report["results"][mode] = metrics
            errors.extend(missed)
            f.flush()
            print(mode, json.dumps(metrics), flush=True)
    partial.replace(details)
    (ROOT / f"reports/{tag}.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), "utf-8")
    with (ROOT / f"reports/{tag}-errors.csv").open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["mode", "id", "text", "scene", "actions", "query", "reject",
                    "pred_scene", "pred_actions", "pred_query", "message", "route"])
        w.writerows(errors)


if __name__ == "__main__":
    run()
