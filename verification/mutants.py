"""Plant one defect at a time in a copy of the code and check that the tests notice.

These mirror the defects planted in the TLA+ models. Usage: python verification/mutants.py
"""

import os
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FILES = ["tests/test_store.py", "tests/test_regressions.py", "tests/test_store_product.py", "tests/test_orchestrator.py",  # noqa: E501
         "tests/test_privacy_outbound.py", "tests/test_properties.py", "tests/test_agent.py"]  # fmt: skip
MUTANTS = {
    "commit without the generation fence": (
        "store.py", "            _check_current(conn, ref)\n\n            inputs = {", "\n            inputs = {"),  # noqa: E501
    "delivery without the claim check": (
        "store.py", 'if row is None or row["claim_id"] != claim.id:', "if row is None:"),
    "older instruction may change a reminder": (
        "store.py", 'if user_seq < row["user_seq"]:', "if False:"),
    "older message may overwrite a fact": (
        "store.py", 'if latest and latest["user_seq"] >= user_seq:', "if False:"),
    "outdated view may change a reminder": (
        "store.py", 'if change.expected_revision != row["current_revision"]:', "if False:"),
    "recovery without a limit": (
        "store.py", 'if newest and newest["starts"] < MAX_STARTS:', "if newest:"),
    "derived data loses its private label": (
        "store.py", "private = context_private or bool(", "private = bool("),
    "older request may cancel a newer reply": (
        "orchestrator.py", "if current and current.revision >= ref.revision:", "if False:"),
    "stop cancels whatever is running": (
        "orchestrator.py", "if running and running.generation_id == generation_id:", "if running:"),
    "abandoned create still commits": (
        "agent.py", "self.notes.append(\"refused create: cancelled by a later message\")\n            return", "pass"),
    "forget request may save a fact": (
        "agent.py", "asked = requests(self.texts[index], MEMORY_CUES) and not requests(self.texts[index], (\"forget\",))",
        "asked = requests(self.texts[index], MEMORY_CUES)"),
}  # fmt: skip


def survives(name: str) -> tuple[str, str]:
    file, old, new = MUTANTS[name]
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        for part in ("yuno", "tests"):
            shutil.copytree(ROOT / part, Path(folder) / part, ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy(ROOT / "pyproject.toml", folder)
        target = Path(folder) / "yuno" / file
        source = target.read_text(encoding="utf-8")
        if source.count(old) != 1:
            return name, "STALE: the line to change was not found exactly once"
        target.write_text(source.replace(old, new), encoding="utf-8")
        run = subprocess.run(
            [sys.executable, "-m", "pytest", "-x", "-q", "-p", "no:cacheprovider", "--timeout=180", *FILES],
            cwd=folder, capture_output=True, text=True, env={**os.environ, "YUNO_EXAMPLES": "25"},
        )  # fmt: skip
    failed = [line for line in run.stdout.splitlines() if line.startswith("FAILED")]
    if run.returncode == 1 and failed:
        return name, "caught by " + failed[0].split(" - ")[0].split("::", 1)[-1]
    if run.returncode == 0:
        return name, "SURVIVED"
    return name, f"UNCLEAR (pytest exit {run.returncode}): {(run.stdout + run.stderr)[-400:]}"


if __name__ == "__main__":
    with ThreadPoolExecutor(3) as pool:
        results = list(pool.map(survives, MUTANTS))
    for name, result in results:
        print(f"{name:45} {result}")
    raise SystemExit(0 if all(result.startswith("caught") for _, result in results) else 1)
