"""Keys are taken out of config.toml and put back."""

from __future__ import annotations

import sys

import pytest

from openjarvis.backup.errors import DamagedSource
from openjarvis.backup.secrets import leave_out, put_back

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib

TELEGRAM = "123456789:AAExampleExampleExampleExample0123"


@pytest.mark.parametrize(
    "line",
    [
        'api_key = "abc123"',
        'TAVILY_API_KEY = "abc123"',
        'clientSecret = "abc123"',
        'key = "abc123"',
        "password = 123123",
        'app-password = "abc123"',
        'webhook_url = "https://example.com/abc123"',
        'url = "https://me:abc123@example.com"',
        'url = "https://example.com/hook?token=abc123"',
        'note = "Bearer abc123abc123"',
        f'other = "{TELEGRAM}"',
        'mcp = \'[{"command": "npx", "env": {"GITHUB_TOKEN": "abc123"}}]\'',
        'args = ["--api-key", "abc123"]',
        'args = ["--token=abc123"]',
        'env = [{ name = "x", secret = "abc123" }]',
        '"quoted.token" = "abc123"',
    ],
)
def test_leaves_out_what_looks_like_a_key(line):
    text = f"[a.b]\n{line}\nplain = 1\n"
    cleaned, names = leave_out(text)
    assert "123" not in cleaned
    assert len(names) == 1
    assert tomllib.loads(cleaned)["a"]["b"]["plain"] == 1
    assert tomllib.loads(put_back(cleaned, text)[0]) == tomllib.loads(text)


@pytest.mark.parametrize(
    "line",
    [
        "max_tokens = 512",
        'name = "Jarvis"',
        'tokenizer_path = "x"',
        "requires_auth = true",
        'token = ""',
        'host = "http://localhost:11434"',
        'servers = "[]"',
        'enabled = ["think", "web_search"]',
    ],
)
def test_leaves_other_settings_alone(line):
    text = f"[a]\n{line}  # why\n"
    assert leave_out(text) == (text, [])


def test_keeps_comments_order_and_line_endings():
    text = '# Mine\r\n[b]\r\ntoken = "abc" # from the site\r\nx = 1\r\n[a]\r\ny = 2\r\n'
    cleaned, names = leave_out(text)
    assert cleaned == text.replace("abc", "")
    assert names == ["b.token"]


def test_takes_old_keys_out_of_comments():
    text = (
        f'# bot_token = "{TELEGRAM}"\n# api_key = "short"\n'
        '[a]\ntoken = "longenough1"  # was longenough1\n'
        'prompt = """\n# token = "stays, as this is text"\n"""\n'
    )
    cleaned, _ = leave_out(text)
    assert TELEGRAM not in cleaned and "short" not in cleaned
    assert "longenough1" not in cleaned
    assert "stays, as this is text" in cleaned


def test_the_present_key_wins_and_a_later_one_is_kept():
    backup, _ = leave_out('[a]\ntoken = "old"\nx = 1\n')
    text, names = put_back(
        backup, '[a]\ntoken = "new"\nx = 2\n[channel.slack]\napp_token = "later"\n'
    )
    assert tomllib.loads(text) == {
        "a": {"token": "new", "x": 1},
        "channel": {"slack": {"app_token": "later"}},
    }
    assert names == ["a.token", "channel.slack.app_token"]


def test_a_mistake_in_the_file_is_told_without_quoting_it():
    with pytest.raises(DamagedSource) as caught:
        leave_out('token = "abc123\n')
    assert "abc123" not in str(caught.value)
    assert caught.value.__cause__ is None
