"""
backend/storage.py
Best-effort logging for feedback and handover tickets.
Every record is printed (visible in the terminal and in Vercel's runtime logs)
and also appended to logs/<filename> when the folder is writable.
"""
import json
import os
from datetime import datetime, timezone
from pathlib import Path

LOG_DIR = Path(os.environ.get(
    "SHOPEASE_LOG_DIR", Path(__file__).resolve().parent.parent / "logs"))


def append_log(filename, record):
    """Log one record. Returns True if it was also saved to a file."""
    entry = {"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"), **record}
    line = json.dumps(entry, ensure_ascii=False)
    print(f"[{filename}] {line}", flush=True)
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        with open(LOG_DIR / filename, "a", encoding="utf-8") as f:
            f.write(line + "\n")
        return True
    except OSError:
        return False