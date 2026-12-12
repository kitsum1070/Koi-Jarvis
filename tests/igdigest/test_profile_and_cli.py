"""Taste profile helpers and the ``jarvis igdigest`` commands."""

from __future__ import annotations

from click.testing import CliRunner

from openjarvis.igdigest.profile import (
    learned_section,
    migrate_verdicts,
    replace_learned,
)

from .conftest import make_item

PROFILE = (
    "# Taste\n\n## Scoring\n\n- Keep it short.\n\n"
    "## Learned from ratings\n\n- No ratings yet.\n"
)


def test_replace_learned_rewrites_only_that_section():
    out = replace_learned(
        PROFILE, ["Favour UK admin tips", "favour uk admin tips", "Avoid skits"]
    )
    assert learned_section(out) == ["Favour UK admin tips", "Avoid skits"]
    assert "- Keep it short." in out
    with_tail = PROFILE + "\n## Notes\n\n- keep me\n"
    out2 = replace_learned(with_tail, ["New point"])
    assert "- keep me" in out2 and learned_section(out2) == ["New point"]
    assert learned_section(replace_learned("# Bare\n", ["Added"])) == ["Added"]
    assert chr(0x2014) not in replace_learned(PROFILE, ["One" + chr(0x2014) + "two"])


def test_replace_learned_caps_length():
    out = replace_learned(PROFILE, [f"Point {i}" for i in range(30)])
    assert len(learned_section(out)) == 15


def test_migrate_verdicts():
    text = (
        "Use the content-filter verdict scale (Gold, Silver, OK, Trash). "
        "Reach OK at most."
    )
    assert (
        migrate_verdicts(text)
        == "Use the verdict scale (Gold, Silver, Bronze, Trash). Reach Bronze at most."
    )


def _cli(settings, monkeypatch):
    from openjarvis.cli import igdigest_cmd

    monkeypatch.setattr(igdigest_cmd, "_settings", lambda: settings)
    return igdigest_cmd.igdigest


def test_cli_list_remove_restore(settings, store, monkeypatch):
    store.add_items(
        [
            make_item("CliSalmon", "Silver", title="Salmon teriyaki"),
            make_item("CliIdiom1", "Gold", title="Idioms about tea"),
        ]
    )
    group = _cli(settings, monkeypatch)
    runner = CliRunner()
    out = runner.invoke(group, ["list", "--verdict", "gold,silver", "--unwatched"])
    assert out.exit_code == 0
    assert out.output.index("CliIdiom1") < out.output.index("CliSalmon")
    assert "https://www.instagram.com/reel/CliSalmon/" in out.output

    out = runner.invoke(group, ["remove", "salmon", "teriyaki"])
    assert out.exit_code == 0 and "Removed CliSalmon" in out.output
    assert "CliSalmon" not in runner.invoke(group, ["list"]).output
    out = runner.invoke(group, ["restore"])
    assert out.exit_code == 0 and "Restored CliSalmon" in out.output

    out = runner.invoke(group, ["remove", "knitting"])
    assert out.exit_code != 0


def test_cli_status(settings, store, monkeypatch):
    import json

    store.add_items([make_item("CliStat01", "Gold")])
    out = CliRunner().invoke(_cli(settings, monkeypatch), ["status"])
    assert out.exit_code == 0
    data = json.loads(out.output)
    assert data["collection"]["verdicts"]["Gold"]["total"] == 1
