# Running the tests

The commands use the `.venv` that `run.ps1` creates. Install the test tools into it first:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt playwright==1.66.1
.\.venv\Scripts\python.exe -m playwright install chromium
```

The client tests also need Node.js 22.

```powershell
# Full Python suite (unit, integration, concurrency, properties, restart, failure injection, security)
.\.venv\Scripts\python.exe -m pytest --ignore=tests/test_live_model.py --ignore=tests/test_e2e.py --ignore=tests/test_workspace.py --ignore=tests/test_visual.py --timeout=180 -q

# Browser E2E (desktop + mobile Chromium)
.\.venv\Scripts\python.exe -m pytest tests/test_e2e.py tests/test_workspace.py -q

# Contrast, target size and approved pictures (Windows; YUNO_UPDATE_VISUAL=1 saves new pictures)
.\.venv\Scripts\python.exe -m pytest tests/test_visual.py -q

# Load time, size, long conversations and leaks of the web client
.\.venv\Scripts\python.exe scripts/measure_client.py

# Frontend unit tests
node --test web/tests/*.mjs

# Static analysis
.\.venv\Scripts\python.exe -m ruff check yuno tests scripts
.\.venv\Scripts\python.exe -m pyright

# Mutation testing (11 planted defects)
.\.venv\Scripts\python.exe verification/mutants.py

# Offline 25-case engine evaluation
.\.venv\Scripts\python.exe scripts/evaluate.py

# Frozen 77-case live Ollama evaluation (requires running Ollama with qwen2.5:1.5b)
.\.venv\Scripts\python.exe scripts/evaluate.py --model qwen2.5:1.5b --split test
```

What each test proves is listed in the [verification matrix](engineering/verification-matrix.md).
