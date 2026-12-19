#!/usr/bin/env python3
"""Replay case 001 on macOS or summarize a saved JSON run on any OS."""
import argparse
import datetime
import itertools
import json
import os
import platform
import re
import select
import shutil
import socket
import subprocess as sp
import sys
import tempfile
import time
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parent
MIB = 1024 ** 2
BUILD = [
    "bun build --compile ./server.ts --outfile ./out-jit",
    "bun compile ./server.ts --outfile ./out-aot",
    "bun compile --trim ./server.ts --outfile ./out-aot-trim",
    "bun compile --no-compile-runtime ./server.ts --outfile ./out-aot-shared.aot",
    "bun compile ./server.ts --explain",
    "bun compile --trim ./cli.ts --outfile ./cli-aot",
    "bun build --target=node ./cli.ts --outfile ./cli.js",
]
BUILD_ORDER = [0, 1, 2, 3, 3, 2, 1, 0, 1, 0, 3, 2, 4, 5, 6]
CLI = ["node ./cli.js", "bun run ./cli.ts", "./cli-aot"]
HTTP_ORDER = [("JIT", "AOT"), ("AOT", "JIT"), ("JIT", "AOT")]
CHECK = "1369095228"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def timed(args, timeout=30):
    start = time.perf_counter_ns()
    p = sp.run(args, capture_output=True, timeout=timeout)
    ms = (time.perf_counter_ns() - start) / 1e6
    if p.returncode:
        raise RuntimeError(f"{args} failed ({p.returncode}): {p.stderr.decode(errors='replace')}")
    return ms, p.stdout.decode(), p.stderr.decode()


def environment():
    require(sys.platform == "darwin", "Full run needs macOS. Use --read to inspect saved results.")
    for exe in ("bun", "node", "clang", "/usr/bin/time"):
        require(shutil.which(exe), f"Missing {exe}. See README.md.")
    bun = timed(["bun", "--revision"])[1].strip()
    require(bun.split("+")[0] == "1.5.0", "Case 001 requires Bun 1.5.0 on PATH.")
    node = timed(["node", "--version"])[1].strip()
    if node != "v22.23.3":
        print(f"Node {node} differs from the reference v22.23.3.", file=sys.stderr)
    return {
        "date": datetime.date.today().isoformat(),
        "system": "macOS " + platform.mac_ver()[0],
        "arch": platform.machine(),
        "cpu": timed(["sysctl", "-n", "machdep.cpu.brand_string"])[1].strip(),
        "memory_gib": int(timed(["sysctl", "-n", "hw.memsize"])[1]) / (1024 ** 3),
        "python": platform.python_version(),
        "bun": bun, "node": node,
        "clang": timed(["clang", "--version"])[1].splitlines()[0],
    }


def build():
    rows, explain = [], ""
    for i in BUILD_ORDER:
        args = BUILD[i].split()
        ms, _, err = timed(args, 120)
        if i == 4:
            explain = err.replace(str(Path.cwd()), ".").strip()
        output = Path("server" if i == 4 else args[-1])
        rows.append(dict(cmd=BUILD[i], ms=ms, code=0, size=output.stat().st_size))
    return rows, explain


def cli():
    rows = [dict(cmd=c, ms=[], bytes=[], check=int(CHECK)) for c in CLI]
    orders = itertools.cycle(itertools.permutations(range(3)))
    for order in itertools.islice(orders, 20):
        for i in order:
            ms, out, _ = timed(CLI[i].split())
            require(out.strip() == CHECK, f"Checksum mismatch: {CLI[i]}")
            rows[i]["ms"].append(ms)
    for order in ((1, 2), (2, 1), (1, 2)):
        for i in order:
            _, out, err = timed(["/usr/bin/time", "-l"] + CLI[i].split())
            match = re.search(r"(\d+)\s+peak memory footprint", err)
            require(out.strip() == CHECK and match, "Checksum or macOS time output mismatch")
            rows[i]["bytes"].append(int(match[1]))
    return rows


def http_one(mode, port):
    command = ["bun", "run", "./server.ts"] if mode == "JIT" else ["./out-aot-trim"]
    # The gate blocks before exec. The client signals it only after all threads are ready.
    with sp.Popen(["./load", "wait", *command], stdout=sp.PIPE,
                  env=dict(os.environ, PORT=str(port))) as server:
        try:
            require(select.select([server.stdout], [], [], 5)[0], "Start gate timed out")
            require(server.stdout.readline().strip() == f"READY {server.pid}".encode(),
                    "Unexpected start gate PID")
            _, stdout, _ = timed(["./load", str(port), str(server.pid)], 20)
            row = json.loads(stdout)
            require(server.poll() is None, "HTTP server exited early")
            row.pop("start_ns", None)
        finally:
            if server.poll() is None:
                server.terminate()
                try:
                    server.wait(timeout=2)
                except sp.TimeoutExpired:
                    server.kill()
                    server.wait()
    with socket.socket() as probe:
        probe.settimeout(0.5)
        require(probe.connect_ex(("127.0.0.1", port)) != 0, "Port still listening")
    return row


