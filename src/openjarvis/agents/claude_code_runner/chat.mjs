/**
 * OpenJarvis phone chat runner: one Claude Code session driven over JSON lines.
 *
 * Unlike index.mjs (one prompt in, one answer out), this keeps the session
 * open, streams each step as it happens and asks the host before Claude uses
 * a tool that needs permission.
 *
 * stdin, one JSON object per line:
 *   {"type":"start","cwd":...,"model":...,"mode":...,"resume":...,"settings":{...},"append":...}
 *   {"type":"user","text":...}
 *   {"type":"permission","id":...,"allow":bool,"always":bool,"answers":{...},"message":...,"mode":...}
 *   {"type":"interrupt"}  {"type":"mode","mode":...}  {"type":"model","model":...}
 *
 * stdout, one JSON object per line:
 *   init, text, tool, tool_error, permission, permission_cancelled, mode,
 *   result, warning, closed, fatal
 */

import { query } from "@anthropic-ai/claude-agent-sdk";
import { createInterface } from "node:readline";

const CLIP = 4000;
const MAX_ITEMS = 50;

function out(event) {
  process.stdout.write(JSON.stringify(event) + "\n");
}

/** Shorten long strings and big objects so one tool call cannot flood the phone. */
function clip(value, depth = 0) {
  if (typeof value === "string") {
    return value.length > CLIP
      ? value.slice(0, CLIP) + `\n... (${value.length - CLIP} more characters)`
      : value;
  }
  if (Array.isArray(value)) {
    return value.slice(0, MAX_ITEMS).map((v) => clip(v, depth + 1));
  }
  if (value && typeof value === "object") {
    if (depth > 4) return "...";
    return Object.fromEntries(
      Object.entries(value)
        .slice(0, MAX_ITEMS)
        .map(([k, v]) => [k, clip(v, depth + 1)]),
    );
  }
  return value;
}

function textOf(content) {
  if (typeof content === "string") return content;
  if (Array.isArray(content)) {
    return content
      .map((b) => (b && b.type === "text" ? b.text : ""))
      .filter(Boolean)
      .join("\n");
  }
  return "";
}

// ---- prompts: the phone's messages, fed to the SDK as a stream ----

const queue = [];
let waiting = null;
let closed = false;

function push(item) {
  if (waiting) {
    const resolve = waiting;
    waiting = null;
    resolve(item);
  } else {
    queue.push(item);
  }
}

function next() {
  if (queue.length) return Promise.resolve(queue.shift());
  if (closed) return Promise.resolve(null);
  return new Promise((resolve) => {
    waiting = resolve;
  });
}

async function* prompts() {
  for (;;) {
    const text = await next();
    if (text === null) return;
    yield {
      type: "user",
      message: { role: "user", content: text },
      parent_tool_use_id: null,
    };
  }
}

// ---- permission prompts, answered from the phone ----

const pending = new Map();
let counter = 0;
let q = null;

function canUseTool(toolName, input, opts) {
  const id = opts.toolUseID || `perm-${++counter}`;
  return new Promise((resolve) => {
    const finish = (result) => {
      if (!pending.has(id)) return;
      pending.delete(id);
      resolve(result);
    };
    pending.set(id, {
      finish,
      reply(msg) {
        if (!msg.allow) {
          finish({
            behavior: "deny",
            message: msg.message || "Denied from the phone.",
          });
          return;
        }
        let updatedInput = input;
        if (toolName === "AskUserQuestion" && msg.answers) {
          updatedInput = { ...input, answers: msg.answers };
        }
        const updates = [];
        if (msg.always && Array.isArray(opts.suggestions)) {
          // Only for this session: never write rules into settings files.
          for (const s of opts.suggestions) {
            updates.push({ ...s, destination: "session" });
            if (s.type === "setMode") out({ type: "mode", mode: s.mode });
          }
        }
        if (toolName === "ExitPlanMode") {
          const mode = msg.mode === "acceptEdits" ? "acceptEdits" : "default";
          updates.push({ type: "setMode", mode, destination: "session" });
          out({ type: "mode", mode });
        }
        finish({
          behavior: "allow",
          updatedInput,
          ...(updates.length ? { updatedPermissions: updates } : {}),
        });
      },
    });
    out({
      type: "permission",
      id,
      tool: toolName,
      input: clip(input),
      title: opts.title || "",
      subtitle: opts.description || "",
      reason: opts.decisionReason || "",
      path: opts.blockedPath || "",
      can_always: Array.isArray(opts.suggestions) && opts.suggestions.length > 0,
      sub: Boolean(opts.agentID),
    });
    opts.signal?.addEventListener(
      "abort",
      () => {
        if (!pending.has(id)) return;
        out({ type: "permission_cancelled", id });
        finish({ behavior: "deny", message: "Cancelled." });
      },
      { once: true },
    );
  });
}

