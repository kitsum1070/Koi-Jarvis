"""Keep keys and sign-ins out of the copy of ``config.toml``.

Making a backup blanks every value that looks like a key. Restoring puts the
keys Jarvis has now into the restored file, so nothing has to be entered again
and an old key never replaces a newer one. When in doubt a value counts as a
key: the cost is only that a restore keeps its present value.
"""

from __future__ import annotations

import json
import re
import sys
from typing import Any, Iterator, Mapping, Union

import tomlkit

from openjarvis.backup.errors import BackupError, DamagedSource

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover - Python 3.10
    import tomli as tomllib

KeyPath = tuple[str, ...]

_SECRET_WORDS = frozenset(
    "apikey cookie cookies credential credentials dsn pass passphrase passwd password"
    " passwords pat pin pwd secret secrets token tokens".split()
)
# Words that make a number secret as well. ``max_tokens = 512`` is not.
_SECRET_NUMBERS = frozenset("pass passphrase passwd password pin pwd secret".split())
_SECRET_ENDINGS = ("webhook_url", "connection_string", "authorization")
_SECRET_VALUE = re.compile(
    r"""
      \b(?:sk|pk|rk)[-_][A-Za-z0-9_-]{16,}         # the common API key shape
    | \b(?:gh[opsru]|github_pat)_\w{20,}           # GitHub
    | \bxox[a-z]-[\w-]{10,} | \bxapp-[\w-]{10,}    # Slack
    | \bAKIA[0-9A-Z]{16}\b                         # Amazon
    | \bAIza[\w-]{30,}                             # Google
    | \b(?:tvly|ntn|secret|dop_v1|hf|glpat)[-_][\w-]{16,}
    | \b\d{6,}:[\w-]{30,}                          # Telegram
    | \beyJ[\w-]{10,}\.[\w-]{10,}                  # JSON Web Token
    | -----BEGIN\ [A-Z\ ]*PRIVATE\ KEY-----
    | ://[^/\s:@]*:[^/\s@]+@                       # a password in an address
    | [?&](?:api_?key|key|token|sig|signature|secret|password)=[^&\s]
    | \bBearer\s+[\w.~+/-]{8,}
    | //hooks\.slack\.com/ | //discord(?:app)?\.com/api/webhooks/
    """,
    re.VERBOSE | re.IGNORECASE,
)
# An old value left in a comment: # bot_token = "123:abc"
_COMMENTED = re.compile(r"""#.*?([\w.-]+)["']?\s*[=:]\s*(["'])(?P<value>[^"']+)\2""")


def _words(name: str) -> list[str]:
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", "_", name)
    return [word for word in re.split(r"[^A-Za-z0-9]+", spaced.lower()) if word]


def _secret_name(name: str) -> bool:
    words = _words(name)
    return (
        not _SECRET_WORDS.isdisjoint(words)
        or words[-1:] in (["key"], ["keys"])
        or "_".join(words).endswith(_SECRET_ENDINGS)
    )


def _is_secret(name: str, value: Any) -> bool:
    """Whether *value*, found under *name*, has to be left out as a whole."""
    if isinstance(value, bool):
        return False
    if isinstance(value, (int, float)):
        return not _SECRET_NUMBERS.isdisjoint(_words(name))
    if isinstance(value, str):
        if not value.strip():
            return False
        if _secret_name(name) or _SECRET_VALUE.search(value):
            return True
        # MCP servers are written as JSON inside a string.
        if value.lstrip()[:1] in ("[", "{"):
            try:
                return _holds_secret(name, json.loads(value))
            except ValueError:
                return False
        return False
    if isinstance(value, list):
        return _holds_secret(name, value)
    return False


def _holds_secret(name: str, value: Any) -> bool:
    if isinstance(value, Mapping):
        return any(_holds_secret(str(key), item) for key, item in value.items())
    if isinstance(value, list):
        flags = (
            item.split("=")[0]
            for item in value
            if isinstance(item, str) and item.startswith("-")
        )
        return any(_secret_name(flag) for flag in flags) or any(
            _holds_secret(name, item) for item in value
        )
    return _is_secret(name, value)


def _secret_values(data: Mapping[str, Any], at: KeyPath = ()) -> Iterator[KeyPath]:
    for key, value in data.items():
        if isinstance(value, Mapping):
            yield from _secret_values(value, (*at, key))
        elif _is_secret(key, value):
            yield (*at, key)


def _parse(text: str) -> dict[str, Any]:
    try:
        return tomllib.loads(text)
    except ValueError:
        # Not the parser's own message, which can quote the line.
        raise DamagedSource("config.toml has a mistake in it.") from None


def _get(data: Mapping[str, Any], path: KeyPath) -> Any:
    node: Any = data
    for key in path:
        node = node.get(key) if isinstance(node, Mapping) else None
    return node


def _put(data: Any, path: KeyPath, value: Any, new_table: Any) -> None:
    for key in path[:-1]:
        if not isinstance(data.get(key), Mapping):
            data[key] = new_table()
        data = data[key]
    data[path[-1]] = value


def _blank(value: Any) -> Union[str, list]:
    return [] if isinstance(value, list) else ""


def _rewrite(text: str, changes: Mapping[KeyPath, Any]) -> str:
    """*text* with *changes* made, keeping comments and every other setting."""
    document = tomlkit.parse(text)
    expected = _parse(text)
    for path, value in changes.items():
        _put(document, path, value, tomlkit.table)
        _put(expected, path, value, dict)
    result = tomlkit.dumps(document)
    if _parse(result) != expected:
        raise BackupError("The keys in config.toml could not be told apart from it.")
    return result


def _clean_comments(text: str, known: set[str]) -> str:
    """Blank keys that are only in comments."""
    wanted = _parse(text)
    lines = text.split("\n")
    for number, line in enumerate(lines):
        start = line.find("#")
        if start < 0:
            continue
        note = line[start:]
        for value in known:
            note = note.replace(value, "")
        note = _COMMENTED.sub(
            lambda m: m[0].replace(m["value"], "") if _secret_name(m[1]) else m[0],
            note,
        )
        note = _SECRET_VALUE.sub("", note)
        if note == line[start:]:
            continue
        lines[number] = line[:start] + note
        # A "#" inside a value is not a comment, so that line stays as it was.
        try:
            same = tomllib.loads("\n".join(lines)) == wanted
        except ValueError:
            same = False
        if not same:
            lines[number] = line
    return "\n".join(lines)


def leave_out(text: str) -> tuple[str, list[str]]:
    """*text* without its keys, and the names of the settings left blank."""
    data = _parse(text)
    paths = list(_secret_values(data))
    known = {
        value
        for path in paths
        if isinstance(value := _get(data, path), str) and len(value) >= 8
    }
    cleaned = _rewrite(text, {path: _blank(_get(data, path)) for path in paths})
    return _clean_comments(cleaned, known), [".".join(path) for path in paths]


def put_back(text: str, current: str) -> tuple[str, list[str]]:
    """*text* from a backup with the keys *current* holds, and their names."""
    now = _parse(current)
    keys = {path: _get(now, path) for path in _secret_values(now)}
    return _rewrite(text, keys), [".".join(path) for path in keys]


__all__ = ["leave_out", "put_back"]
