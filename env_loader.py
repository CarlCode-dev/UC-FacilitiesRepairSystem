"""
Loads KEY=VALUE lines from a local .env file into os.environ (if the file exists).
Real environment variables (e.g. on Vercel) always win. No extra packages needed.
"""

import os

def load_env(path=None):
    path = path or os.path.join(os.path.dirname(__file__), ".env")
    if not os.path.isfile(path):
        return
    with open(path, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = value

load_env()
