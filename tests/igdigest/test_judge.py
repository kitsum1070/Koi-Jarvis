"""Judges: reply parsing, the command-line judge and the local engine judge."""

from __future__ import annotations

import base64
import json
import subprocess

import pytest

from openjarvis.igdigest.judge import (
    CliJudge,
    LocalJudge,
    finalise,
    load_pending,
    make_judge,
    parse_json_payload,
    parse_learned,
    parse_translations,
    split_entries,
)

from .conftest import JPEG, make_pending


def test_parse_json_payload_handles_fences_and_prose():
    text = (
        'Here you go:\n```json\n{"items": [{"id": "A1b2C3d4", "verdict": "Gold"}]}'
        "\n```\nDone."
    )
    assert parse_json_payload(text)["items"][0]["id"] == "A1b2C3d4"
    assert parse_json_payload('[{"id": "x"}]') == [{"id": "x"}]
    with pytest.raises(ValueError):
        parse_json_payload("no json here")
    with pytest.raises(ValueError):
        parse_json_payload("")


def test_split_entries_separates_skips():
    items, skipped = split_entries(
        {
            "items": [
                {"id": "Aaaaaa1", "verdict": "Silver"},
                {"id": "Bbbbbb2", "skip": "no speech"},
            ],
            "skipped": [{"id": "Cccccc3", "reason": "unreadable"}],
        }
    )
    assert [i["id"] for i in items] == ["Aaaaaa1"]
    assert {s["id"] for s in skipped} == {"Bbbbbb2", "Cccccc3"}
    single, _ = split_entries({"id": "Dddddd4", "verdict": "Gold"})
    assert single[0]["id"] == "Dddddd4"


def test_parse_learned():
    assert parse_learned('{"learned": ["Favour UK admin tips", ""]}') == [
        "Favour UK admin tips"
    ]
    assert parse_learned('["a", "b"]') == ["a", "b"]


class FakeRunner:
    def __init__(self, stdout: str, returncode: int = 0):
        self.stdout = stdout
        self.returncode = returncode
        self.calls = []

    def __call__(self, cmd, cwd, timeout):
        prompt_file = next(
            (
                a.split("Read the file ")[1].split(" and follow")[0]
                for a in cmd
                if "Read the file" in a
            ),
            None,
        )
        prompt = open(prompt_file, encoding="utf-8").read() if prompt_file else ""
        self.calls.append(
            {
                "cmd": cmd,
                "cwd": cwd,
                "timeout": timeout,
                "prompt": prompt,
                "prompt_file": prompt_file,
            }
        )
        return subprocess.CompletedProcess(cmd, self.returncode, self.stdout, "boom")


def test_cli_judge_builds_command_and_merges_metadata(settings):
    make_pending(settings, "CliReel01", creator="sample_cook")
    make_pending(settings, "CliReel02")
    reels = load_pending(settings.pending_dir)
    reply = {
        "items": [
            {
                "id": "CliReel01",
                "verdict": "Gold",
                "title": "Rinse rice",
                "takeaway": "Less starch.",
                "insights": ["Rinse three times"],
                "used": "caption, transcript, frames",
                "category": "Cooking",
                "url": "https://evil.example/",
                "creator": "someone_else",
            },
            {"id": "CliReel02", "skip": "nothing to judge"},
            {"id": "NotPending", "verdict": "Gold", "title": "x", "takeaway": "y"},
        ]
    }
    runner = FakeRunner("Sure.\n" + json.dumps(reply))
    settings.judge_model = "test-model"
    out = CliJudge(settings, runner=runner).judge(
        reels, "# Profile\n- likes rice", ["Older tip"]
    )

    call = runner.calls[0]
    assert "--model" in call["cmd"] and "test-model" in call["cmd"]
    assert str(settings.pending_dir) in call["cmd"]
    assert (
        "Gold" in call["prompt"]
        and "likes rice" in call["prompt"]
        and "Older tip" in call["prompt"]
    )
    assert "frames_01.jpg" in call["prompt"]
    assert not __import__("pathlib").Path(call["prompt_file"]).exists()

    assert [i["id"] for i in out.items] == ["CliReel01"]
    item = out.items[0]
    # Identity fields come from the reel's metadata, not from the reply.
    assert item["url"] == "https://www.instagram.com/reel/CliReel01/"
    assert item["creator"] == "sample_cook"
    assert item["judged_from"] == "caption, transcript, frames"
    assert item["thumbnail"] == "CliReel01.jpg"
    assert out.skipped == [{"id": "CliReel02", "reason": "nothing to judge"}]


def test_cli_judge_failure_raises(settings):
    make_pending(settings, "CliFail01")
    judge = CliJudge(settings, runner=FakeRunner("", returncode=2))
    with pytest.raises(RuntimeError, match="judge command failed"):
        judge.judge(load_pending(settings.pending_dir), "profile")


def test_cli_judge_learn(settings):
    runner = FakeRunner('{"learned": ["Favour short cooking techniques"]}')
    got = CliJudge(settings, runner=runner).learn(
        "profile", [{"rating": "up", "title": "Rice"}]
    )
    assert got == ["Favour short cooking techniques"]
    assert '"rating": "up"' in runner.calls[0]["prompt"]
    assert CliJudge(settings, runner=runner).learn("profile", []) == []


