"""What a tool call has changed, in words for the user.

When a reply fails after some of its tools have run, the user has to know what
is already done, or sending the message again sets the same reminder twice.
"""

from __future__ import annotations

from openjarvis.core.types import ToolResult
from openjarvis.tools._stubs import ToolSpec

_CHANGING_CAPABILITIES = {
    "memory:write",
    "file:write",
    "channel:send",
    "code:execute",
    "system:admin",
}
# Tools that change something and name no capability for it.
_CHANGING_TOOLS = {
    "memory_store",
    "memory_manage",
    "memory_index",
    "user_profile_manage",
    "skill_manage",
    "add_url_to_startpage",
    "channel_send",
    "igdigest_remove",
    "igdigest_rate",
    "igdigest_mark_watched",
    "igdigest_undo_remove",
    "igdigest_run_daily",
    "record_decision",
    "record_metric",
    "queue_action",
    "execute_pending_actions",
    "code_interpreter",
    "code_interpreter_docker",
    "repl",
    "browser_click",
    "browser_type",
}
# Tools that only look something up and name no capability either. A tool that
# is in neither list is taken to change something: saying so once too often
# costs a glance, and not saying it can cost a second reminder.
_READING_TOOLS = {
    "think",
    "calculator",
    "web_search",
    "file_read",
    "memory_search",
    "memory_retrieve",
    "knowledge_search",
    "knowledge_sql",
    "retrieval",
    "scan_chunks",
    "calendar_search",
    "calendar_upcoming",
    "channel_list",
    "channel_status",
    "check_permission",
    "get_pending_actions",
    "digest_collect",
    "igdigest_list",
    "browser_extract",
    "browser_screenshot",
    "llm",
    "text_to_speech",
}
# Results that say nothing to a person, such as "Stored as 9f2c".
_IN_PLAIN_WORDS = {"memory_store": "A note was saved to memory."}
_LONGEST = 120


def left_behind(spec: ToolSpec, result: ToolResult) -> str:
    """What the call behind *result* changed, or "" if it changed nothing."""
    if not result.success:
        return ""
    name = spec.name
    needs = set(spec.required_capabilities)
    if not (needs & _CHANGING_CAPABILITIES or name in _CHANGING_TOOLS):
        if needs or name in _READING_TOOLS:
            return ""
        # Its result may hold words from anywhere, so they are not repeated.
        return f"The tool {name} ran and may have changed something."
    if name in _IN_PLAIN_WORDS:
        return _IN_PLAIN_WORDS[name]
    lines = str(result.content or "").strip().splitlines()
    told = lines[0].strip() if lines else ""
    if not told:
        return f"The tool {name} ran."
    if len(told) > _LONGEST:
        told = told[:_LONGEST].rsplit(" ", 1)[0].rstrip(" ,;:") + "..."
    return told


__all__ = ["left_behind"]
