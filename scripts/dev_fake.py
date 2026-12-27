"""Run YUNO on port 8010 against the scripted stand-in model, with throwaway data. For UI work only."""

import os
import sys
import tempfile
import threading
from pathlib import Path

import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tests.fake_ollama import create_app

os.environ |= {
    "YUNO_DATA_DIR": os.getenv("YUNO_DEV_DATA", tempfile.mkdtemp(prefix="yuno-dev-")),
    "YUNO_OLLAMA_BASE_URL": "http://127.0.0.1:11999",
    "YUNO_OLLAMA_MODEL": "fake",
}
os.environ.pop("OPENROUTER_API_KEY", None)

model = uvicorn.Server(
    uvicorn.Config(create_app(0.08), host="127.0.0.1", port=11999, log_level="warning")
)
threading.Thread(target=model.run, daemon=True).start()
uvicorn.run("yuno.api:app", host="127.0.0.1", port=8010, log_level="warning")