class FakeEngine:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    def generate(self, messages, *, model, temperature=0.7, max_tokens=1024, **kw):
        self.calls.append({"messages": messages, "model": model})
        return {"content": self.replies.pop(0), "usage": {}}


def test_local_judge_sends_images_and_parses(settings):
    make_pending(settings, "LocReel01")
    make_pending(settings, "LocReel02")
    engine = FakeEngine(
        [
            '```json\n{"id": "wrong", "verdict": "Silver", "title": "Rice", '
            '"takeaway": "Rinse it."}\n```',
            "I cannot tell.",
        ]
    )
    settings.local_model = "vision-test"
    out = LocalJudge(settings, engine=engine).judge(
        load_pending(settings.pending_dir), "profile"
    )
    assert [i["id"] for i in out.items] == ["LocReel01"]
    first = engine.calls[0]
    assert first["model"] == "vision-test"
    user = first["messages"][1]
    assert user.images == [base64.b64encode(JPEG).decode("ascii")]
    assert "Rinse the rice" in user.content
    assert "Verdict scale" in first["messages"][0].content
    assert "LocReel02" in out.log


def test_local_judge_falls_back_to_thumbnail(settings):
    d = make_pending(settings, "LocThumb1")
    (d / "frames_01.jpg").unlink()
    engine = FakeEngine(['{"id": "LocThumb1", "skip": "no speech or text"}'])
    out = LocalJudge(settings, engine=engine).judge(
        load_pending(settings.pending_dir), "profile"
    )
    assert engine.calls[0]["messages"][1].images
    assert out.skipped == [{"id": "LocThumb1", "reason": "no speech or text"}]


def test_make_judge(settings):
    assert make_judge(settings).name == "cli"
    settings.judge = "local"
    assert make_judge(settings, engine=FakeEngine([])).name == "local"
    settings.judge = "other"
    with pytest.raises(ValueError):
        make_judge(settings)


def test_finalise_keeps_chinese_takeaway_without_em_dash(settings):
    make_pending(settings, "ZhReel001")
    reel = load_pending(settings.pending_dir)[0]
    dash = chr(0x2014)
    item = finalise(
        {
            "id": "ZhReel001",
            "verdict": "Silver",
            "title": "Rice",
            "takeaway": "Rinse it.",
            "takeaway_zh": f"洗米{dash * 2}可以減少澱粉。",
        },
        reel,
        settings.thumbs_dir,
    )
    assert item["takeaway_zh"] == "洗米，可以減少澱粉。"


def test_cli_judge_translate(settings):
    reply = {
        "items": [
            {"id": "ZhReel001", "takeaway_zh": "洗米可以減少澱粉。"},
            {"id": "ZhReel002", "takeaway_zh": "  "},
            {"takeaway_zh": "no id"},
        ]
    }
    runner = FakeRunner("Here you go.\n" + json.dumps(reply, ensure_ascii=False))
    got = CliJudge(settings, runner=runner).translate(
        [
            {"id": "ZhReel001", "title": "Rice", "takeaway": "Rinsing removes starch."},
            {"id": "ZhReel002", "title": "Other", "takeaway": "Something."},
        ]
    )
    assert got == {"ZhReel001": "洗米可以減少澱粉。"}
    prompt = runner.calls[0]["prompt"]
    assert "Rinsing removes starch." in prompt and "Hong Kong" in prompt
    assert CliJudge(settings, runner=runner).translate([]) == {}


def test_local_judge_translate(settings):
    engine = FakeEngine(['[{"id": "ZhReel001", "takeaway_zh": "洗米。"}]'])
    got = LocalJudge(settings, engine=engine).translate(
        [{"id": "ZhReel001", "title": "Rice", "takeaway": "Rinse."}]
    )
    assert got == {"ZhReel001": "洗米。"}


def test_parse_translations_accepts_a_single_object():
    assert parse_translations('{"id": "A1b2c", "takeaway_zh": "好。"}') == {
        "A1b2c": "好。"
    }


def test_feedback_row_shows_user_corrections():
    from openjarvis.igdigest.judge import _feedback_row, _learn_prompt

    reel = {
        "rating": None,
        "verdict": "Gold",
        "category": "Study",
        "ai_verdict": "Silver",
        "ai_category": "Study",
        "title": "T",
    }
    assert _feedback_row(reel) == {
        "verdict": "Gold",
        "category": "Study",
        "title": "T",
        "judged_verdict": "Silver",
    }
    assert '"judged_verdict": "Silver"' in _learn_prompt("profile", [reel])


def test_a_move_to_the_users_own_topic_is_not_a_correction():
    from openjarvis.igdigest.judge import _feedback_row, teaches

    moved = {
        "rating": None,
        "verdict": "Gold",
        "category": "Gym",
        "ai_verdict": "Gold",
        "ai_category": "Life hacks",
        "title": "T",
    }
    # The judge cannot choose "Gym", so there is nothing here for it to learn.
    assert teaches(moved) is False
    liked = {**moved, "rating": "up"}
    assert teaches(liked) is True
    assert _feedback_row(liked) == {
        "rating": "up",
        "verdict": "Gold",
        "category": "Life hacks",
        "title": "T",
    }
    built_in = {**moved, "category": "Study"}
    assert teaches(built_in) is True
    assert _feedback_row(built_in)["judged_category"] == "Life hacks"
    assert teaches({**moved, "ai_verdict": "Silver"}) is True
