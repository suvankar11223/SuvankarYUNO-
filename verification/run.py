"""Run every TLC configuration in this folder and compare the result with what is expected.

`X.cfg` must pass. `X.bug-*.cfg` plants a defect and `X.reach-*.cfg` states something false;
both must fail with an invariant violation. Usage: python verification/run.py [path/to/tla2tools.jar]
"""

import os
import re
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).parent
JAR = Path(
    sys.argv[1]
    if len(sys.argv) > 1
    else os.getenv("TLA2TOOLS", Path.home() / ".claude/tools/tla/1.7.4/tla2tools.jar")
)


def check(config: Path) -> tuple[bool, str]:
    module = config.name.split(".")[0]
    started = time.monotonic()
    with tempfile.TemporaryDirectory() as meta:
        run = subprocess.run(
            ["java", f"-Djava.io.tmpdir={meta}", "-XX:+UseParallelGC", "-Xmx512m", "-cp", str(JAR), "tlc2.TLC", "-workers", "2",  # noqa: E501
             "-coverage", "1", "-metadir", meta, "-config", config.name, f"{module}.tla"],
            cwd=HERE, capture_output=True, text=True, timeout=300,
        )  # fmt: skip
    seconds = time.monotonic() - started
    violated = re.search(r"Invariant (\w+) is violated", run.stdout)
    states = re.findall(r"(\d+) states generated, (\d+) distinct states found, (\d+) states left", run.stdout)
    depth = re.search(r"depth of the complete state graph search is (\d+)", run.stdout)
    if ".bug-" in config.name or ".reach-" in config.name:
        ok = run.returncode == 12 and violated is not None
        detail = f"violates {violated[1]}" if violated else "NOT CAUGHT"
    else:
        actions = re.findall(r"<(\w+) line [^>]*>: \d+:(\d+)", run.stdout)
        never = {name for name, taken in actions if taken == "0"}
        complete = states and states[-1][2] == "0"
        ok = bool(
            run.returncode == 0
            and "No error has been found" in run.stdout
            and actions
            and complete
            and not never
        )
        detail = f"{'holds' if ok else 'FAILED'}, states {states[-1] if states else '?'}"
        detail += f", depth {depth[1] if depth else '?'}"
        if never:
            detail += f", never taken: {sorted(never)}"
    if not ok:
        detail += "\n" + "\n".join(run.stdout.splitlines()[-60:]) + run.stderr
    return ok, f"{'ok  ' if ok else 'FAIL'} {config.name:38} {seconds:5.1f}s  {detail}"


if __name__ == "__main__":
    if not JAR.exists():
        raise SystemExit(f"tla2tools.jar not found at {JAR}")
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(check, sorted(HERE.glob("*.cfg"))))
    print("\n".join(line for _, line in results))
    raise SystemExit(0 if all(ok for ok, _ in results) else 1)
