import ast
import copy
import json
import os
import re

from gnomon.sources._compressed import open_text
from gnomon.sources._util import _texts
from gnomon.config import parse_ts
from gnomon.taxonomy import WRITE_TOOLS, _canon_tool, _canon_input, is_substantive_tool


def _patch_files(text):
    """Parse a *** Begin/End Patch block into PER-FILE churn.

    Returns a list of (new_string, old_string, file_path) -- one entry per
    *** Update/Add/Delete File directive -- so a single apply_patch touching
    several files is attributed to each file separately (not flattened onto the
    first).  Counts '+' lines as additions and '-' lines as deletions, skipping
    header markers (+++, ---, *** , @@) and context lines.  Delete File carries
    no content (churn captured via git_churn instead).
    """
    files = []
    cur = None  # {"path": str, "add": [..], "del": [..]}
    in_patch = False
    for raw in (text or "").splitlines():
        line = raw.rstrip("\r")
        if line == "*** Begin Patch":
            in_patch = True
            continue
        if line == "*** End Patch":
            break
        if not in_patch:
            continue
        # file directive -> start a new file section
        if line.startswith("*** "):
            # rename: re-attribute the current file section to its destination path so
            # churn / iteration depth land on the new path, not the stale original.
            if line.startswith("*** Move to: ") and cur is not None:
                cur["path"] = line[len("*** Move to: "):]
                continue
            for directive in ("Update File: ", "Add File: ", "Delete File: "):
                if line.startswith("*** " + directive):
                    if cur is not None:
                        files.append(cur)
                    cur = {"path": line[len("*** " + directive):], "add": [], "del": []}
                    break
            continue
        if cur is None:
            continue
        if line.startswith("@@"):
            continue
        if line.startswith("+++") or line.startswith("---"):
            continue  # unified-diff file headers, not content
        if line.startswith("+"):
            cur["add"].append(line[1:])
        elif line.startswith("-"):
            cur["del"].append(line[1:])
        # context lines (no prefix) are ignored for churn
    if cur is not None:
        files.append(cur)
    out = []
    for f in files:
        new_s = "\n".join(f["add"]) + ("\n" if f["add"] else "")
        old_s = "\n".join(f["del"]) + ("\n" if f["del"] else "")
        out.append((new_s, old_s, f["path"]))
    return out


def _patch_churn(text):
    """Single-file convenience wrapper over _patch_files: returns the FIRST file's
    (new_string, old_string, file_path), or empties when the patch has no files.
    Multi-file patches should use _patch_files directly (see _codex_events)."""
    files = _patch_files(text)
    return files[0] if files else ("", "", "")


def _codex_mcp_name(namespace, tool):
    """Build a canonical `mcp__<server>__<tool>` name from a Codex namespaced MCP
    call (short `name` + `namespace` like "mcp__supabase_bot__" or
    "mcp__codex_apps__gmail").

    The server segment is taken verbatim from the namespace. NOTE: the namespace
    form may spell a server with underscores where the already-prefixed `name`
    form uses hyphens (e.g. "supabase_bot" vs "supabase-bot"); that difference is
    not reconciled here (underscore<->hyphen is not safely reversible -- many servers
    use underscores legitimately). mcp_calls counting is exact regardless; only
    mcp_servers_distinct may occasionally split one server across the two
    spellings."""
    body = namespace[len("mcp__"):].rstrip("_")
    server_path = "__".join(s for s in body.split("__") if s)
    tool = (str(tool or "")).lstrip("_") or "tool"
    return f"mcp__{server_path}__{tool}" if server_path else f"mcp__{tool}"


class _UnsupportedJsPayload(ValueError):
    """The compositor payload is not in the conservative literal subset we parse."""


_JS_WS_RE = re.compile(r"\s*")
# A quoted string up to its closing quote; a backslash escapes the next character. A
# template literal also stops at an unescaped `${`, which never matches (fail closed).
_JS_STRING_RES = {
    '"': re.compile(r'"(?:\\[\s\S]|[^"\\])*"'),
    "'": re.compile(r"'(?:\\[\s\S]|[^'\\])*'"),
    "`": re.compile(r"`(?:\\[\s\S]|\$(?!\{)|[^`\\$])*`"),
}
_JS_IDENT_RE = re.compile(r"[A-Za-z_$][A-Za-z0-9_$]*")
_JS_NUMBER_RE = re.compile(r"-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?")


def _js_skip_ws(text, index):
    return _JS_WS_RE.match(text, index).end()


_JS_MAX_DEPTH = 64


_JS_TEMPLATE_ESCAPES = {"n": "\n", "t": "\t", "r": "\r", "\\": "\\", "`": "`",
                        "$": "$", "'": "'", '"': '"', "\n": ""}


_JS_TEMPLATE_ESCAPE_RE = re.compile(r"\\([\s\S]?)")


def _js_template_escape(match):
    # A trailing backslash captures "", which is no supported escape either.
    if match.group(1) not in _JS_TEMPLATE_ESCAPES:
        raise _UnsupportedJsPayload()
    return _JS_TEMPLATE_ESCAPES[match.group(1)]


