"""Which tools the server's agent may use, and changing that in ``config.toml``.

``jarvis serve`` builds its agent once, with the tools named in ``[tools]
enabled``. A change to that list is therefore saved at once but applies from
the next start.

``SWITCHABLE`` is a reviewed list. The dashboard can switch only these tools;
every other tool is changed by editing the file. Leave out anything that runs
commands, changes files, sends messages, spends money or answers an approval,
because some callers approve tool calls on the user's behalf (``jarvis ask``
does). A tool that is not listed here cannot be switched on from the dashboard.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any, NamedTuple

from openjarvis.core.user_config import config_lock, replace_config, tomllib

# What the agent gets when neither ``[tools] enabled`` nor ``[agent] tools``
# names any tool.
DEFAULT_TOOLS = ("think", "calculator", "web_search")


class ToolChoice(NamedTuple):
    group: str
    label: str
    description: str


_EVERYDAY = "Everyday"
_REMINDERS = "Reminders and lists"
_MUSIC = "Music and lyrics"
_PC = "This PC"
_MEMORY = "Memory"
_DATA = "Your information"
_REELS = "IG Digest"
_FILES = "Files and web pages"

# In the order the dashboard shows them.
SWITCHABLE: dict[str, ToolChoice] = {
    "web_search": ToolChoice(_EVERYDAY, "Web search", "Looks things up online."),
    "weather": ToolChoice(
        _EVERYDAY, "Weather", "Conditions now and the forecast, from Open-Meteo."
    ),
    "get_weather": ToolChoice(
        _EVERYDAY, "Weather from OpenWeatherMap", "A second weather source."
    ),
    "calculator": ToolChoice(_EVERYDAY, "Calculator", "Works out sums exactly."),
    "think": ToolChoice(
        _EVERYDAY, "Notes to self", "Lets Jarvis plan before it answers."
    ),
    "fx_macro_data": ToolChoice(
        _EVERYDAY,
        "Economic data",
        "Interest rates, inflation and other official figures.",
    ),
    "text_to_speech": ToolChoice(
        _EVERYDAY, "Speech files", "Turns text into an audio file."
    ),
    "reminder_set": ToolChoice(
        _REMINDERS, "Set reminders", "Once or on chosen days. Also snoozes them."
    ),
    "reminder_list": ToolChoice(
        _REMINDERS, "Show reminders", "Lists the ones still to come."
    ),
    "reminder_cancel": ToolChoice(
        _REMINDERS, "Cancel reminders", "Removes one that has not come up yet."
    ),
    "quick_list_show": ToolChoice(
        _REMINDERS, "Show lists", "Reads your tasks and named lists."
    ),
    "quick_list_add": ToolChoice(
        _REMINDERS,
        "Add to lists",
        "Adds a task or a list entry, with a due date if you like.",
    ),
    "quick_list_complete": ToolChoice(
        _REMINDERS, "Tick off entries", "Marks a list entry as done."
    ),
    "quick_list_reopen": ToolChoice(
        _REMINDERS, "Reopen entries", "Brings back an entry marked as done."
    ),
    "quick_list_rename": ToolChoice(
        _REMINDERS, "Change entries", "Changes the text or due date of a list entry."
    ),
    "media_control": ToolChoice(
        _MUSIC,
        "Player and volume",
        "Pauses, skips and names what is playing, and sets the PC volume.",
    ),
    "play_background_music": ToolChoice(
        _MUSIC, "Play background music", "Finds music on YouTube and plays it."
    ),
    "stop_music": ToolChoice(
        _MUSIC, "Stop background music", "Ends the music Jarvis started."
    ),
    "set_music_volume": ToolChoice(
        _MUSIC, "Background music volume", "Leaves the PC volume alone."
    ),
    "lyrics": ToolChoice(
        _MUSIC, "Lyrics", "Reads, shows and corrects the lyrics of the current song."
    ),
    "open_on_pc": ToolChoice(
        _PC, "Open things", "Opens apps, websites, folders, documents and settings."
    ),
    "start_voice_clip": ToolChoice(
        _PC, "Start Voice Clip", "Starts dictation from your phone."
    ),
    "stop_voice_clip": ToolChoice(
        _PC, "Stop Voice Clip", "Ends dictation from your phone."
    ),
    "start_coding_session": ToolChoice(
        _PC,
        "Start a coding session",
        "Opens Claude Code in one of the folders you allow.",
    ),
    "add_url_to_startpage": ToolChoice(
        _PC, "Add to the start page", "Saves a link on your start page."
    ),
    "memory_search": ToolChoice(
        _MEMORY, "Search memory", "Finds things saved earlier."
    ),
    "memory_retrieve": ToolChoice(
        _MEMORY, "Fetch from memory", "Reads the closest saved entries."
    ),
    "retrieval": ToolChoice(
        _MEMORY, "Look up indexed text", "Searches files added to memory."
    ),
    "memory_store": ToolChoice(
        _MEMORY, "Save to memory", "Keeps something for later chats."
    ),
    "memory_index": ToolChoice(
        _MEMORY, "Add files to memory", "Reads a file or folder into memory."
    ),
    "memory_manage": ToolChoice(
        _MEMORY, "Edit memory notes", "Adds, changes and removes lasting notes."
    ),
    "user_profile_manage": ToolChoice(
        _MEMORY, "Edit your profile", "Adds, changes and removes facts about you."
    ),
    "google_calendar_events": ToolChoice(
        _DATA, "Google Calendar", "Reads your events. It cannot change them."
    ),
    "knowledge_search": ToolChoice(
        _DATA,
        "Search connected sources",
        "Searches email, messages and documents from Data Sources.",
    ),
    "knowledge_sql": ToolChoice(
        _DATA, "Count connected sources", "Counts and sorts the same information."
    ),
    "digest_collect": ToolChoice(
        _DATA, "Daily summary", "Gathers recent items from connected sources."
    ),
    "igdigest_list": ToolChoice(
        _REELS, "Find reels", "Lists and searches the collection."
    ),
    "igdigest_mark_watched": ToolChoice(
        _REELS, "Mark reels as watched", "Also marks them as unwatched."
    ),
    "igdigest_rate": ToolChoice(
        _REELS, "Rate reels", "Your ratings guide later grades."
    ),
    "igdigest_remove": ToolChoice(
        _REELS, "Remove reels", "Takes a reel out of the collection."
    ),
    "igdigest_undo_remove": ToolChoice(
        _REELS, "Restore reels", "Puts a removed reel back."
    ),
    "file_read": ToolChoice(
        _FILES,
        "Read files",
        "Opens text, PDF, Word and PowerPoint files. Files with passwords stay "
        "blocked.",
    ),
    "pdf_extract": ToolChoice(
        _FILES,
        "Read PDFs",
        "Only needed when Read files is off, or for a skill that uses it.",
    ),
    "git_status": ToolChoice(
        _FILES, "Git status", "Lists changed files in a repository."
    ),
    "git_diff": ToolChoice(
        _FILES, "Git changes", "Shows what changed in a repository."
    ),
    "git_log": ToolChoice(_FILES, "Git history", "Lists recent commits."),
    "browser_navigate": ToolChoice(
        _FILES, "Open web pages", "Loads a page in a browser only Jarvis uses."
    ),
    "browser_extract": ToolChoice(
        _FILES, "Read web pages", "Takes text, links and tables from that page."
    ),
    "browser_axtree": ToolChoice(
        _FILES, "Read page structure", "Lists the buttons and fields on that page."
    ),
    "browser_screenshot": ToolChoice(
        _FILES, "Page screenshots", "Takes a picture of that page."
    ),
}

_RUNS_CODE = "Runs commands or code"
_CHANGES_FILES = "Changes files"
_APPROVALS = "Part of approving Jarvis's own actions"
_ACTS_ON_SITES = "Acts on websites"

# Shown in the dashboard with the reason, but never switched there.
FILE_ONLY: dict[str, tuple[str, str]] = {
    "shell_exec": ("Shell commands", _RUNS_CODE),
    "docker_shell_exec": ("Shell commands in Docker", _RUNS_CODE),
    "code_interpreter": ("Python code", _RUNS_CODE),
    "code_interpreter_docker": ("Python code in Docker", _RUNS_CODE),
    "repl": ("Python session", _RUNS_CODE),
    "db_query": ("Database queries", "Can change databases"),
    "file_write": ("Write files", _CHANGES_FILES),
    "apply_patch": ("Edit files", _CHANGES_FILES),
    "git_commit": ("Git commits", _CHANGES_FILES),
    "skill_manage": ("Edit skills", "Changes Jarvis's own instructions"),
    "browser_click": ("Click on web pages", _ACTS_ON_SITES),
    "browser_type": ("Type on web pages", _ACTS_ON_SITES),
    "http_request": ("Web requests", "Can send data to any address"),
    "channel_send": ("Send messages", "Messages other people"),
    "image_generate": ("Create images", "Costs money each time"),
    "audio_transcribe": ("Transcribe audio", "Costs money each time"),
    "queue_action": ("Propose actions", _APPROVALS),
    "check_permission": ("Check past approvals", _APPROVALS),
    "get_pending_actions": ("List waiting actions", _APPROVALS),
    "record_decision": ("Record approvals", _APPROVALS),
    "execute_pending_actions": ("Run approved actions", _APPROVALS),
}


class SelectionError(ValueError):
    """A change to the tool list that was refused; the message is for the user."""


def _names(value: Any) -> list[str]:
    """A config value, either a list or comma-separated text, as tool names."""
    if isinstance(value, str):
        value = value.split(",")
    if not isinstance(value, list):
        return []
    names = [item.strip() for item in value if isinstance(item, str)]
    return list(dict.fromkeys(name for name in names if name))


def resolve(enabled: Any, agent_tools: Any = "") -> tuple[list[str], bool]:
    """The tool names in effect, and whether the user chose them.

    ``[tools] enabled`` wins over the older ``[agent] tools``; without either,
    the default tools apply.
    """
    names = _names(enabled or agent_tools)
    return (names, True) if enabled or agent_tools else (list(DEFAULT_TOOLS), False)


def resolve_document(data: Mapping[str, Any]) -> tuple[list[str], bool]:
    """``resolve`` for the parsed contents of ``config.toml``."""
    tools = data.get("tools")
    agent = data.get("agent")
    tools = tools if isinstance(tools, Mapping) else {}
    agent = agent if isinstance(agent, Mapping) else {}
    # ``default_tools`` is the old name of ``[agent] tools``.
    return resolve(
        tools.get("enabled"), agent.get("tools") or agent.get("default_tools")
    )


def read_selection(path: Path) -> tuple[list[str], bool]:
    """The tools ``config.toml`` names now. Raises when it cannot be read."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return resolve_document({})
    return resolve_document(tomllib.loads(text))


