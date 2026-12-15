"""Pre-scan Claude and Codex transcripts to resolve codex exec child rollouts."""

import bisect
import json
import os
import re
import shlex
from dataclasses import dataclass
from datetime import datetime, timezone
from types import MappingProxyType

from gnomon.sources._compressed import open_text
from gnomon.sources.codex import _SHELL_NAMES, _codex_is_injected, _shell_name
from gnomon.taxonomy import memoize_text


def _notification_tag(text, tag):
    match = re.search(rf"<{re.escape(tag)}>(.*?)</{re.escape(tag)}>", text or "", re.DOTALL)
    return match.group(1).strip() if match else None


def _timestamp(value):
    """Parse an ISO timestamp as UTC-aware, so naive and aware rows stay comparable."""
    if not value or not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _rows(fp):
    try:
        with open_text(fp, encoding="utf-8") as handle:
            for line in handle:
                try:
                    row = json.loads(line)
                except (ValueError, TypeError):
                    continue
                if isinstance(row, dict):
                    yield row
    except OSError:
        return


def _strip_shell_comments(command):
    # Bash comments (unquoted word starting with `#`, to the newline), dropped from the
    # raw text: posix shlex removes quotes, after which `"#x"` would look like one.
    out, quote, comment = [], None, False
    for index, ch in enumerate(command):
        if comment:
            comment = ch != "\n"
            if comment:
                continue
        elif quote:
            quote = None if ch == quote else quote
        elif ch in "'\"":
            quote = ch
        elif ch == "#" and (index == 0 or command[index - 1] in " \t\n;&|("):
            comment = True
            continue
        out.append(ch)
    return "".join(out)


def _shell_tokens(command):
    try:
        lexer = shlex.shlex(_strip_shell_comments(command), posix=True,
                            punctuation_chars=";&|\n")
        lexer.whitespace_split = True
        # Newlines delimit shell commands unless quoted; shlex otherwise treats them
        # like spaces. Comments are stripped beforehand: shlex's own commenter would
        # also swallow the newline and treat `#` inside a word as a comment, unlike bash.
        lexer.whitespace = " \t\r"
        lexer.commenters = ""
        return list(lexer)
    except (TypeError, ValueError):
        return []


def _commands(command):
    """The token lists of each command in a shell line. Each call gets fresh lists; the
    parse itself is cached per command (#176)."""
    for segment in _command_tuples(command):
        yield list(segment)


@memoize_text()
def _command_tuples(command):
    return tuple(tuple(segment) for segment in _parse_commands(command))


def _parse_commands(command):
    tokens = _shell_tokens(command)
    segment = []
    for token in tokens + ["\n"]:
        if token and set(token) <= {";", "&", "|", "\n"}:
            if segment:
                yield segment
            segment = []
        else:
            segment.append(token)


def _resolve_dir(target, base):
    """A literal directory resolved against `base`; False when it cannot be resolved."""
    if target in ("$PWD", "${PWD}"):
        target = base
    if not target or "$" in target or "`" in target:
        return False
    target = os.path.expanduser(target)
    if not os.path.isabs(target):
        if not base:
            return False
        target = os.path.join(base, target)
    return os.path.normpath(os.path.abspath(target))


def _cd(args, base):
    """The directory after `cd ARGS` from `base`, or None when it cannot be resolved."""
    while args and args[0] in ("-P", "-L", "-e", "-@"):
        args = args[1:]
    if args and args[0] == "--":
        args = args[1:]
    if args and args[0] == "-":      # previous directory: not in the transcript
        return None
    return _resolve_dir(args[0] if args else os.path.expanduser("~"), base) or None


def _codex_cwd(command, session_cwd):
    """The directory `codex exec` runs in: a resolved path, or None when unknown.

    Follows `cd DIR` segments that run before the launching segment, then applies that
    segment's own `-C/--cd` argument. Any unresolvable step (a shell variable other than
    $PWD, a command shlex cannot split) makes the target unknown, so linking falls back
    to the time window alone."""
    base = (os.path.normpath(os.path.abspath(session_cwd)) if session_cwd else None)
    segments = list(_commands(command))
    if not segments:
        return None
    for segment in segments:
        if segment[0] == "cd":
            base = _cd(segment[1:], base)
            if base is None:
                return None
            continue
        if not _codex_invocation(segment):
            continue
        for i, arg in enumerate(segment):
            if arg in ("-C", "--cd") and i + 1 < len(segment):
                return _resolve_dir(segment[i + 1], base) or None
            if arg.startswith("--cd="):
                return _resolve_dir(arg.split("=", 1)[1], base) or None
            if arg.startswith("-C") and len(arg) > 2:
                return _resolve_dir(arg[2:], base) or None
        return base
    return None