def _js_template_text(body):
    """Decode a template literal body to the string the script passed.

    Only the simple escapes are decoded; any other (\\u, \\x, octal, ...) leaves the
    call unparsed, so a command never pairs on text that differs from what ran.
    """
    return _JS_TEMPLATE_ESCAPE_RE.sub(_js_template_escape, body)


def _js_literal(text, index, variables=None, _depth=0):
    """Parse the small, data-only JS subset used by Codex compositor calls.

    This intentionally rejects expressions, template interpolation, functions, and
    unknown identifiers. Returning no tool is safer than inventing telemetry from an
    executable language we do not evaluate.
    """
    if _depth > _JS_MAX_DEPTH:
        raise _UnsupportedJsPayload()
    variables = variables or {}
    index = _js_skip_ws(text, index)
    if index >= len(text):
        raise _UnsupportedJsPayload()
    ch = text[index]
    if ch in "\"'`":
        # Regex scans from `index` (#176): the character loops they replace were most of
        # the Codex adapter's time. An unterminated string fails closed.
        string = _JS_STRING_RES[ch].match(text, index)
        if string is None:
            raise _UnsupportedJsPayload()
        if ch == "`":
            # A template literal without `${...}` interpolation is a plain string; with
            # interpolation its value is unknown, so it stays unsupported (fail closed).
            return _js_template_text(string.group()[1:-1]), string.end()
        try:
            return ast.literal_eval(string.group()), string.end()
        except Exception as exc:
            raise _UnsupportedJsPayload() from exc
    if ch == "{":
        out = {}
        index = _js_skip_ws(text, index + 1)
        while index < len(text) and text[index] != "}":
            if text[index] in "\"'":
                key, index = _js_literal(text, index, variables, _depth + 1)
            else:
                match = _JS_IDENT_RE.match(text, index)
                if not match:
                    raise _UnsupportedJsPayload()
                key = match.group(0)
                index += len(key)
            index = _js_skip_ws(text, index)
            if index >= len(text) or text[index] != ":":
                raise _UnsupportedJsPayload()
            value, index = _js_literal(text, index + 1, variables, _depth + 1)
            out[str(key)] = value
            index = _js_skip_ws(text, index)
            if index < len(text) and text[index] == ",":
                index = _js_skip_ws(text, index + 1)
                continue
            if index >= len(text) or text[index] != "}":
                raise _UnsupportedJsPayload()
        if index >= len(text):
            raise _UnsupportedJsPayload()
        return out, index + 1
    if ch == "[":
        out = []
        index = _js_skip_ws(text, index + 1)
        while index < len(text) and text[index] != "]":
            value, index = _js_literal(text, index, variables, _depth + 1)
            out.append(value)
            index = _js_skip_ws(text, index)
            if index < len(text) and text[index] == ",":
                index = _js_skip_ws(text, index + 1)
                continue
            if index >= len(text) or text[index] != "]":
                raise _UnsupportedJsPayload()
        if index >= len(text):
            raise _UnsupportedJsPayload()
        return out, index + 1
    number = _JS_NUMBER_RE.match(text, index)
    if number:
        token = number.group(0)
        return (float(token) if any(c in token for c in ".eE") else int(token)), index + len(token)
    ident = _JS_IDENT_RE.match(text, index)
    if ident:
        name = ident.group(0)
        if name in variables:
            return variables[name], index + len(name)
        if name in {"true", "false", "null"}:
            return {"true": True, "false": False, "null": None}[name], index + len(name)
    raise _UnsupportedJsPayload()


# A string runs to its closing quote or the end of the text; a backslash escapes the next
# character, newlines included. A line comment stops before the line break; an unclosed
# block comment runs to the end.
_JS_MASKED_RE = re.compile(
    r"""(["'`])(?:\\[\s\S]?|(?!\1)[^\\])*\1?"""
    r"""|//[^\r\n]*"""
    r"""|/\*[\s\S]*?(?:\*/|\Z)""")


def _js_code_mask(text):
    """Blank strings/comments while preserving offsets for code-only regex scans. One
    regex pass: this runs on every Codex exec compositor call, twice per run (#176)."""
    return _JS_MASKED_RE.sub(lambda match: " " * len(match.group()), text)


_JS_STRUCTURE_RE = re.compile(r"[()\[\]{};]")