def change_selection(
    path: Path, changes: Mapping[str, bool], *, implied: Iterable[str] = ()
) -> list[str]:
    """Switch tools on or off in ``[tools] enabled`` and return the new list.

    Every other name and setting in the file is kept. ``implied`` names tools
    that are on only because no list was chosen yet, such as those of an MCP
    server; they are written out so that they stay on.
    """
    import tomlkit

    with config_lock:
        target = path.resolve()
        # Bytes, so that the file keeps its line endings.
        text = target.read_bytes().decode("utf-8") if target.exists() else ""
        before = tomllib.loads(text)
        names, chosen = resolve_document(before)
        if not chosen:
            names = list(dict.fromkeys([*names, *implied]))
        wanted = [name for name in names if changes.get(name, True)]
        wanted += [name for name, on in changes.items() if on and name not in wanted]
        if wanted == names:
            return names
        if not wanted:
            # An empty list means "not chosen", which brings the defaults back.
            raise SelectionError("Leave at least one tool on.")

        document = tomlkit.parse(text)
        if "tools" not in document:
            document["tools"] = tomlkit.table()
        table = document["tools"]
        as_list = isinstance(table.get("enabled"), list)
        if as_list and _names(table["enabled"]):
            _edit_list(table["enabled"], wanted)
        else:
            table["enabled"] = wanted if as_list else ",".join(wanted)
        updated = tomlkit.dumps(document)

        expected = dict(before)
        expected["tools"] = {
            **(before.get("tools") or {}),
            "enabled": wanted if as_list else ",".join(wanted),
        }
        if tomllib.loads(updated) != expected:
            raise OSError("The new config.toml would not match the old one")
        replace_config(target, updated)
        return wanted


def _edit_list(array: Any, wanted: list[str]) -> None:
    """Make a TOML array hold *wanted*, keeping its comments and line breaks."""
    seen: set[str] = set()
    for index in reversed(range(len(array))):
        item = array[index]
        name = item.strip() if isinstance(item, str) else ""
        if name not in wanted or name in array[:index]:
            del array[index]
        else:
            seen.add(name)
    for name in wanted:
        if name not in seen:
            array.append(name)


__all__ = [
    "DEFAULT_TOOLS",
    "FILE_ONLY",
    "SWITCHABLE",
    "SelectionError",
    "ToolChoice",
    "change_selection",
    "read_selection",
    "resolve",
    "resolve_document",
]