@dataclass(frozen=True)
class CodexExecLinkIndex:
    children: object
    linked_calls: frozenset
    # Unlinked codex_exec rollouts with exactly one genuine prompt: workers whose parent
    # is unknown (S7b). They leave per-session denominators; their tools still count.
    orphans: frozenset = frozenset()

    @classmethod
    def empty(cls):
        return cls(MappingProxyType({}), frozenset())


def _dict(value):
    return value if isinstance(value, dict) else {}


# Shell options that consume the next word, so it is not the script path.
_SHELL_OPTIONS_WITH_VALUE = {"-o", "+o", "-O", "+O", "--rcfile", "--init-file"}


def _script_operand(tokens):
    """The script path a command word runs: `bash|sh|zsh [opts] PATH`, `source PATH`,
    `. PATH`, or a path executed directly (`./run.sh`). None for anything else,
    including an inline `-c` script."""
    head = tokens[0]
    if head in ("source", "."):
        return tokens[1] if len(tokens) > 1 else None
    if _shell_name(head) in _SHELL_NAMES:
        args = tokens[1:]
        while args and args[0][:1] in ("-", "+"):
            option = args[0]
            if option == "--":
                args = args[1:]
                break
            if option[:2] != "--" and "c" in option[1:]:
                return None                  # -c / -lc / -ec: the script is inline
            args = args[2:] if option in _SHELL_OPTIONS_WITH_VALUE else args[1:]
        return args[0] if args else None
    return head if "/" in head else None


def _launched_scripts(command, cwd):
    """Every script a shell command runs, as (path, directory it runs in). Follows
    `cd DIR` segments like `_codex_cwd`; a path that cannot be resolved is skipped."""
    base = os.path.normpath(os.path.abspath(cwd)) if cwd else None
    scripts = []
    for segment in _commands(command):
        tokens = _strip_launch_prefix(segment)
        if not tokens:
            continue
        if tokens[0] == "cd":
            base = _cd(tokens[1:], base)
            continue
        operand = _script_operand(tokens)
        path = _resolve_dir(operand, base) if operand else False
        if path:
            scripts.append((path, base))
    return scripts


def _launch_capacity(text):
    """How many codex exec children one call may own: one per literal launch, unbounded
    when a shell loop repeats it."""
    segments = list(_commands(text))
    if any(_starts_loop(part) for part in segments):
        return float("inf")
    return max(1, sum(1 for part in segments if _codex_invocation(part)))


def _starts_loop(tokens):
    """Whether a shell command starts a loop. A loop keyword counts only as a command
    word (after control words, a subshell or a brace, or inside `sh -c`), never inside
    a quoted prompt."""
    words = list(tokens)
    while words and words[0] in {"then", "do", "else", "!", "{", "("}:
        words = words[1:]
    if words and words[0].startswith(("(", "{")):
        words = [words[0].lstrip("({"), *words[1:]]
    if not words:
        return False
    if words[0] in {"for", "while", "until"}:
        return True
    if _shell_name(words[0]) in _SHELL_NAMES and "-c" in words[1:-1]:
        script = words[words.index("-c", 1) + 1]
        return any(_starts_loop(part) for part in _commands(script))
    return False


def _apply_edit(body, old, new):
    """Apply one Edit to the replayed body. The transcript only holds what this session
    wrote, so an `old_string` from content written earlier is usually missing; appending
    `new_string` keeps the launch lines the parent added, which is all linking needs.
    A malformed edit (non-string strings) leaves the body unchanged."""
    if not isinstance(old, str) or not isinstance(new, str):
        return body
    if old and old in body:
        return body.replace(old, new, 1)
    return body + new


def _replayed_file_body(name, tool_input, prior):
    """The file body after one Write/Edit/MultiEdit call, or None when the call does not
    write a file. `prior` is the body replayed so far, None when the path is unknown."""
    if name == "Write":
        return tool_input.get("content")
    if prior is None:
        return None
    if name == "Edit":
        return _apply_edit(prior, tool_input.get("old_string", ""),
                           tool_input.get("new_string", ""))
    if name == "MultiEdit":
        body = prior
        edits = tool_input.get("edits")
        for edit in edits if isinstance(edits, list) else ():
            if isinstance(edit, dict):
                body = _apply_edit(body, edit.get("old_string", ""), edit.get("new_string", ""))
        return body
    return None