def _codex_call_is_unconditional(code, position):
    """Accept eager calls while rejecting conditional or deferred scopes. Only brackets
    and semicolons change the state, so only they are visited (#176)."""
    frames = []
    statement_start = 0
    for structural in _JS_STRUCTURE_RE.finditer(code, 0, position):
        index, char = structural.start(), structural.group()
        if char in "([{":
            blocked = False
            if char == "{":
                statement = code[statement_start:index]
                blocked = bool(re.search(
                    r"\b(?:if|else|for|while|do|switch|function|class|try|"
                    r"catch|finally)\b|=>|&&|\|\|",
                    statement,
                ) or statement.rstrip().endswith(")"))
            frames.append((char, blocked))
        elif char in ")]}":
            opener = {")": "(", "]": "[", "}": "{"}[char]
            if frames and frames[-1][0] == opener:
                frames.pop()
            if char == "}" and not frames:
                statement_start = index + 1
        elif char == ";" and not frames:
            statement_start = index + 1

    if any(blocked for _, blocked in frames):
        return False
    statement = code[statement_start:position]
    return not re.search(
        r"\b(?:if|else|for|while|do|switch|function|class|try|catch|finally)\b"
        r"|=>|&&|\|\|",
        statement,
    )


_YIELDED_SESSION_RX = re.compile(r'"session_id"\s*:\s*(\d+)')


def _completion_belongs(completion, wrapper_index, pair_until, turn_id, wrapper_id,
                        yielded_by, wrapper_commands):
    """Whether a CommandExecution completion can belong to the exec wrapper at
    `wrapper_index`: logged while the wrapper ran (same turn, before its output row) and
    not a process another wrapper left running, or logged later for a process THIS
    wrapper started and reported as still running."""
    reports = yielded_by.get(completion["process_id"])
    if reports:
        # A still-running process is re-reported by every later wrapper that polls it, so
        # the owner is the latest reporter before the completion that actually RAN this
        # command (a polling wrapper never does).
        owners = [(at, call_id) for at, call_id in reports
                  if at < completion["index"]
                  and completion["command"] in wrapper_commands.get(call_id, ())]
        if owners:
            return max(owners)[1] == wrapper_id and completion["index"] > wrapper_index
    return (wrapper_index < completion["index"] < pair_until
            and completion["turn_id"] == turn_id)


_SHELL_NAMES = frozenset(("bash", "sh", "zsh", "dash", "fish", "ksh"))


def _shell_name(program):
    """Program name without directory or `.exe`, for POSIX and Windows-style paths."""
    name = re.split(r"[\\/]", program)[-1].lower()
    return name[:-4] if name.endswith(".exe") else name


def _codex_completion_command(command):
    """The command line a CommandExecution ran, in the shape the nested exec call carries.

    Real rollouts record argv (`["/bin/zsh", "-lc", "<cmd>"]`), while the nested
    `exec_command` call inside the exec script carries the bare `<cmd>` string, so a
    shell `-c`/`-lc` argv is unwrapped to its script argument. Any other shape is kept
    as-is (a string stays a string; other argv lists are joined) and simply fails to pair.
    """
    if isinstance(command, list):
        parts = [str(part) for part in command]
        if (len(parts) >= 3 and parts[-2] in ("-c", "-lc")
                and _shell_name(parts[-3]) in _SHELL_NAMES):
            return parts[-1]
        return " ".join(parts)
    return command


def _codex_exec_tools(script):
    """Recover literal nested tool payloads from a modern Codex exec compositor."""
    code = _js_code_mask(script)
    variables = {}
    for match in re.finditer(r"\b(?:const|let|var)\s+([A-Za-z_$][A-Za-z0-9_$]*)\s*=", code):
        try:
            value, _ = _js_literal(script, match.end(), variables)
        except _UnsupportedJsPayload:
            continue
        variables[match.group(1)] = value

    recovered = []
    for match in re.finditer(r"\btools\.([A-Za-z0-9_]+)\s*\(", code):
        if not _codex_call_is_unconditional(code, match.start()):
            continue
        nested_name = match.group(1)
        try:
            value, end = _js_literal(script, match.end(), variables)
            end = _js_skip_ws(script, end)
            if end >= len(script) or script[end] != ")":
                continue
        except _UnsupportedJsPayload:
            continue
        if nested_name == "apply_patch" and isinstance(value, str):
            recovered.extend(("Edit", {"new_string": new_s, "old_string": old_s,
                                        "file_path": path})
                             for new_s, old_s, path in _patch_files(value))
            continue
        if not isinstance(value, dict):
            continue
        if nested_name.startswith("mcp__"):
            recovered.append((nested_name, value))
            continue
        recovered.append(_codex_tool({"type": "function_call", "name": nested_name,
                                      "arguments": json.dumps(value)}))
    return recovered


def is_native_codex_subagent(source, ev):
    """Whether an event comes from a Codex rollout that Codex started on its own: a
    `thread_spawn` subagent or a guardian. Every event of such a rollout carries
    `isSidechain: True`, which `_codex_events` sets from its
    `session_meta.source.subagent`.
    Scoring and preflight both use this, so they count the same sessions."""
    return source == "codex" and ev.get("isSidechain") is True


