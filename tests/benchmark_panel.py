"""Synthetic panel benchmark. No live services, credentials or network required."""
import argparse
import json
import statistics
import sys
import time
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_stability import Stability, s


def measure(n, iterations):
    case = Stability()
    case.setUp()
    try:
        p = case.p
        names = {f"demo{i}": "fixture" for i in range(n)}
        case.cfg["auth"]["userpass"] = names
        case.path.write_text(s.dump_yaml(case.cfg), encoding="utf-8")
        traffic = {u: {"tx": 0, "rx": 0} for u in names}
        online = dict.fromkeys(names, 1)
        p.data["users_meta"] = {u: {"note": "sample", "quota_gb": 10} for u in names}
        p.save()
        times = {"monitor": [], "users_json": []}

        def reply(_ts, path):
            return traffic if path == "/traffic" else online

        with patch.object(s, "_stats_request", new=reply), \
             patch.object(s, "_invocation", new=lambda panel: "a"*32, create=True):
            for step in range(1, iterations + 6):
                for row in traffic.values():
                    row["tx"] += 100
                start = time.perf_counter_ns()
                s.monitor_once(p)
                middle = time.perf_counter_ns()
                body = json.dumps(s.public_users_meta(p), ensure_ascii=False)
                end = time.perf_counter_ns()
                if step > 5:
                    times["monitor"].append((middle - start) / 1e6)
                    times["users_json"].append((end - middle) / 1e6)
        users = json.loads(body)
        assert len(users) == n and all(m["used_bytes"] == step*100 for m in users.values())
        assert len(json.loads(p.file.read_text("utf-8"))["users_meta"]) == n
        for label, series in times.items():
            p95 = sorted(series)[(95 * len(series) - 1) // 100]
            print(n, label, f"median={statistics.median(series):.3f}ms p95={p95:.3f}ms", flush=True)
    finally:
        case.doCleanups()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iterations", type=int, default=50)
    args = parser.parse_args()
    if args.iterations < 1:
        parser.error("iterations must be positive")
    for size in (100, 500, 1000):
        measure(size, args.iterations)
