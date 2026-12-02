import os
from pathlib import Path


def load_env(env_file: str | Path | None = None) -> None:
    """Load key=value pairs from a .env file into os.environ without overwriting existing vars."""
    candidates = (
        [Path(env_file)]
        if env_file is not None
        else [Path(__file__).resolve().parent.parent / ".env", Path(".env")]
    )
    path = next((p for p in candidates if p.is_file()), None)
    if path is None:
        return

    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[len("export "):].strip()
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
            value = value[1:-1]
        if key:
            os.environ.setdefault(key, value)
