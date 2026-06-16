"""App package init — load backend/.env into the environment if present.

Keeps `AI_PLATFORM_API_KEY` etc. available without a manual `export`, for both
the uvicorn server and ad-hoc `python -c` scripts. Existing env vars win, so an
explicit `export` still overrides the file.
"""

import os
from pathlib import Path

_ENV_PATH = Path(__file__).resolve().parent.parent / ".env"


def _load_env() -> None:
    if not _ENV_PATH.is_file():
        return
    for raw in _ENV_PATH.read_text().splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


_load_env()