def _heredoc_scripts(command, cwd):
    """Extract simple `cat > path <<EOF` script bodies from a recorded Bash call."""
    pattern = re.compile(
        r"\bcat\s+>\s*(?P<path>[^\s;|&]+)\s+<<-?\s*['\"]?(?P<tag>[A-Za-z_][A-Za-z0-9_]*)['\"]?\s*\n"
        r"(?P<body>.*?)\n\s*(?P=tag)(?:\n|$)", re.DOTALL)
    for match in pattern.finditer(command):
        path = _resolve_dir(match.group("path"), cwd)
        if path:
            yield path, match.group("body")


def _scan_claude(fp, calls):
    """Collect this transcript's Bash calls that launch `codex exec`, with their window."""
    per_tool = {}
    rows = list(_rows(fp))
    session_cwds = {row.get("sessionId"): row.get("cwd") for row in rows
                    if isinstance(row.get("sessionId"), str) and isinstance(row.get("cwd"), str)}
    ordered_rows = sorted(enumerate(rows), key=lambda pair: (
        _timestamp(pair[1].get("timestamp")).timestamp()
        if _timestamp(pair[1].get("timestamp")) else float("inf"), pair[0]))
    written_scripts = {}
    for _, row in ordered_rows:
        sid = row.get("sessionId")
        ts = _timestamp(row.get("timestamp"))
        content = _dict(row.get("message")).get("content")
        if row.get("type") == "assistant" and isinstance(content, list):
            base_cwd = row.get("cwd") if isinstance(row.get("cwd"), str) else session_cwds.get(sid)
            existing = written_scripts.setdefault(sid, {})
            for write_block in content:
                if not isinstance(write_block, dict) or write_block.get("type") != "tool_use":
                    continue
                write_name, write_input = write_block.get("name"), _dict(write_block.get("input"))
                write_path = write_input.get("file_path")
                resolved = _resolve_dir(write_path, base_cwd) if isinstance(write_path, str) else None
                body = _replayed_file_body(
                    write_name, write_input, existing.get(resolved, "") if resolved else None)
                if resolved and isinstance(body, str):
                    existing[resolved] = body
                if write_name == "Bash" and isinstance(write_input.get("command"), str):
                    for heredoc_path, heredoc_body in _heredoc_scripts(write_input["command"], base_cwd):
                        existing[heredoc_path] = heredoc_body
            for block in content:
                if not isinstance(block, dict) or block.get("type") != "tool_use":
                    continue
                if block.get("name") != "Bash":
                    continue
                command = _dict(block.get("input")).get("command", "")
                if not isinstance(command, str):
                    continue
                session_cwd = row.get("cwd") if isinstance(row.get("cwd"), str) else None
                base_cwd = session_cwd or session_cwds.get(sid)
                if _runs_codex_exec(command):
                    capacity = _launch_capacity(command)
                    target = _codex_cwd(command, base_cwd)
                else:
                    bodies = [(body, script_cwd)
                              for script, script_cwd in _launched_scripts(command, base_cwd)
                              for body in [written_scripts.get(sid, {}).get(script)]
                              if isinstance(body, str) and _runs_codex_exec(body)]
                    if not bodies:
                        continue
                    # Each script run owns its own launches; a loop around them is unbounded.
                    capacity = (float("inf") if _launch_capacity(command) == float("inf")
                                else sum(_launch_capacity(body) for body, _ in bodies))
                    targets = {_codex_cwd(body, script_cwd) for body, script_cwd in bodies}
                    target = targets.pop() if len(targets) == 1 else None
                tuid = block.get("id")
                if tuid and sid and ts:
                    call = {"sid": sid, "tuid": tuid, "start": ts, "end": ts,
                            "cwd": target, "known": target is not None, "command": command,
                            "capacity": capacity}
                    calls.append(call)
                    per_tool[(sid, tuid)] = call
        if row.get("type") == "user":
            if isinstance(content, list):
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "tool_result":
                        call = per_tool.get((sid, block.get("tool_use_id")))
                        if call and ts:
                            call["end"] = max(call["end"], ts)
            if _dict(row.get("origin")).get("kind") == "task-notification":
                text = content if isinstance(content, str) else "\n".join(
                    str(b.get("text") or "") for b in content or []
                    if isinstance(b, dict) and b.get("type") == "text")
                call = per_tool.get((sid, _notification_tag(text, "tool-use-id")))
                if call and ts:
                    call["end"] = max(call["end"], ts)