class CodexSessionRoles:
    """Which Codex session ids are only native subagents. A forked subagent replays its
    parent's session_meta last, so its events carry the parent's id; an id is a subagent
    only when it never shows up outside a subagent rollout. Preflight and scoring feed
    every Codex event with a session id to `observe`, so they drop the same ids."""

    def __init__(self):
        self._subagent = set()
        self._root = set()

    def observe(self, source, ev):
        # Keyed on the raw sessionId, the id Accumulator.observe counts; a malformed
        # line is skipped there too.
        sid = ev.get("sessionId")
        if source != "codex" or not sid or ev.get("__bad__"):
            return
        (self._subagent if is_native_codex_subagent(source, ev) else self._root).add(sid)

    def subagent_only(self):
        return self._subagent - self._root


def _codex_tool(p, rollout_exec_tools=None):
    """Map a Codex tool/function call to a Claude-shaped (name, input) tool_use."""
    pt = p.get("type")
    if pt == "web_search_call":
        return "WebSearch", {}
    name = p.get("name") or pt or "tool"
    # custom_tool_call carries data in payload.input rather than arguments.  Modern
    # Codex wraps shell/MCP calls in the `exec` compositor, so recover the nested
    # canonical tool instead of treating every compositor call as unknown.
    if pt == "custom_tool_call" and name == "apply_patch":
        raw_patch = p.get("input") or ""
        new_s, old_s, fpath = _patch_churn(raw_patch)
        return "Edit", {"new_string": new_s, "old_string": old_s, "file_path": fpath}
    if pt == "custom_tool_call" and name == "exec":
        script = str(p.get("input") or "")
        parse_exec_tools = (_codex_exec_tools if rollout_exec_tools is None
                            else rollout_exec_tools)
        nested = parse_exec_tools(script)
        if nested:
            return nested[0]
        return "exec", {}
    try:
        args = json.loads(p.get("arguments") or "{}")
    except Exception:
        args = {}
    if not isinstance(args, dict):
        args = {}
    # MCP calls: either the name is already prefixed (mcp__server__tool -- kept as-is)
    # or it's a short name under an mcp__ namespace (reclassified here so it counts as
    # MCP, not native). Checked before the builtin-name branches so an MCP tool named
    # like a builtin (e.g. "create_file") isn't mis-mapped to Edit.
    if isinstance(name, str) and name.startswith("mcp__"):
        return name, args
    ns = p.get("namespace")
    if isinstance(ns, str) and ns.startswith("mcp__"):
        return _codex_mcp_name(ns, name), args
    if str(name).lower().replace("-", "_").rsplit(".", 1)[-1] in {
            "spawn_agent", "delegate", "dispatch_agent", "followup_task", "send_input",
            "send_message"}:
        return "Agent", args
    if pt == "local_shell_call" or name in ("exec_command", "shell", "local_shell", "bash"):
        command = args.get("cmd") or args.get("command") or p.get("action") or ""
        if isinstance(command, list):
            command = " && ".join(str(part) for part in command)
        elif not isinstance(command, str):
            command = str(command)
        return "Bash", {"command": command}
    if name in ("apply_patch", "patch", "edit_file", "write_file", "create_file"):
        return "Edit", {"new_string": args.get("patch") or args.get("content") or "",
                        "old_string": "", "file_path": args.get("path") or args.get("file") or ""}
    if name == "update_plan":          # Codex's plan tool ~ Claude's TodoWrite
        return "TodoWrite", args
    if name == "write_stdin":          # input to a running shell ~ BashOutput interaction
        return "BashOutput", {}
    return name, args


def _codex_is_injected(text):
    """True for Codex tooling wrappers (environment context, project instructions, turn
    notices, and the boot 'whats 2+2?' probe) that are sent as `user` messages but are
    NOT human prompts. Real task wrappers like <task> are NOT injected."""
    if not text:
        return False
    s = text.lstrip()
    if s.startswith(("<environment_context", "<user_instructions", "<turn_aborted")):
        return True
    if s.startswith("# AGENTS.md instructions for"):
        return True
    if s.rstrip().lower() in ("whats 2+2?", "what's 2+2?", "whats 2 + 2?"):
        return True
    return False


