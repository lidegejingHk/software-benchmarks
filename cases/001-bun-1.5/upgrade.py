#!/usr/bin/env python3
"""Bun 1.4.5 -> 1.5.0. No package installs, no network, only an ephemeral loopback bind."""
import argparse
import datetime
import json
import os
from pathlib import Path
import platform
import shutil
from statistics import median
import subprocess
import tempfile
import time

HERE = Path(__file__).resolve().parent
VERSIONS = ("1.4.5", "1.5.0")
MODES = {
    "old-jit": ("1.4.5", "build --compile"),
    "jit": ("1.5.0", "build --compile"),
    "jit-trim": ("1.5.0", "build --compile --trim"),
    "aot": ("1.5.0", "compile"),
    "aot-trim": ("1.5.0", "compile --trim"),
}
CASES = ["server", "check-dist"]
RUNS = list(MODES) + ["source"]
MISSING = "assets/cart.css"
VALID = {"checked": 202, "missing": []}
INVALID = {"checked": 202, "missing": [MISSING]}
BUILD_N, RUN_N = 5, 30


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def rotations(names, count):
    for i in range(count):
        n = i % len(names)
        order = names[n:] + names[:n]
        yield order if (i // len(names)) % 2 == 0 else order[::-1]


def make_dist(root):
    dist = root / "dist"
    (dist / ".vite").mkdir(parents=True)
    (dist / "assets").mkdir()
    manifest = {}
    pages = ["main", "cart"] + [f"page{i:02}" for i in range(99)]
    for name in pages:
        js = f"assets/{name}.js"
        css = f"assets/{name}.css"
        row = {"file": js, "css": [css]}
        if name == "main":
            row["isEntry"] = True
            row["dynamicImports"] = [f"src/{p}.ts" for p in pages[1:]]
        else:
            row["isDynamicEntry"] = True
        manifest[f"src/{name}.ts"] = row
        (dist / js).write_text("export default 1;\n", encoding="utf8")
        if css != MISSING:
            (dist / css).write_text("body{}\n", encoding="utf8")
    (dist / ".vite" / "manifest.json").write_text(json.dumps(manifest), encoding="utf8")
    return dist / MISSING


def run(bins, root):
    # No inherited NODE_ENV, BUN_OPTIONS, project files or user config.
    env = dict(PATH="/usr/bin:/bin:/usr/sbin:/sbin", HOME=str(root), TMPDIR=str(root),
               BUN_INSTALL=str(root / "cache"), BUN_INSTALL_CACHE_DIR=str(root / "cache"),
               BUN_RUNTIME_TRANSPILER_CACHE_PATH=str(root / "transpiler"),
               NO_COLOR="1", LC_ALL="C")
    def invoke(cmd, expected=0, production=True):
        proc_env = dict(env)
        if production:
            proc_env["NODE_ENV"] = "production"
        start = time.perf_counter_ns()
        p = subprocess.run(cmd, cwd=root, env=proc_env, capture_output=True, timeout=60)
        ms = (time.perf_counter_ns() - start) / 1e6
        stdout = p.stdout.decode().strip()
        stderr = p.stderr.decode(errors="replace").strip()
        if expected is not None and p.returncode != expected:
            raise RuntimeError(f"{cmd}: {p.returncode}, {stdout} {stderr}")
        return ms, p.returncode, stdout, stderr

    revisions = {v: invoke([bins[v], "--revision"])[2] for v in VERSIONS}
    require(all(revisions[v].split("+")[0] == v for v in VERSIONS), "Bun version mismatch")
    meta = dict(date=datetime.date.today().isoformat(), system=platform.system(),
                release=platform.mac_ver()[0] or platform.release(), arch=platform.machine(),
                python=platform.python_version(), bun=revisions)
    if platform.system() == "Darwin":
        meta["cpu"] = invoke(["sysctl", "-n", "machdep.cpu.brand_string"])[2]
        meta["memory_gib"] = int(invoke(["sysctl", "-n", "hw.memsize"])[2]) / 2**30
    for case in CASES:
        shutil.copyfile(HERE / f"{case}.ts", root / f"{case}.ts")
    missing = make_dist(root)
    builds = []
    for case in CASES:
        for i, order in enumerate(rotations(list(MODES), BUILD_N)):
            for mode in order:
                version, flags = MODES[mode]
                target = f"./{case}-{mode}"
                cmd = [bins[version], *flags.split(), f"./{case}.ts", "--outfile", target]
                ms = invoke(cmd)[0]
                builds.append(dict(case=case, mode=mode, round=i+1, version=version,
                                   command=" ".join(["bun", *cmd[1:]]),
                                   ms=ms, size=(root / target).stat().st_size))
    def audit(mode, bad):
        args = [bins["1.5.0"], "run", "./check-dist.ts"] if mode == "source" else [f"./check-dist-{mode}"]
        ms, code, out, _ = invoke([*args, "dist"], expected=int(bad))
        value = json.loads(out)
        require(value == (INVALID if bad else VALID), f"Unexpected output {mode} {value}")
        return dict(mode=mode, ms=ms, code=code, result=value)

    # First run is a negative functional test, never part of the timings below.
    faults = [audit(mode, True) for mode in RUNS]
    missing.write_text("body{}\n", encoding="utf8")
    runs = [dict(audit(mode, False), round=i+1)
            for i, order in enumerate(rotations(RUNS, RUN_N)) for mode in order]
    return dict(environment=meta, builds=builds, faults=faults, runs=runs,
                migration=migration(root, bins, invoke))


def migration(root, bins, invoke):
    def write(name, source):
        path = root / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(source + "\n", encoding="utf8")

    write("bad.ts", 'const retries: number = "3"; console.log(retries);')
    write("mode.ts", 'console.log(process.env.NODE_ENV);')
    write("pages/cart.ts", 'export default "cart";')
    write("pages/home.ts", 'export default "home";')
    write("glob.ts", 'console.log(Object.keys(import.meta.glob("./pages/*.ts")).sort().join(","));')
    write("sample.test.ts", 'import { test, expect } from "vitest";\n'
          'test("context", async ({ task }) => { expect(task.name).toBe("context"); '
          'await expect(Promise.resolve(42)).resolves.toBe(42); });')
    write("serve.ts", 'const s = Bun.serve({ hostname: "127.0.0.1", port: 0, '
          'fetch() { return new Response("ok"); } }); console.log(s.development); s.stop(true);')
    cases = {}

    def probe(v, args, expected, needle="", show=False):
        _, code, out, err = invoke([bins[v], *args.split()], expected=None, production=False)
        combined = out + "\n" + err
        require((code == expected if expected == 0 else code > 0) and needle in combined,
                f"{v} {args}: unexpected result {code} {combined[:1000]}")
        cases[v].append(dict(command=f"bun {args}", exit=code, evidence=out if show else needle))

    for v in VERSIONS:
        cases[v] = []
        probe(v, "build --compile ./bad.ts --outfile ./unchecked", 0)
        probe(v, "build ./mode.ts --outfile ./mode.js", 0)
        probe(v, "run ./mode.js", 0, "development" if v == "1.4.5" else "production", True)
        probe(v, "run ./serve.ts", 0, "true" if v == "1.4.5" else "false", True)
        if v == "1.4.5":
            probe(v, "run ./glob.ts", 1, "not a function")
            probe(v, "test ./sample.test.ts", 1, "task.name")
        else:
            probe(v, "compile ./bad.ts --outfile ./checked", 1, "TS2322")
            probe(v, "build --development ./mode.ts --outfile ./dev.js", 0)
            probe(v, "run ./dev.js", 0, "development", True)
            probe(v, "run ./glob.ts", 0, "./pages/cart.ts,./pages/home.ts", True)
            probe(v, "test ./sample.test.ts", 0, "1 pass")
    # Only now create a project. Keep scripts out of all previous command lookups.
    write("package.json", json.dumps({"scripts": {"lint": "echo PROJECT_LINT"}}))
    write("lint-probe.ts", "debugger;")
    write("tsconfig.json", json.dumps({"compilerOptions": {"strict": True, "target": "ESNext",
          "module": "ESNext", "skipLibCheck": True}, "files": ["clean.ts"]}))
    for v in VERSIONS:
        write("clean.ts", "export const num: number = 42;")
        probe(v, "lint", 0, "PROJECT_LINT", True)
        if v == "1.5.0":
            probe(v, "lint --no-script ./lint-probe.ts", 1, "no-debugger")
        probe(v, "check -i", 0)
        cache = root / "tsconfig.bun-check.tsbuildinfo"
        cases[v][-1]["cache_created"] = cache.is_file()
        if v == "1.5.0":
            require(cache.is_file(), "No incremental cache")
            probe(v, "check -i", 0)
            write("clean.ts", 'export const num: number = "3";')
            probe(v, "check -i", 1, "TS2322")
        if cache.exists():
            cache.unlink()
    return cases


def report(data):
    builds, runs, faults = (data[k] for k in ("builds", "runs", "faults"))
    print(json.dumps(data["environment"], ensure_ascii=False))
    require([(b["case"], b["round"], b["mode"]) for b in builds] ==
            [(c, i+1, m) for c in CASES for i, order in enumerate(rotations(list(MODES), BUILD_N))
             for m in order], "Build sequence")
    require([(r["round"], r["mode"]) for r in runs] ==
            [(i+1, m) for i, order in enumerate(rotations(RUNS, RUN_N)) for m in order], "Run sequence")
    require([r["mode"] for r in faults] == RUNS, "Missing negative tests")
    for rows, expected, code in [(runs, VALID, 0), (faults, INVALID, 1)]:
        require(all(r["code"] == code and r["ms"] > 0 and r["result"] == expected for r in rows),
                "Checker result mismatch")
    print("Build            mode           MiB     median ms     vs old size")
    for name in CASES:
        for m, (v, _) in MODES.items():
            group = [b for b in builds if b["case"] == name and b["mode"] == m]
            require(all(b["size"] > 0 and b["ms"] > 0 and b["version"] == v for b in group), "Build")
            size = median(b["size"] for b in group)
            if m == "old-jit":
                old = size
            print(f"{name:15} {m:10} {size/2**20:9.3f} {median(b['ms'] for b in group):11.2f}"
                  f" {size/old-1:14.1%}")
    print("Check 202 paths  median ms     sum ms   sum + 1 median build (estimate, ms)")
    for m in RUNS:
        times = [r["ms"] for r in runs if r["mode"] == m]
        build = [b["ms"] for b in builds if b["case"] == "check-dist" and b["mode"] == m]
        total = sum(times) + (median(build) if build else 0)
        print(f"{m:15} {median(times):9.3f} {sum(times):10.2f} {total:12.2f}")
    print("Negative test: all six found only assets/cart.css and exited 1.")
    for v in VERSIONS:
        for p in data["migration"][v]:
            extra = f"cache={p['cache_created']}" if "cache_created" in p else ""
            print(v, p["command"], "=>", p["exit"], p["evidence"], extra)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--read", type=Path, help="Summarize an existing JSON without Bun")
    group.add_argument("--out", type=Path, help="Measure and save to a new JSON")
    parser.add_argument("--old", help="Path to Bun 1.4.5")
    parser.add_argument("--new", default="bun", help="Path to Bun 1.5.0")
    args = parser.parse_args()
    if args.read:
        report(json.loads(args.read.read_text(encoding="utf8")))
        return
    if not args.old or not all(shutil.which(x) for x in (args.old, args.new)):
        parser.error("Provide executable --old and --new paths")
    if args.out.exists() or not args.out.parent.is_dir():
        parser.error("Choose a new JSON in an existing directory")
    bins = {v: str(Path(shutil.which(x)).resolve()) for v, x in zip(VERSIONS, (args.old, args.new))}
    with tempfile.TemporaryDirectory(prefix="bun-upgrade-") as tmp:
        data = run(bins, Path(tmp))
    report(data)
    with args.out.open("x", encoding="utf8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")


if __name__ == "__main__":
    main()