def http():
    timed(["clang", "-O3", "-Wall", "-Wextra", "-pthread", "load.c", "-o", "load"])
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    rows = []
    for index, pair in enumerate(HTTP_ORDER, 1):
        for mode in pair:
            print(f"Round {index}/3: {mode} on 127.0.0.1:{port}", flush=True)
            row = http_one(mode, port)
            rows.append(dict(row, mode=mode, round=index))
            time.sleep(0.5)
    return rows


def run():
    previous = Path.cwd()
    with tempfile.TemporaryDirectory(prefix="bun-bench-") as tmp:
        for name in ("cli.ts", "server.ts", "load.c"):
            shutil.copyfile(ROOT / name, Path(tmp) / name)
        try:
            os.chdir(tmp)
            cache = Path.cwd() / "cache"
            cache.mkdir()
            os.environ.update(TMPDIR=str(cache) + "/", BUN_INSTALL=str(cache),
                              BUN_INSTALL_CACHE_DIR=str(cache / "npm"),
                              BUN_RUNTIME_TRANSPILER_CACHE_PATH=str(cache / "transpile"))
            env = environment()
            print("Building and measuring CLI ...", flush=True)
            builds, explain = build()
            return dict(environment=env, builds=builds, explain=explain, cli=cli(), http=http())
        finally:
            os.chdir(previous)


def summary(data):
    rows, calls, web = data["builds"], data["cli"], data["http"]
    require([r["cmd"] for r in rows] == [BUILD[i] for i in BUILD_ORDER], "Build order")
    require(all(r["code"] == 0 and r["size"] > 0 and r["ms"] > 0 for r in rows), "Build failed")
    require([r["cmd"] for r in calls] == CLI, "Missing CLI")
    require(all(len(r["ms"]) == 20 and len(r["bytes"]) == (3 if i else 0)
                and str(r["check"]) == CHECK and min(r["ms"] + r["bytes"]) > 0
                for i, r in enumerate(calls)), "CLI samples")
    require([(r["round"], r["mode"]) for r in web] ==
            [(i, mode) for i, pair in enumerate(HTTP_ORDER, 1) for mode in pair], "HTTP order")
    require(all(r["cold"] > 0 and r["steady"] > 0 and r["slots"] == 64
                and 0 < r["first_ms"] < 1000 and not r["invalid"]
                and len(r["rss"]) == 50 and min(r["rss"]) > 0 for r in web), "HTTP samples")
    print(json.dumps(data["environment"], ensure_ascii=False))
    print("\nBuild                            median ms       MiB           bytes")
    for cmd in BUILD[:4] + BUILD[5:]:
        same = [r for r in rows if r["cmd"] == cmd]
        print(f"{cmd.split()[-1]:32} {median(r['ms'] for r in same):9.3f}"
              f" {median(r['size'] for r in same)/MIB:9.4f}"
              f" {median(r['size'] for r in same):15,.0f}")
    print("\nCLI                              median ms    peak MiB")
    for r in calls:
        mem = f"{median(r['bytes'])/MIB:.4f}" if r["bytes"] else "n/a"
        print(f"{r['cmd']:32} {median(r['ms']):9.3f} {mem:>11}")
    print("\nHTTP    first ms     cold QPS   steady QPS    RSS MiB    retries   failures")
    for mode in ("JIT", "AOT"):
        group = [r for r in web if r["mode"] == mode]
        print(f"{mode:5} {median(r['first_ms'] for r in group):10.3f}"
              f" {median(r['cold'] for r in group):12,d}"
              f" {median(r['steady']/10 for r in group):12,.1f}"
              f" {median(median(r['rss']) for r in group)/MIB:10.2f}"
              f" {sum(r['retries'] for r in group):10}"
              f" {sum(r['cold_fail']+r['steady_fail'] for r in group):10}")
    if any(r["cold_fail"] or r["steady_fail"] for r in web):
        print("WARNING: HTTP failures detected. Investigate before comparing performance.",
              file=sys.stderr)
    print(f"Validated responses: {sum(r['cold']+r['steady'] for r in web):,}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    choice = parser.add_mutually_exclusive_group()
    choice.add_argument("--read", type=Path, help="Check and summarize a saved JSON file")
    choice.add_argument("--out", type=Path, help="Save new samples to a new file")
    args = parser.parse_args()
    if args.out and (args.out.exists() or not args.out.parent.is_dir()):
        parser.error("Use a new file in an existing directory")
    data = json.loads(args.read.read_text(encoding="utf-8")) if args.read else run()
    summary(data)
    if args.out:
        with args.out.open("x", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2, ensure_ascii=False)
            handle.write("\n")


if __name__ == "__main__":
    main()
