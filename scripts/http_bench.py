"""本地 HTTP 串行回放，独立临时库。实验结束后不保留状态。"""
import csv
import json
import math
import os
import statistics
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
from collections import Counter
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from engine.model import ROOT
from server import Handler, create_server
from scripts.evaluate import exact


def replay(with_laya=False):
    if not with_laya:
        os.environ.pop("HOME_LLM_URL", None)
    elif not os.environ.get("HOME_LOCAL_BUILD") or not os.environ.get("HOME_LLM_URL","").startswith("http://127.0.0.1:"):
        raise RuntimeError("本机模型未启动。")
    mode = "laya_policy" if with_laya else "rules"
    with (ROOT / "data/rooms.csv").open(encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
    durations, correct, version = [], 0, 0
    routes, details = Counter(), []
    with tempfile.TemporaryDirectory() as d, create_server(0, Path(d) / "bench.db") as server:
        url = f"http://127.0.0.1:{server.server_port}/api/command"
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        try:
            with patch.object(Handler, "log_message", lambda *args: None):
                for r in rows:
                    if version and version % 500 == 0:
                        print("HTTP", mode, version, "/", len(rows), flush=True)
                    start = time.perf_counter_ns()
                    request = urllib.request.Request(url, json.dumps({"version": version, "text": r["text"],
                                                     "mode": mode, "room": r["room"]}).encode(), {"Content-Type": "application/json"})
                    with opener.open(request, timeout=5) as response:
                        snap = json.load(response)
                    durations.append((time.perf_counter_ns()-start)/1e6)
                    version = snap["version"]
                    event = snap["last"]
                    ok = int(exact(r, event))
                    correct += ok
                    routes[event["route"]] += 1
                    details.append([r["id"], r["text"], event["route"], ok, round(durations[-1],3),
                                    event["ms"], event.get("failure",""), json.dumps(event["actions"])])
        finally:
            server.shutdown()
            t.join()
    durations.sort()
    n = len(rows)
    report = dict(count=n, correct=correct, accuracy=round(100*correct/n, 2), routes=routes, mode=mode,
                  mean_ms=round(statistics.mean(durations), 3), p95_ms=round(durations[math.ceil(n*.95)-1], 3),
                  max_ms=round(max(durations), 3), over500=sum(t > 500 for t in durations))
    print(report)
    name = "http-rooms-laya" if with_laya else "http-rooms"
    (ROOT / f"reports/{name}.json").write_text(json.dumps(report, indent=2), "utf-8")
    with (ROOT / f"reports/{name}-timings.csv").open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["id", "text", "route", "correct", "http_ms", "decision_ms", "failure", "actions"])
        w.writerows(details)


if __name__ == "__main__":
    replay()