def _scan_codex(fp):
    """The launch facts of a codex_exec rollout from its FIRST session_meta, else None."""
    # One read of the file: the prompt scan continues the same row stream (#176). A
    # compressed rollout costs a decoder process per open.
    rows = _rows(fp)
    for row in rows:
        if row.get("type") != "session_meta":
            return None
        p = _dict(row.get("payload"))
        start = _timestamp(row.get("timestamp"))
        if p.get("originator") != "codex_exec" or not start:
            return None
        cwd = p.get("cwd") if isinstance(p.get("cwd"), str) else None
        first_prompt = ""
        user_messages = 0
        for candidate in rows:
            payload = _dict(candidate.get("payload"))
            if candidate.get("type") == "response_item" and payload.get("type") == "message" and payload.get("role") == "user":
                content = payload.get("content")
                if isinstance(content, str):
                    text = content
                elif isinstance(content, list):
                    text = " ".join(value for part in content
                                    if isinstance((value := _dict(part).get("text")), str))
                else:
                    continue
                # Codex injects AGENTS.md / environment context as user messages first.
                # Empty text is no prompt: the adapter emits no user event for it either.
                if not text or _codex_is_injected(text):
                    continue
                user_messages += 1
                if user_messages == 1:
                    first_prompt = text
                else:
                    break
        return {"id": p.get("id") or os.path.basename(fp).split(".")[0],
                "cwd": cwd, "start": start, "prompt": first_prompt,
                "user_messages": user_messages}
    return None


_TIMESTAMP_RX = re.compile(rb'"timestamp"\s*:\s*"([^"\\]*)"')


def _timestamp_span(fp):
    """Earliest and latest `timestamp` anywhere in a plain transcript, or None to scan it.

    Read as bytes with a regex instead of parsing JSON, so it costs a read. Every row
    timestamp `_scan_claude` can use is matched; extra matches only widen the span."""
    if fp.endswith(".zst"):
        return None
    try:
        with open(fp, "rb") as handle:
            data = handle.read()
    except OSError:
        return None
    lo = hi = None
    for raw in set(_TIMESTAMP_RX.findall(data)):
        ts = _timestamp(raw.decode("utf-8", "replace"))
        if ts is None:
            continue
        if lo is None or ts < lo:
            lo = ts
        if hi is None or ts > hi:
            hi = ts
    return None if lo is None else (lo, hi)


def _any_start_within(starts, lo, hi):
    index = bisect.bisect_left(starts, lo)
    return index < len(starts) and starts[index] <= hi


def build_codex_exec_link_index(sources, file_scan_since=None):
    """Link codex_exec rollouts to Claude Bash calls before any partition is observed.

    Each file is scanned in isolation: one that fails to scan contributes no link and
    never aborts the run (its events still flow through the main pass unchanged)."""
    calls = []
    rollouts = []
    claude_files = []
    for src, fp, fmt in sources:
        if file_scan_since is not None:
            try:
                if datetime.fromtimestamp(os.path.getmtime(fp)).astimezone() < file_scan_since:
                    continue
            except OSError:
                pass
        if fmt == "claude":
            claude_files.append(fp)
            continue
        try:
            if fmt == "codex":
                meta = _scan_codex(fp)
                if meta:
                    rollouts.append(meta)
        except Exception:
            continue
    # Claude calls only matter as parents of a codex_exec rollout: with none in range the
    # index is empty either way, so the full re-read of every Claude file is skipped (#176).
    # A call's window is made of its file's own row timestamps, so a file whose timestamps
    # all fall on one side of every rollout start cannot hold an eligible parent.
    starts = sorted(rollout["start"] for rollout in rollouts if rollout.get("start"))
    for fp in claude_files if rollouts else ():
        span = _timestamp_span(fp)
        if span is not None and not _any_start_within(starts, *span):
            continue
        try:
            file_calls = []
            _scan_claude(fp, file_calls)
            calls.extend(file_calls)
        except Exception:
            continue

    def has_prompt_evidence(rollout):
        prompt = " ".join(rollout.get("prompt", "").split())
        if not prompt:
            return False
        for candidate in calls:
            if not (candidate["start"] <= rollout["start"] <= candidate["end"]):
                continue
            command = candidate["command"]
            quoted = [" ".join(value.split()) for _, value in
                      re.findall(r"([\"'])(.*?)\1", command)]
            normalized = " ".join(command.split())
            if prompt in normalized or any(prompt.startswith(value) for value in quoted if value):
                return True
        return False

    # Prompt-evidenced rollouts claim slots first; ties go to the earliest start, then the
    # id, so the result never depends on the order files were discovered in.
    rollouts.sort(key=lambda rollout: (not has_prompt_evidence(rollout),
                                       rollout["start"], str(rollout["id"])))
    linked = {}
    linked_calls = set()
    call_load = {}
    for rollout in rollouts:
        eligible = [call for call in calls
                    if call["start"] <= rollout["start"] <= call["end"]
                    and (not call["known"] or (rollout["cwd"] and call["cwd"] == os.path.normpath(
                        os.path.abspath(rollout["cwd"]))))]
        if not eligible:
            continue
        prompt = " ".join(rollout.get("prompt", "").split())
        def rank(call):
            command = " ".join(call["command"].split())
            quoted = [" ".join(value.split()) for _, value in
                      re.findall(r"([\"'])(.*?)\1", call["command"])]
            prompt_match = bool(prompt and (prompt in command or
                                any(prompt.startswith(value) for value in quoted if value)))
            cwd_match = bool(rollout["cwd"] and call["known"] and call["cwd"] == os.path.normpath(
                os.path.abspath(rollout["cwd"])))
            return (-int(cwd_match), -int(prompt_match), -call["start"].timestamp(), call["sid"], call["tuid"])
        ranked = sorted(eligible, key=rank)
        # Prompt-evidenced children prefer their matching call; plain launches have one slot.
        call = next((candidate for candidate in ranked
                     if call_load.get((candidate["sid"], candidate["tuid"]), 0)
                     < candidate.get("capacity", 1)), None)
        if call is None:
            continue
        linked[rollout["id"]] = (call["sid"], call["tuid"])
        linked_calls.add((call["sid"], call["tuid"]))
        key = (call["sid"], call["tuid"])
        call_load[key] = call_load.get(key, 0) + 1
    orphans = frozenset(rollout["id"] for rollout in rollouts
                        if rollout["id"] not in linked and rollout["user_messages"] == 1)
    return CodexExecLinkIndex(MappingProxyType(linked), frozenset(linked_calls), orphans)