function denyAll(message, interrupt) {
  for (const [id, p] of [...pending.entries()]) {
    out({ type: "permission_cancelled", id });
    p.finish({ behavior: "deny", message, interrupt });
  }
}

// ---- relaying the session to the host ----

function relay(m) {
  const sub = Boolean(m.parent_tool_use_id);
  if (m.type === "system" && m.subtype === "init") {
    out({
      type: "init",
      session_id: m.session_id,
      model: m.model,
      cwd: m.cwd,
      mode: m.permissionMode,
      version: m.claude_code_version,
      auth: m.apiKeySource,
      mcp: (m.mcp_servers || []).map((s) => s.name),
    });
  } else if (m.type === "assistant") {
    for (const b of m.message?.content || []) {
      if (b.type === "text" && b.text && b.text.trim()) {
        out({ type: "text", text: b.text, sub });
      } else if (b.type === "tool_use") {
        out({ type: "tool", id: b.id, name: b.name, input: clip(b.input), sub });
      }
    }
  } else if (m.type === "user") {
    const content = m.message?.content;
    if (!Array.isArray(content)) return;
    for (const b of content) {
      if (b.type === "tool_result" && b.is_error) {
        out({ type: "tool_error", id: b.tool_use_id, text: clip(textOf(b.content)), sub });
      }
    }
  } else if (m.type === "result") {
    out({
      type: "result",
      ok: m.subtype === "success" && !m.is_error,
      text: m.result || "",
      errors: m.errors || [],
      ms: m.duration_ms,
      turns: m.num_turns,
      cost: m.total_cost_usd,
      session_id: m.session_id,
    });
  }
}

async function start(req) {
  const options = {
    permissionMode: req.mode || "default",
    canUseTool,
    settings: req.settings || {},
    systemPrompt: {
      type: "preset",
      preset: "claude_code",
      ...(req.append ? { append: req.append } : {}),
    },
    stderr: (data) => process.stderr.write(data),
  };
  if (req.cwd) options.cwd = req.cwd;
  if (req.model) options.model = req.model;
  if (req.resume) options.resume = req.resume;
  q = query({ prompt: prompts(), options });
  try {
    for await (const m of q) relay(m);
    out({ type: "closed" });
  } catch (error) {
    out({ type: "fatal", message: error instanceof Error ? error.message : String(error) });
    process.exitCode = 1;
  }
}

function handle(msg) {
  switch (msg.type) {
    case "start":
      if (!q) start(msg);
      break;
    case "user":
      push(String(msg.text || ""));
      break;
    case "permission": {
      const p = pending.get(msg.id);
      if (p) p.reply(msg);
      break;
    }
    case "interrupt":
      denyAll("Stopped from the phone.", true);
      q?.interrupt().catch((e) => out({ type: "warning", message: String(e) }));
      break;
    case "mode":
      q?.setPermissionMode(msg.mode)
        .then(() => out({ type: "mode", mode: msg.mode }))
        .catch((e) => out({ type: "warning", message: String(e) }));
      break;
    case "model":
      q?.setModel(msg.model || undefined).catch((e) =>
        out({ type: "warning", message: String(e) }),
      );
      break;
    default:
      break;
  }
}

const rl = createInterface({ input: process.stdin, crlfDelay: Infinity });
rl.on("line", (line) => {
  let msg;
  try {
    msg = JSON.parse(line);
  } catch {
    return;
  }
  if (msg && typeof msg === "object") handle(msg);
});
rl.on("close", () => {
  closed = true;
  denyAll("The phone session ended.", true);
  if (waiting) {
    const resolve = waiting;
    waiting = null;
    resolve(null);
  }
});
