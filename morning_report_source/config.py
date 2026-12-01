"""Read settings from the selected .env file."""
import re
from pathlib import Path


def read_env(path: Path) -> dict[str, str]:
    """Read this file only, without shell expansion or printing credentials."""
    result = {}
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if line.startswith("export "):
            line = line[7:].lstrip()
        key, sep, value = line.partition("=")
        if not sep or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", key.strip()):
            continue
        value = value.strip()
        if value[:1] in ("'", '"'):
            end = value.rfind(value[0])
            if end < 1 or (value[end + 1:].strip() and not value[end + 1:].strip().startswith("#")):
                raise ValueError(f"Invalid quoted .env setting: {key.strip()}")
            value = value[1:end]
        else:
            value = re.split(r"\s+#", value, maxsplit=1)[0].rstrip()
        result[key.strip()] = value
    return result