def _codex_events(fp, codex_exec_links=None):
    rows = []
    try:
        with open_text(fp) as handle:
            for line in handle:
                line = line.strip()
                if line:
                    try:
                        obj = json.loads(line)
                    except Exception:
                        continue
                    if isinstance(obj, dict):
                        rows.append(obj)
    except Exception:
        return
    # Compositor scripts recur across rollout passes. Keep parsed payloads local to
    # this rollout and copy at each access because downstream event construction may
    # mutate tool inputs (for example, to attach routing identities).
    exec_tools_cache = {}

    def rollout_exec_tools(script):
        if script not in exec_tools_cache:
            exec_tools_cache[script] = _codex_exec_tools(script)
        return copy.deepcopy(exec_tools_cache[script])

    call_outputs = {}
    exec_turns = {}
    current_turn = None
    for index, ev in enumerate(rows):
        payload = ev.get("payload") or {}
        if ev.get("type") == "turn_context":
            current_turn = payload.get("turn_id")
        exec_turns[index] = current_turn

    command_completions = []
    for index, ev in enumerate(rows):
        payload = ev.get("payload") or {}
        if ev.get("type") == "event_msg" and payload.get("type") == "item_completed":
            item = payload.get("item") or {}
            if item.get("type") == "CommandExecution":
                command_completions.append({
                    "index": index, "turn_id": payload.get("turn_id"),
                    "command": _codex_completion_command(item.get("command")),
                    "exit_code": item.get("exit_code"),
                    "process_id": str(item.get("process_id")) if item.get("process_id") else None,
                    "used": False,
                })
    # A command still running when its exec wrapper reports (Codex's yield limit) is left
    # in the background: the wrapper output carries `"session_id": N` and the command's
    # completion arrives later with `process_id` N. Map each such process to its wrapper.
    yielded_by = {}
    for index, ev in enumerate(rows):
        payload = ev.get("payload") or {}
        if (ev.get("type") == "response_item"
                and payload.get("type") == "custom_tool_call_output"):
            out = payload.get("output")
            text = out if isinstance(out, str) else " ".join(
                str(part.get("text") or "") for part in out or [] if isinstance(part, dict))
            for process_id in _YIELDED_SESSION_RX.findall(text):
                yielded_by.setdefault(process_id, []).append((index, payload.get("call_id")))
    exec_shell_calls = {}     # wrapper row index -> its nested shell calls
    wrapper_commands = {}     # wrapper call_id -> the shell commands it ran
    for index, ev in enumerate(rows):
        payload = ev.get("payload") or {}
        if (ev.get("type") == "response_item" and payload.get("type") == "custom_tool_call"
                and payload.get("name") == "exec"):
            nested = rollout_exec_tools(str(payload.get("input") or ""))
            exec_shell_calls[index] = [(name, inp) for name, inp in nested if name == "Bash"]
            wrapper_commands[payload.get("call_id")] = {
                inp.get("command") for _, inp in exec_shell_calls[index]}
    exec_results = {}
    for index, ev in enumerate(rows):
        payload = ev.get("payload") or {}
        if index not in exec_shell_calls:
            continue
        shell_calls = exec_shell_calls[index]
        if not shell_calls:
            continue
        wrapper_id = payload.get("call_id")
        output_index, output = next(
            ((offset, (row.get("payload") or {}).get("output"))
             for offset, row in enumerate(rows[index + 1:], start=index + 1)
             if row.get("type") == "response_item"
             and (row.get("payload") or {}).get("type") == "custom_tool_call_output"
             and (row.get("payload") or {}).get("call_id") == wrapper_id), (None, None))
        # A nested command normally completes before its wrapper reports, so in-span
        # completions (between the wrapper and its own output row) can belong to it; a
        # later one only when this wrapper left that process running (see
        # _completion_belongs). Without the bound a call whose completion is missing
        # (killed, timed out) would take the completion of the same command in a LATER
        # wrapper of the turn.
        pair_until = output_index if output_index is not None else len(rows)
        matched_indices = []
        unmatched_calls = 0
        for name, inp in shell_calls:
            command = inp.get("command")
            # Greedy, in rollout order: the first unused completion of the same command
            # that belongs to this wrapper. A completion without an integer exit code
            # (killed, timed out, still running) carries no outcome, so it never pairs and
            # the call stays unresolved rather than being read as a failure.
            match = next((completion for completion in command_completions
                          if not completion["used"]
                          and _completion_belongs(completion, index, pair_until,
                                                  exec_turns.get(index), wrapper_id,
                                                  yielded_by, wrapper_commands)
                          and completion["command"] == command
                          and isinstance(completion["exit_code"], int)
                          and not isinstance(completion["exit_code"], bool)), None)
            if match is not None:
                match["used"] = True
                matched_indices.append((match["index"], match["exit_code"] != 0))
            else:
                unmatched_calls += 1
        # The wrapper's first output line is "Script completed" / "Script failed", followed
        # by timing and the script's output, so match the prefix rather than the whole text.
        failed_wrapper = (isinstance(output, str) and output.startswith("Script failed") or
                          isinstance(output, list) and any(
                              isinstance(part, dict)
                              and str(part.get("text") or "").startswith("Script failed")
                              for part in output))
        # Every nested call shares the wrapper's call_id, so the accumulator can hold only
        # ONE outcome for all of them. Emit a single aggregated result: an error if any
        # nested shell call failed (or the wrapper failed), success only when every nested
        # shell call was paired and exited 0. A wrapper with an unpaired call and no failure
        # stays unresolved -- the fail-closed behaviour from before this change.
        # The main loop yields a row's results BEFORE processing that row, so the result is
        # anchored strictly after the wrapper's own tool_use: at the last paired completion,
        # else at the wrapper's output row. One of the two always exists when a result is
        # emitted (a failed wrapper has an output row; a success needs a paired completion).
        result_index = max((i for i, _ in matched_indices), default=output_index)
        if failed_wrapper or any(is_error for _, is_error in matched_indices):
            exec_results.setdefault(result_index, []).append((wrapper_id, True))
        elif matched_indices and not unmatched_calls:
            exec_results.setdefault(result_index, []).append((wrapper_id, False))

    for ev in rows:
        payload = ev.get("payload") or {}
        if (ev.get("type") == "response_item"
                and payload.get("type") == "function_call_output"
                and payload.get("call_id")):
            output = payload.get("output")
            if isinstance(output, str):
                try:
                    output = json.loads(output)
                except Exception:
                    output = None
            if isinstance(output, dict):
                call_outputs[payload["call_id"]] = output

    sid = os.path.basename(fp).split(".")[0]
    cwd = None
    parent_tid = None            # parent_thread_id when this session was spawned as a subagent
    native_parent = None         # parent_thread_id of a thread_spawn subagent (not codex exec)
    guardian_child = False       # system guardian sessions are authoritative sidechains
    child_identity_invalid = False
    agent_path = None            # stable collaboration identity for reused child threads
    child_ts = None              # representative timestamp of THIS (child) session
    originator = None            # from the FIRST session_meta: who launched this rollout
    first_meta_id = None
    for ev in rows:                       # first pass: session id + working dir + subagent parent
        p = ev.get("payload") or {}
        # Remember a usable child timestamp so the synthetic fan-out Agent event can be
        # stamped (undated events are dropped by every windowed run). Prefer the earliest.
        _ets = ev.get("timestamp")
        if _ets and child_ts is None:
            child_ts = _ets
        if ev.get("type") == "session_meta":
            if first_meta_id is None:
                originator = p.get("originator")
                first_meta_id = p.get("id") or sid
            sid = p.get("id") or sid
            cwd = p.get("cwd") or cwd
            # thread_spawn means this session was launched as a delegate.
            src = p.get("source")
            if isinstance(src, dict) and "subagent" in src:
                sub = src.get("subagent")
                spawn = sub.get("thread_spawn") if isinstance(sub, dict) else None
                parent = spawn.get("parent_thread_id") if isinstance(spawn, dict) else None
                if isinstance(parent, str) and parent.strip():
                    parent_tid = native_parent = parent
                    agent_path = spawn.get("agent_path") or agent_path
                elif isinstance(sub, dict) and sub.get("other") == "guardian":
                    guardian_child = True
                else:
                    child_identity_invalid = True
        elif ev.get("type") == "response_item" and p.get("type") == "function_call":
            try:
                a = json.loads(p.get("arguments") or "{}")
                cwd = cwd or (a.get("workdir") if isinstance(a, dict) else None)
            except Exception:
                pass
    # A codex_exec rollout linked to the Claude Bash call that launched it is that call's
    # child. The pre-scan keys it and an orphan worker by its FIRST session_meta id (a
    # forked rollout replays later metas), so both keep that id; every other rollout
    # keeps the last-meta id it always had.
    if originator == "codex_exec" and codex_exec_links is not None:
        linked_parent = codex_exec_links.children.get(first_meta_id)
        if linked_parent:
            sid = first_meta_id
            parent_tid = linked_parent[0]
        elif first_meta_id in getattr(codex_exec_links, "orphans", ()):
            sid = first_meta_id
    base = {"sessionId": sid, "cwd": cwd,
            "isSidechain": (
                None if child_identity_invalid else bool(parent_tid or guardian_child))}
    if native_parent and not child_identity_invalid:
        # The scorer files a spawned agent's ordered facts under its parent session.
        base["codexParentThreadId"] = native_parent
        if first_meta_id and first_meta_id != sid:
            # A forked agent's events carry the id it replays; agents it spawns name
            # its own thread id, which the scorer needs to trace them to the root.
            base["codexThreadId"] = first_meta_id

    if parent_tid:
        # A reused Codex thread can contain multiple turns. Attribute tools and
        # lifecycle to the exact turn_context.turn_id instead of letting any old
        # task_complete/turn_aborted contaminate the whole child file.
        turns = {}
        current_turn = None
        missing_turn_identity = False
        for ev in rows:
            payload = ev.get("payload") or {}
            if ev.get("type") == "turn_context":
                current_turn = payload.get("turn_id")
                if current_turn:
                    turn = turns.setdefault(current_turn, {
                        "model": None, "timestamp": ev.get("timestamp"),
                        "substantive_calls": 0, "writes": 0,
                        "lifecycle": None, "ambiguous_lifecycle": False,
                    })
                    turn["model"] = payload.get("model") or turn["model"]
                else:
                    missing_turn_identity = True
                continue
            if ev.get("type") == "event_msg" and payload.get("type") in {
                    "task_complete", "turn_aborted"}:
                turn_id = payload.get("turn_id")
                if not turn_id:
                    missing_turn_identity = True
                    continue
                turn = turns.setdefault(turn_id, {
                    "model": None, "timestamp": ev.get("timestamp"),
                    "substantive_calls": 0, "writes": 0,
                    "lifecycle": None, "ambiguous_lifecycle": False,
                })
                lifecycle = "completed" if payload.get("type") == "task_complete" else "aborted"
                if turn["lifecycle"] not in (None, lifecycle):
                    turn["ambiguous_lifecycle"] = True
                turn["lifecycle"] = lifecycle
                continue
            if ev.get("type") != "response_item" or not current_turn:
                continue
            pt = payload.get("type")
            if pt not in {"function_call", "local_shell_call", "custom_tool_call",
                          "web_search_call"}:
                continue
            if pt == "custom_tool_call" and payload.get("name") == "exec":
                tools = rollout_exec_tools(str(payload.get("input") or ""))
                if not tools:
                    tools = [_codex_tool(payload, rollout_exec_tools)]
            else:
                tools = [_codex_tool(payload, rollout_exec_tools)]
            turn = turns[current_turn]
            for name, _ in tools:
                if is_substantive_tool(name):
                    turn["substantive_calls"] += 1
                if name in WRITE_TOOLS:
                    turn["writes"] += 1

        for turn_id, turn in turns.items():
            lifecycle_known = bool(turn["lifecycle"] and not turn["ambiguous_lifecycle"])
            yield {**base, "type": "routing_link",
                   "timestamp": turn.get("timestamp") or child_ts,
                   "routing": {"provider": "openai", "parent_session": parent_tid,
                               "child_session": sid, "turn_id": turn_id,
                               "delegation_identity": agent_path or sid,
                               "child_model": turn.get("model"),
                               "completed": turn["lifecycle"] == "completed"
                                            and lifecycle_known,
                               "aborted": turn["lifecycle"] == "aborted"
                                          and lifecycle_known,
                               "lifecycle_known": lifecycle_known,
                               "substantive_calls": turn["substantive_calls"],
                               "writes": turn["writes"]}}
        if missing_turn_identity or not turns:
            yield {**base, "type": "routing_link", "timestamp": child_ts,
                   "routing": {"provider": "openai", "parent_session": parent_tid,
                               "child_session": sid, "turn_id": None,
                               "delegation_identity": agent_path or sid,
                               "child_model": None, "completed": False,
                               "aborted": False, "lifecycle_known": False,
                               "substantive_calls": 0, "writes": 0}}

    model = None
    # token_count carries cumulative total_token_usage. In mixed-model sessions we
    # snapshot totals on each model switch and credit the delta to the prior active
    # model. We also bucket each delta by the calendar month of the token event that
    # produced it, so a thread spanning a month boundary books its tokens in the
    # right months instead of dumping them all in the session's last month.
    _TOK_FIELDS = ("input_tokens", "cached_input_tokens", "output_tokens", "reasoning_output_tokens")
    model_tok = {}                   # (model, monthKey) -> {field: tokens}
    bucket_ts = {}                   # (model, monthKey) -> last token ts seen in that bucket
    base_total = {f: 0 for f in _TOK_FIELDS}   # cumulative at the last flush
    cur_total = None                 # latest cumulative snapshot
    cur_month = None                 # monthKey of the latest cumulative snapshot
    last_token_ts = None             # raw ts of the latest cumulative snapshot

    def _month_of(ts):
        dt = parse_ts(ts)
        return dt.strftime("%Y-%m") if dt is not None else None

    def _flush_model(mdl):
        # Credit the delta accumulated since the last flush to (model, month) of the
        # most recent snapshot, then advance the baseline.
        if mdl is None or cur_total is None:
            return
        key = (mdl, cur_month)
        acc = model_tok.setdefault(key, {f: 0 for f in _TOK_FIELDS})
        for f in _TOK_FIELDS:
            acc[f] += max(cur_total[f] - base_total[f], 0)
        if last_token_ts is not None:
            bucket_ts[key] = last_token_ts
        for f in _TOK_FIELDS:
            base_total[f] = cur_total[f]

    for row_index, ev in enumerate(rows):
        # the active model lives in turn_context (e.g. "gpt-5.4"), not on the
        # response items -- track it as we stream so assistant turns carry it and
        # Codex usage shows up in the Model mix instead of reading as model-less
        if ev.get("type") == "turn_context":
            new_model = (ev.get("payload") or {}).get("model") or model
            if new_model != model:
                _flush_model(model)   # close out the previous model's delta
                model = new_model
            continue
        for tool_use_id, is_error in exec_results.get(row_index, []):
            yield {**base, "type": "user", "timestamp": ev.get("timestamp"),
                   "message": {"role": "user", "content": [{
                       "type": "tool_result", "tool_use_id": tool_use_id,
                       "is_error": is_error}]}}
        # token_count arrives as event_msg, not response_item.
        if ev.get("type") == "event_msg":
            p_em = ev.get("payload") or {}
            if p_em.get("type") == "token_count":
                info = p_em.get("info") or {}
                ttu = info.get("total_token_usage")
                if isinstance(ttu, dict) and ttu.get("total_tokens"):
                    new_month = _month_of(ev.get("timestamp"))
                    # When the running total crosses into a new calendar month, flush the
                    # delta accrued so far to the prior month before adopting the new one.
                    if cur_total is not None and new_month != cur_month:
                        _flush_model(model)
                    cur_total = {f: int(ttu.get(f) or 0) for f in _TOK_FIELDS}
                    cur_month = new_month
                    last_token_ts = ev.get("timestamp")
            continue
        if ev.get("type") != "response_item":
            continue
        ts = ev.get("timestamp")
        p = ev.get("payload") or {}
        pt = p.get("type")
        if pt == "message":
            role = p.get("role")
            text = _texts(p.get("content"))
            if role == "user" and text and not _codex_is_injected(text):
                yield {**base, "type": "user", "timestamp": ts,
                       "message": {"role": "user", "content": text}}
            elif role == "assistant":
                yield {**base, "type": "assistant", "timestamp": ts,
                       "message": {"role": "assistant", "model": model,
                                   "content": [{"type": "text", "text": text}] if text else []}}
            # developer/system messages are tooling, not human prompts -> skipped
        elif pt == "reasoning":
            yield {**base, "type": "assistant", "timestamp": ts,
                   "message": {"role": "assistant", "model": model,
                               "content": [{"type": "thinking",
                                            "thinking": _texts(p.get("content")) or p.get("summary") or ""}]}}
        elif pt in ("function_call", "local_shell_call", "custom_tool_call", "web_search_call"):
            # One apply_patch can touch several files. Emit one Edit per file so
            # churn and iteration depth are attributed correctly.
            if pt == "custom_tool_call" and p.get("name") == "apply_patch":
                for new_s, old_s, fpath in _patch_files(p.get("input") or ""):
                    yield {**base, "type": "assistant", "timestamp": ts,
                           "message": {"role": "assistant", "model": model,
                                       "content": [{"type": "tool_use", "name": "Edit",
                                                    "input": {"new_string": new_s, "old_string": old_s,
                                                              "file_path": fpath}}]}}
            else:
                nested_tools = (rollout_exec_tools(str(p.get("input") or ""))
                                if pt == "custom_tool_call" and p.get("name") == "exec"
                                else [_codex_tool(p, rollout_exec_tools)])
                for name, inp in nested_tools or [("exec", {})]:
                    if name == "Agent":
                        inp = dict(inp)
                        result = call_outputs.get(p.get("call_id")) or {}
                        identity = (result.get("agent_id") or result.get("task_name")
                                    or inp.get("target") or inp.get("task_name"))
                        if identity:
                            inp["_routing_identity"] = identity
                        if result.get("submission_id"):
                            inp["_routing_turn_id"] = result["submission_id"]
                    yield {**base, "type": "assistant", "timestamp": ts,
                           "message": {"role": "assistant", "model": model,
                                       "content": [{"type": "tool_use", "name": name,
                                                    "input": inp, "id": p.get("call_id")}]}}
        elif pt == "function_call_output":
            out = p.get("output")
            # Codex records this output as either a dict or a JSON string (see the
            # call_outputs builder above), so parse the string form before reading
            # `success` — otherwise a string `{"success": false}` reads as no error
            # and a FAILED shell test would inflate verification coverage.
            if isinstance(out, str):
                try:
                    out = json.loads(out)
                except Exception:
                    out = None
            success = out.get("success") if isinstance(out, dict) else None
            tool_result = {"type": "tool_result", "tool_use_id": p.get("call_id")}
            if isinstance(success, bool):
                tool_result["is_error"] = not success
            # F7 correlation id: thread the same `call_id` that links this output
            # back to its originating tool_use (see call_outputs above), so the
            # accumulator's corpus-lifetime success map can resolve a Codex shell
            # test's outcome exactly like it already does for Claude's tool_use_id.
            yield {**base, "type": "user", "timestamp": ts,
                   "message": {"role": "user",
                               "content": [tool_result]}}

    # Close out final model delta, then emit one synthetic usage event per
    # (model, month) so mixed-model sessions split correctly in model mix AND
    # month-spanning threads attribute tokens to the right calendar month. Each
    # event is stamped with a timestamp inside its month (the last token ts seen
    # there) so the main loop buckets it correctly. Map Codex fields to Claude shape:
    #   input  = input_tokens - cached_input_tokens  (non-cached portion)
    #   cache_read = cached_input_tokens
    #   output = output_tokens + reasoning_output_tokens
    _flush_model(model)
    for (mdl, _mkey), acc in model_tok.items():
        if not mdl or not any(acc.values()):
            continue
        cached = acc["cached_input_tokens"]
        usage = {
            "input_tokens": max(acc["input_tokens"] - cached, 0),
            "output_tokens": acc["output_tokens"] + acc["reasoning_output_tokens"],
            "cache_read_input_tokens": cached,
            "cache_creation_input_tokens": 0,
        }
        ts = bucket_ts.get((mdl, _mkey), last_token_ts)
        yield {**base, "type": "assistant", "timestamp": ts,
               "__codex_usage__": True,
               "message": {"role": "assistant", "model": mdl, "usage": usage, "content": []}}
