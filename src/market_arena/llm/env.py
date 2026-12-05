"""Read the API key from a `.env` file without printing or logging it.

Scripts call `load_env_file()` before building an `AnthropicClient`. The SDK
then finds the key in the environment by itself, so no code in this project
ever holds the key in a variable of its own, and tests never call this.
"""

from __future__ import annotations

import os
from collections.abc import MutableMapping
from pathlib import Path

DEFAULT_ENV_FILE = Path(".env")
_QUOTES = "\"'"


def load_env_file(
    path: str | Path = DEFAULT_ENV_FILE, environ: MutableMapping[str, str] | None = None
) -> list[str]:
    """Copy `NAME=value` lines from `path` into the environment.

    A variable that is already set is left alone, so a real environment
    variable wins over the file. Blank lines, comments and lines without `=`
    are skipped, as are empty values. One pair of surrounding quotes is
    removed from a value. A missing file is not an error.

    Args:
        path: The file to read.
        environ: The mapping to fill; `os.environ` if omitted.

    Returns:
        The names that were set, in file order. Values are never returned.
    """
    environ = os.environ if environ is None else environ
    file = Path(path)
    if not file.is_file():
        return []
    names: list[str] = []
    for raw in file.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        name, _, value = line.partition("=")
        name, value = name.strip(), value.strip()
        if len(value) > 1 and value[0] == value[-1] and value[0] in _QUOTES:
            value = value[1:-1]
        if name and value and name not in environ:
            environ[name] = value
            names.append(name)
    return names