_CODEX_EXEC_RX = re.compile(r"codex\s+exec\b")
_COMMAND_BOUNDARIES = "\n;&|(`"
# Words allowed between a command boundary and `codex exec`: assignments and launch
# prefixes such as `nohup`, `env`, `timeout 600`, `sh -c "`.
_LAUNCH_PREFIX_WORD = re.compile(
    r"[A-Za-z_][A-Za-z0-9_]*=\S*|nohup|exec|env|time|command|timeout|\d+[smh]?"
    r"|(?:ba|z)?sh|-l?c|[\"']")
_PREFIX_WINDOW = 300


def _runs_codex_exec(command):
    """True when a shell command launches `codex exec` (directly or via a lunax wrapper).

    shlex segmentation handles well-formed commands. For what shlex cannot tokenize
    (heredoc bodies with stray quotes, `nohup sh -c "..."`), each literal `codex exec`
    counts only when the text between it and the nearest command boundary (start, newline
    -- e.g. after a heredoc terminator -- a shell operator, a subshell) is made of launch
    prefixes. A `codex exec` that is only an argument (`pgrep -fl "codex exec"`) has
    other words in front of it and does not count. Linear in the command length."""
    if any(_codex_invocation(part) for part in _commands(command)):
        return True
    for match in _CODEX_EXEC_RX.finditer(command):
        head = command[max(0, match.start() - _PREFIX_WINDOW):match.start()]
        cut = max(head.rfind(char) for char in _COMMAND_BOUNDARIES)
        if cut < 0 and match.start() > _PREFIX_WINDOW:
            continue
        prefix = re.sub(r"\S*/$", "", head[cut + 1:])   # a path glued to `codex`
        words = prefix.replace('"', ' " ').replace("'", " ' ").split()
        if all(_LAUNCH_PREFIX_WORD.fullmatch(word) for word in words):
            return True
    return False


_ASSIGNMENT_RX = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=.*")


def _strip_launch_prefix(tokens):
    """Drop leading assignments and launch prefixes (nohup, exec, time, command, env,
    timeout DURATION) so the launched program is first."""
    i = 0
    while i < len(tokens):
        token = tokens[i]
        if _ASSIGNMENT_RX.fullmatch(token) or token in ("nohup", "exec", "time", "command",
                                                         "env", "do", "then", "else"):
            i += 1
        elif token == "timeout":
            # timeout [-s SIG | -k DUR | --opt[=v] | -v ...] DURATION
            i += 1
            while i < len(tokens) and tokens[i].startswith("-"):
                i += 2 if tokens[i] in ("-s", "-k", "--signal", "--kill-after") else 1
            i += 1
        else:
            break
    return tokens[i:]


def _codex_invocation(tokens):
    tokens = _strip_launch_prefix(tokens)
    if len(tokens) >= 2 and os.path.basename(tokens[0]) == "codex" and tokens[1] == "exec":
        return True
    return bool(tokens) and os.path.basename(tokens[0]).endswith("lunax")
