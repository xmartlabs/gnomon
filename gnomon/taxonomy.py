import functools
import os
import re
import shlex


def memoize_text(maxsize=2048):
    """Cache a pure function of one shell command string (#176). Every event is folded
    into two or three accumulators, and each asks the same command several questions, so
    the shell parse behind them runs once per command instead of once per question and per
    accumulator. A non-string argument skips the cache. Results must be immutable."""
    def decorate(fn):
        cached = functools.lru_cache(maxsize=maxsize)(fn)

        @functools.wraps(fn)
        def wrapper(text):
            return cached(text) if text is None or isinstance(text, str) else fn(text)
        wrapper.cache_clear = cached.cache_clear
        return wrapper
    return decorate

WRITE_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
READ_TOOLS = {"Read", "Grep", "Glob", "NotebookRead"}
DISCOVER_TOOLS = {"WebSearch", "WebFetch", "ToolSearch"}
EXEC_TOOLS = {"Bash", "BashOutput", "KillShell", "PowerShell"}
# The shell tools whose `input.command` is a real command line. `PowerShell` is what Claude
# Code emits on Windows; it was absent from the taxonomy entirely until issue #72, so it fell
# through classify_tool to `other` -- a category on NEITHER side of
# planning_ratio_explore_to_doing -- and never reached the accumulator's CLI accounting. A
# developer whose primary shell is PowerShell therefore had that work read as nothing by
# Grounding and, worse, by Token economy: `cli_share = cli_calls / (cli_calls + mcp_calls)`
# omitted those calls from BOTH sides of the fraction, so the axis actively understated them.
# BashOutput/KillShell are shell CONTROL tools with no command line, so they stay out.
SHELL_TOOLS = {"Bash", "PowerShell"}
DELEGATE_TOOLS = {"Agent", "Task", "Workflow"}
PLAN_TOOLS = {"TodoWrite", "TodoRead", "ExitPlanMode", "EnterPlanMode", "EnterWorktree",
              "ExitWorktree", "TaskCreate", "TaskUpdate", "TaskList", "TaskGet"}
# Real dispatch tools -- the accumulator's orchestration-counting gate
# (agents_per_session / _delegated_orchestratable / o_frequency) is driven by
# membership in this set, not a literal `name == "Agent"` check. TaskCreate/
# TaskUpdate/TaskList/TaskGet are todo-bookkeeping (PLAN_TOOLS above), not dispatch,
# and are deliberately EXCLUDED: admitting them would inflate agents_per_session with
# non-dispatch events (most sessions carry a TaskCreate at least once).
ORCHESTRATION_TOOLS = {"Agent", "Task", "Workflow"}
# Membership in ORCHESTRATION_TOOLS drives the delegation/frequency signal
# (agents_per_session > 0, _fanouts, delegating_sessions, o_frequency); this
# narrower set names which of those tools additionally fan out to MULTIPLE real
# dispatched agents per single tool_use call. Agent/Task stay 1-call==1-agent
# (unchanged): the accumulator gate still increments agents_per_session/
# month_fanouts directly for them. Workflow can dispatch anywhere from one to
# dozens of agents per call, so its fan-out is instead sourced from the real
# `.../subagents/workflows/wf_*/agent-*.jsonl` transcripts the walker already
# visits -- see parse_workflow_agent_dispatch below and accumulator.py's
# begin_file/observe handling of _pending_fanout_credit.
FANOUT_BY_TRANSCRIPT_TOOLS = {"Workflow"}
# Explicit plan-mode ceremony: the human chose to plan and a plan was produced before any
# code. EnterPlanMode = Cursor create_plan / switch_mode(plan); ExitPlanMode = Claude Code
# native plan mode (shift+tab -> present plan -> approve). These carry the same construct as
# a planning Skill, so they feed the QUALIFIED planning numerator too, not just the legacy
# union. TodoWrite deliberately does NOT: see PLAN_SIGNAL_TOOLS below.
PLAN_MODE_TOOLS = {"EnterPlanMode", "ExitPlanMode"}
# Plan-ceremony signal tools (a subset of PLAN_TOOLS): a plan was produced/tracked. Adds
# TodoWrite = Codex update_plan / Antigravity manage_task / Cursor todos — execution
# bookkeeping the agent maintains on its own, which earns "Ordered planning readiness" via
# the PLAN_MIN_STEPS distinct-step gate instead. TodoRead and the Task*/Worktree tools are
# reads/bookkeeping, not planning acts. Derived from PLAN_MODE_TOOLS so the two can't drift.
PLAN_SIGNAL_TOOLS = PLAN_MODE_TOOLS | {"TodoWrite"}
# Substrings that mark a Skill invocation as a planning skill (shared by the accumulator's
# per-session plan detection and scoring). Keep in sync with the planning intent.
PLAN_SKILL_NEEDLES = ("brainstorm", "writing-plan", "plan", "spec", "office-hours",
                      "autoplan", "grill", "ceo-review", "eng-review", "design-review",
                      # SDD planning phases run as Agent subagent_types (sdd-spec already
                      # matches "spec"); explore is grounding, not planning, so it's excluded.
                      "sdd-propose", "sdd-design", "sdd-tasks",
                      # Grooming an epic or a ticket into scoped work (epic-groom,
                      # ticket-groom). Not a bare "sdd": sdd-apply/verify/archive build.
                      "groom")
# Extend (never replace) the built-in needles from the environment, so custom planning-skill
# names are detectable without a code change. Comma-separated, e.g.
# GNOMON_PLAN_SKILL_NEEDLES="roadmap,my-planner". Mirrors config.py's env-var convention.
_extra_plan_needles = os.environ.get("GNOMON_PLAN_SKILL_NEEDLES", "")
if _extra_plan_needles:
    PLAN_SKILL_NEEDLES = PLAN_SKILL_NEEDLES + tuple(
        n.strip().lower() for n in _extra_plan_needles.split(",") if n.strip())
KNOWLEDGE_SKILL_NEEDLES = (
    "deep-research",
    "explore",
    "claude-api",
    "graphify",
    "codegraph",
    "find-docs",
    "find-skills",
    "explain-code",
)
_extra_knowledge_needles = os.environ.get("GNOMON_KNOWLEDGE_SKILL_NEEDLES", "")
if _extra_knowledge_needles:
    KNOWLEDGE_SKILL_NEEDLES = KNOWLEDGE_SKILL_NEEDLES + tuple(
        n.strip().lower() for n in _extra_knowledge_needles.split(",") if n.strip())
SCHEDULE_TOOLS = {"ScheduleWakeup", "CronCreate", "CronDelete", "CronList",
                  "RemoteTrigger", "PushNotification", "Monitor"}
SKILL_TOOLS = {"Skill"}
ASK_TOOLS = {"AskUserQuestion"}

# Eligibility/routing use the taxonomy's positive work classes, but remove
# orchestration ceremony and passive lifecycle polling from those classes.
# classify_tool intentionally keeps these tools visible in descriptive tool
# metrics; this narrower predicate answers whether a call is substantive work.
_NONSUBSTANTIVE_WORK_TOOLS = frozenset(
    PLAN_TOOLS | SCHEDULE_TOOLS | ASK_TOOLS
    | {"BashOutput", "KillShell", "ToolSearch", "TaskOutput", "TaskStop"}
)

KNOWN_CLIS = {
    "git", "gh", "npm", "npx", "yarn", "pnpm", "bun", "python", "python3", "pip",
    "pip3", "node", "deno", "cargo", "go", "rg", "grep", "sed", "awk", "find",
    "curl", "wget", "jq", "docker", "kubectl", "make", "xcodebuild", "pod", "expo",
    "eas", "supabase", "vercel", "psql", "sqlite3", "open", "cp", "mv", "rm",
    "mkdir", "ls", "cat", "chmod", "ssh", "brew", "tsc", "eslint", "prettier",
    "vitest", "jest", "pytest", "ruby", "swift", "ffmpeg",
}
_CLI_SPLIT = re.compile(r"&&|\|\||\||;|\bthen\b|\bdo\b")
_COMPOUNDING_RX = re.compile(
    r"CLAUDE\.md|AGENTS\.md|GEMINI\.md|/memory/|/docs/adr|\.cursorrules|/\.cursor/rules/", re.I)
# CLIs without a first-class Skill tool (Codex & friends) use skills by shelling out to
# read skills/<name>/SKILL.md — credit that as skill usage so they aren't under-read
_SKILL_MD_RX = re.compile(r"skills/([A-Za-z0-9_.-]+)/SKILL\.md")


def extract_skill_name_from_path(path):
    """Return the skill name when `path` points at skills/<name>/SKILL.md, else None."""
    if not path:
        return None
    m = _SKILL_MD_RX.search(str(path).replace("\\", "/"))
    return m.group(1) if m else None


# Matches a dispatched Workflow agent transcript path:
# `.../subagents/workflows/wf_<runId>/agent-<hash>.jsonl`. Group 1 is the PARENT
# session id (the directory that owns `subagents/`); group 2 is the dispatch
# identity encoded in the filename. Verified against a real corpus sample
# (2026-08-06): each event inside these files also carries the SAME value in its
# own `agentId` field, while the file's `sessionId` field is the PARENT's session
# id, not a distinct child identity -- `agentId` (falling back to this
# filename-derived value) is therefore the correct dedup key component, not
# `sessionId`. One level shallower, `.../subagents/agent-*.jsonl` (no
# `/workflows/wf_*/` segment) is a regular Agent/Task dispatch sidechain, which
# already counts via the 1-call==1-agent tool_use gate, and is deliberately
# excluded here to avoid double-crediting.
_WORKFLOW_AGENT_RX = re.compile(
    r'(?:^|/)([^/]+)/subagents/workflows/wf_[^/]+/agent-([^/]+)\.jsonl$'
)


def parse_workflow_agent_dispatch(path):
    """Return (parent_session_id, filename_agent_id) for a dispatched Workflow
    agent transcript path, else (None, None) when `path` doesn't match."""
    if not path:
        return None, None
    m = _WORKFLOW_AGENT_RX.search(_norm_path_seps(path))
    if not m:
        return None, None
    return m.group(1), m.group(2)

MCP_INSPECT_HINTS = ("read", "get", "list", "search", "find", "describe",
                     "snapshot", "screenshot", "query", "fetch", "whoami",
                     "details", "status", "info", "show", "doc_", "explore")

# Compounding credit for MCP knowledge-writes (contract 16:16:16): the positive
# mirror of MCP_INSPECT_HINTS above, scoped to knowledge-subcategory MCP servers.
# Symmetric-to-existing-design, not a novel taxonomy -- see
# is_mcp_knowledge_write's precedence rules.
MCP_WRITE_HINTS = ("add", "write", "store", "create", "update", "upsert",
                   "save", "remember", "persist")

# Knowledge-subcategory MCP servers that persist NOTHING -- doc/search fetchers
# only (context7 resolves library docs, exa is a web search MCP). A server-level
# DENYLIST checked before any write-hint match, so a future fetch-only tool leaf
# that happens to contain a write substring can never false-positive. Extensible.
MCP_FETCH_ONLY_KNOWLEDGE_SERVERS = ("context7", "exa")


def is_mcp_knowledge_write(server_name, tool_name=""):
    """True when an MCP call is BOTH knowledge-subcategory AND a genuine
    persistence write, for Compounding axis crediting. Strict precedence:
    1. classify_mcp_subcategory(server, tool) == "knowledge", else False.
    2. server not in MCP_FETCH_ONLY_KNOWLEDGE_SERVERS (substring match), else False.
    3. leaf matches any MCP_INSPECT_HINTS -> False (read-hint match wins).
    4. leaf matches any MCP_WRITE_HINTS -> True, else False.
    """
    if classify_mcp_subcategory(server_name, tool_name) != "knowledge":
        return False
    low_server = (server_name or "").lower()
    if any(needle in low_server for needle in MCP_FETCH_ONLY_KNOWLEDGE_SERVERS):
        return False
    low_tool = (tool_name or "").lower()
    if any(needle in low_tool for needle in MCP_INSPECT_HINTS):
        return False
    return any(needle in low_tool for needle in MCP_WRITE_HINTS)

# Two-layer MCP subcategory classification, grounded in awesome-mcp-servers ecosystem
# data (500+ servers, 51 categories) and validated against 62-user production corpus
# (neat-buzzard-863, 208 distinct servers, 87.5% classification rate).
MCP_SERVER_HINTS = {
    "knowledge": ("codegraph", "engram", "context7", "memory", "cortex",
                  "knowledge", "rag", "embedding", "lightrag", "mem0", "exa"),
    "browser": ("chrome", "browser", "playwright", "puppeteer", "selenium",
                "safari", "scraper", "devtools", "mobile", "argent",
                "computer_use", "computer-use"),
    "communication": ("slack", "discord", "teams", "email", "gmail",
                      "outlook", "telegram", "whatsapp", "calendar"),
    "project": ("linear", "jira", "asana", "monday", "github", "gitlab",
                "bitbucket", "trello", "shortcut", "atlassian", "confluence",
                "gitkraken", "dart"),
    "data": ("supabase", "postgres", "sqlite", "redis", "mongo", "notion",
             "drive", "box", "dropbox", "s3", "airtable", "firebase",
             "mysql", "convex", "lake", "toggl"),
    "infra": ("vercel", "aws", "gcp", "azure", "docker", "kubernetes",
              "sentry", "datadog", "grafana", "terraform", "heroku",
              "netlify", "cloudflare", "coolify", "dynatrace", "bugsee"),
    "design": ("figma", "canva", "penpot", "sketch", "storybook", "stitch",
               "pencil"),
    "automation": ("homeassistant", "automation", "cron", "zapier", "n8n",
                   "appium"),
}

MCP_TOOL_HINTS = {
    "knowledge": ("memory", "knowledge", "graph", "embedding", "rag",
                  "recall", "context"),
    "browser": ("browse", "navigate", "screenshot", "page", "click",
                "tab"),
    "communication": ("send_message", "post_message", "channel", "thread",
                      "chat", "dm"),
    "project": ("issue", "pull_request", "commit", "branch", "merge",
                "ticket", "sprint"),
    "data": ("query", "sql", "table", "migration", "schema", "collection",
             "database", "record"),
    "infra": ("deploy", "container", "log", "metric", "alert", "incident",
              "build"),
    "design": ("component", "design", "layout", "style", "asset", "frame"),
}

# MCP subcategories that arm Context Intelligence grounding when the tool call
# classifies as "explore" (read/query operations via MCP_INSPECT_HINTS).
# Knowledge MCPs arm unconditionally (handled separately in accumulator.py).
CI_CONTEXT_SUBCATS = frozenset({"project", "data", "design"})

# ---- Ordered-planning file taxonomy (C1/C2/C3) -----------------------------
# classify_change_target/is_plan_file_target back the ordered-planning eligibility
# and plan-detection redesign: a write's file TYPE decides whether it counts toward
# change-session eligibility (C2) and whether it counts as a plan artifact (C3).
_LOCKFILE_NAMES = frozenset({
    "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "npm-shrinkwrap.json",
    "cargo.lock", "poetry.lock", "pipfile.lock", "gemfile.lock", "go.sum",
    "composer.lock", "mix.lock", "flake.lock", "packages.lock.json",
})
_CODE_EXTS = frozenset({
    ".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".go", ".rb", ".java",
    ".kt", ".kts", ".swift", ".c", ".h", ".cpp", ".cc", ".hpp", ".rs", ".php",
    ".cs", ".scala", ".m", ".mm", ".vue", ".svelte", ".dart", ".ex", ".exs",
    ".sh", ".bash", ".zsh", ".sql", ".lua", ".r", ".pl", ".clj", ".elm",
})
_TEST_NAME_RX = re.compile(
    r'(^|[/_.-])tests?([/_.-]|$)|\.test\.[a-z]+$|\.spec\.[a-z]+$|_test\.[a-z]+$|'
    r'_spec\.[a-z]+$|^test_|(^|/)__tests__(/|$)|(^|/)spec(/|$)',
    re.I,
)
_DOC_EXTS = frozenset({".md", ".mdx", ".rst", ".txt", ".adoc"})
_DOC_NAMES = frozenset({"readme", "changelog", "license", "contributing", "authors"})
_CONFIG_EXTS = frozenset({
    ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".conf", ".env",
    ".properties", ".xml",
})
_CONFIG_NAMES = frozenset({
    "dockerfile", "makefile", "vagrantfile", "procfile", "gemfile",
    ".gitignore", ".dockerignore", ".editorconfig", ".eslintrc",
    ".eslintrc.json", ".eslintrc.js", ".prettierrc",
})


def _norm_path_seps(path):
    """Windows transcripts record file paths with backslashes, inconsistently mixed with
    forward slashes for the same file. Every path pattern here is written with `/`, so
    normalize before matching (and before using a path as a dict key)."""
    return str(path or "").replace("\\", "/")


# The harness assigns a throwaway `scratchpad/` directory under an OS temp root; writes
# there are discarded by construction and must not count as real code changes regardless
# of file extension. We require BOTH a temp root AND the `scratchpad/` segment so a
# legitimate checkout that merely lives under a temp dir (e.g. /tmp/repo/src/a.py) is not
# misclassified as disposable. Temp roots, after `_norm_path_seps` rewrites backslashes:
#   POSIX / macOS: /tmp/... , /private/tmp/... , /var/folders/... , /private/var/folders/...
#                  (`/var` realpaths to `/private/var` on macOS, so both spellings appear)
#   Windows:       C:/Users/<u>/AppData/Local/Temp/... , C:/Windows/Temp/...
# OBS 3 — two edge cases fixed here:
#   (a) `(?:.*/)?scratchpad/` (not `.*/scratchpad/`) so a scratchpad directly under the
#       temp root with NO intermediate segment (e.g. /tmp/scratchpad/foo.py) still
#       matches — the old suffix required an extra `/` before `scratchpad/`.
#   (b) the AppData/Local/Temp alternative is now anchored to a real drive-rooted path
#       (`^[a-z]:/...`) instead of matching that substring unanchored anywhere in the
#       path, so a legitimate (non-Windows, non-drive-rooted) path that merely CONTAINS
#       "appdata/local/temp" (e.g. a project subfolder literally named that) is not
#       misclassified as disposable.
_EPHEMERAL_PATH_RX = re.compile(
    r'(?:^(?:/private)?/tmp/'
    r'|^(?:/private)?/var/folders/'
    r'|^[a-z]:/.*/appdata/local/temp/'
    r'|^[a-z]:/windows/temp/)'
    r'(?:.*/)?scratchpad/',
    re.I)


def classify_change_target(path):
    """Classify a write target into code/test/doc/config/lockfile/other for
    change-session eligibility and file-type semantics.
    Order matters: lockfile and test checks run before the generic extension/
    name maps, since e.g. package-lock.json is a .json (config-looking) file
    and foo.test.ts has a code extension. Harness scratchpad paths short-circuit
    to "other" first: a scratchpad write is discardable, not a real code change."""
    if not path:
        return "other"
    path = _norm_path_seps(path)
    if _EPHEMERAL_PATH_RX.search(path):
        return "other"
    name = path.rsplit("/", 1)[-1]
    low = name.lower()
    if low in _LOCKFILE_NAMES:
        return "lockfile"
    ext = ""
    if "." in name:
        ext = "." + name.rsplit(".", 1)[-1].lower()
    if _TEST_NAME_RX.search(path):
        return "test"
    if ext in _CODE_EXTS:
        return "code"
    if ext in _DOC_EXTS or low.split(".")[0] in _DOC_NAMES:
        return "doc"
    if ext in _CONFIG_EXTS or low in _CONFIG_NAMES:
        return "config"
    return "other"


_PLAN_FILE_RX = re.compile(
    r'(^|/)\.claude/plans/[^/]*\.md$|(^|/)\.cursor/plans/|(^|/)\.context/[^/]*plan[^/]*$|'
    r'(^|/)plans/[^/]+\.(md|mdx|txt)$',
    re.I,
)


def is_plan_file_target(path):
    """True when a write target is a durable plan artifact on disk (C3/C4):
    `.claude/plans/*.md`, `.cursor/plans/`, `.context/*plan*`, or any
    `.md`/`.mdx`/`.txt` file directly inside a `plans/` directory at any depth
    (e.g. the superpowers `docs/**/plans/<n>-<name>.md` convention), regardless
    of filename — matched by taxonomy so cross-session credit (C4) can recognize
    hand-off plan files regardless of source CLI."""
    if not path:
        return False
    return bool(_PLAN_FILE_RX.search(_norm_path_seps(path)))


def classify_mcp_subcategory(server_name, tool_name=""):
    low = server_name.lower()
    for category, needles in MCP_SERVER_HINTS.items():
        if any(needle in low for needle in needles):
            return category
    if tool_name:
        tlow = tool_name.lower()
        for category, needles in MCP_TOOL_HINTS.items():
            if any(needle in tlow for needle in needles):
                return category
    return "other"


def classify_tool(name: str) -> str:
    if name in WRITE_TOOLS:
        return "produce"
    # Planning/workspace ceremony gets its own class, ahead of the explore branch it used
    # to share. It is neither exploring nor building: `plan` appears on NEITHER side of
    # planning_ratio_explore_to_doing, so entering plan mode or updating a todo list no
    # longer inflates the explore numerator — which matters now that plan mode also feeds
    # the separate Planning practice term, and one action must not pay twice in one axis.
    if name in PLAN_TOOLS:
        return "plan"
    if name in READ_TOOLS or name in DISCOVER_TOOLS:
        return "explore"
    if name in EXEC_TOOLS:
        return "execute"
    if name in DELEGATE_TOOLS:
        return "delegate"
    if name in SKILL_TOOLS:
        return "execute"
    if name in SCHEDULE_TOOLS:
        return "execute"
    if name in ASK_TOOLS:
        return "ask"
    if name.startswith("mcp__"):
        last = name.split("__")[-1].lower()
        if any(h in last for h in MCP_INSPECT_HINTS):
            return "explore"
        return "produce"
    return "other"


def is_substantive_tool(name: str) -> bool:
    """Whether a canonical tool call represents substantive project work."""
    name = str(name or "")
    if name in _NONSUBSTANTIVE_WORK_TOOLS:
        return False
    leaf = name.split("__")[-1].lower().replace("-", "_")
    if (leaf in {"status", "get_status", "check_status", "wait", "poll"}
            or leaf.endswith("_status")):
        return False
    return classify_tool(name) in {"produce", "explore", "execute", "delegate"}


_REDIR = re.compile(r'(?<!2)>{1,2}(?!\s*(?:/dev/null|&\d))')


def bash_writes_file(cmd):
    return bool(_REDIR.search(cmd)
                or re.search(r'<<(?!<)', cmd)            # heredoc, not a <<< here-string
                or re.search(r'\bsed\s+-i', cmd)
                or re.search(r'\btee\s+(?![>|])', cmd))   # tee to a file, not a process sub


_READ_ONLY_SHELL_HEADS = frozenset({
    "cat", "sed", "head", "tail", "grep", "rg", "ls", "find", "wc", "git",
    "pwd", "echo", "printf", "xargs",
})
# A path-qualified head is trusted only from a system binary directory: `./tools/cat`
# could be anything.
_SYSTEM_BIN_DIRS = frozenset({"/bin", "/usr/bin", "/usr/local/bin", "/opt/homebrew/bin"})
# Options of a read-only git subcommand that still write a file or run a program.
_GIT_WRITING_OPTION_RX = re.compile(r'^(?:--output(?:=|$)|--ext-diff$|-O|--open-files-in-pager)')
# sed explores only with print-only mode and a script made of `[addr[,addr]]p` commands;
# any other script (s///w, /re/w, e, ...) fails closed.
_SED_PRINT_ONLY_OPTIONS = frozenset({
    "-n", "-nE", "-En", "-nr", "-rn", "-E", "-r",
    "--quiet", "--silent", "--regexp-extended",
})
_SED_ADDR = r'(?:\d+|\$|/(?:[^/\\]|\\.)*/)'
_SED_PRINT_ONLY_SCRIPT_RX = re.compile(
    rf'^\s*(?:(?:{_SED_ADDR}(?:\s*,\s*{_SED_ADDR})?)?\s*p\s*;?\s*)+$')
_NEUTRAL_REDIRECT_RX = re.compile(r'(?<![\w&|])\d?>{1,2}\s*(?:&\d\b|/dev/null\b)')
_READ_ONLY_GIT_COMMANDS = frozenset({
    "log", "show", "diff", "status", "blame", "rev-parse", "ls-files", "grep",
})


def classify_bash_tool(name: str, command: str) -> str:
    """Classify a Bash command as exploration only when every segment is read-only; the
    answer is cached per command (#176)."""
    if name != "Bash":
        return classify_tool(name)
    return _classify_bash_command(command)


@memoize_text()
def _classify_bash_command(command):
    """Classify a Bash command as exploration only when every segment is read-only.

    Unknown syntax and commands fail closed to ``execute``. Segmentation is shared with
    codex_exec link parsing so this classifier does not maintain a second shell splitter.
    """
    category = classify_tool("Bash")

    # Import lazily: importing this source module executes gnomon.sources.__init__,
    # which imports Codex adapters that themselves depend on taxonomy.
    from gnomon.sources.codex_exec_links import _commands

    command = str(command or "")
    if (bash_writes_file(command)
            or re.search(r'(?:\b2>{1,2}|&>)\s*(?!/dev/null\b|&\d)\S+', command)
            or re.search(r'\$\(|`', command)
            or re.search(r'[<>]\(', command)  # process substitution is outside the read-only model
            or re.search(r'\|\||\|&|;&|;;&', command)
            or re.search(r'^\s*[;&|]|[;&|]\s*$|\|\s*\||;\s*;|&\s+&', command)):
        return "execute"
    # Neutral stream redirects (`2>&1`, `>/dev/null`) write no file, but the shared
    # splitter treats their `&` as a separator; drop them before segmenting.
    segments = list(_commands(_NEUTRAL_REDIRECT_RX.sub(" ", command)))
    if not segments:
        return "execute"
    saw_read = False
    for segment in segments:
        if not segment:
            continue
        directory, _, head = segment[0].rpartition("/")
        if directory and directory not in _SYSTEM_BIN_DIRS:
            return "execute"
        if head in {"cd", "echo", "printf", "pwd"}:
            continue
        if head not in _READ_ONLY_SHELL_HEADS:
            return "execute"
        saw_read = True
        if head == "git":
            args = segment[1:]
            if any(re.match(r"^(?:-c(?:$|.)|--config-env(?:=|$)|--exec-path(?:=|$))", arg)
                   for arg in args):
                return "execute"
            while args and args[0].startswith("-"):
                option = args.pop(0)
                if option in {"-C", "-c", "--git-dir", "--work-tree", "--namespace",
                              "--config-env", "--exec-path", "--super-prefix", "--shallow-file"}:
                    if not args:
                        return "execute"
                    args.pop(0)
            if not args or args[0] not in _READ_ONLY_GIT_COMMANDS:
                return "execute"
            if any(_GIT_WRITING_OPTION_RX.match(arg) for arg in args[1:]):
                return "execute"
        if head == "sed":
            options = [token for token in segment[1:] if token.startswith("-")]
            scripts = [token for token in segment[1:] if not token.startswith("-")]
            if (not options or any(option not in _SED_PRINT_ONLY_OPTIONS for option in options)
                    or not any(option in {"--quiet", "--silent"} or (not option.startswith("--") and "n" in option)
                               for option in options)
                    or not scripts or not _SED_PRINT_ONLY_SCRIPT_RX.match(scripts[0])):
                return "execute"
        if head == "find" and any(token in {"-exec", "-execdir", "-delete", "-fprint",
                                               "-fprintf", "-fprint0", "-ok", "-okdir", "-fls"}
                                   for token in segment[1:]):
            return "execute"
        if head == "rg" and any(token == "--pre" or token.startswith("--pre=")
                                for token in segment[1:]):
            return "execute"
        if head == "xargs":
            args = segment[1:]
            while args and args[0].startswith("-"):
                args = args[1:]
            if not args or classify_bash_tool("Bash", " ".join(args)) != "explore":
                return "execute"
    return "explore" if saw_read else "execute"


_SHELL_TEST_RE = re.compile(
    r'(?:^|[\s;&|(/])('          # start / separator / '/' → so ./venv/bin/pytest, node_modules/.bin/jest match
    # Python
    r'pytest|py\.test|tox|nox|nosetests?|unittest|coverage\s+run|hypothesis'
    r'|hatch\s+(?:run\s+)?test|pdm\s+run\s+test|manage\.py\s+test'   # hatch test, pdm scripts, Django
    # JS/TS
    r'|jest|vitest|mocha|jasmine|ava|playwright\s+test|wtr|web-test-runner|karma'
    # e2e runners: `cypress open` is the interactive app, `detox build` and `maestro studio`
    # are setup, so only the run subcommands count, and only the `cypress:<name>` package
    # scripts that run specs (not `cypress:open`, `:install` or `:verify`).
    r'|cypress(?:\s+run|:(?:run|ci|headless|test|e2e|component)(?![\w:-]))|detox\s+test|maestro\s+test'
    r'|(?:node|tsx)\s+(?:[^\s;&|)]+\s+)*?--test'                     # node/tsx built-in runner
    # Go / Rust
    # cargo: a toolchain (+nightly) or flags may come first; nextest, insta, llvm-cov and
    # hack run the test suite too. check/clippy/build are not test runs.
    r'|go\s+test|gotestsum'
    r'|cargo(?:\s+(?:\+[^\s;&|)]+|-[-\w]*(?:=[^\s;&|)]+)?(?:\s+[^-\s;&|)][^\s;&|)]*)?))*?'
    r'\s+(?:test|t|nextest|insta\s+test|llvm-cov(?!\s+(?:report|clean|show-env))|hack\s+test)'
    # Ruby
    r'|rspec|minitest|rails\s+test|rake\s+(?:test|spec)'
    # PHP
    r'|phpunit|pest|paratest|behat|php\s+artisan\s+test|composer\s+(?:run\s+)?test|codecept\s+run'
    # C/C++
    r'|ctest|gtest|catch2|make\s+(?:test|check)'
    # JVM: gradle (lazy args + optional ':module:' path + test-task token, camelCase only with
    # capital Test/Tests so testClasses/processTestResources/compileTestJava are rejected; bare
    # 'check' only as a full word so spotlessCheck is rejected), maven (wrapper + intermediate
    # args), detekt counted bare only (ideally it'd live under 'check', but Gradle users
    # run it standalone), sbt (optional 'it:' qualifier), scala-cli, lein.
    r'|(?:\./)?gradlew?\s+(?:[^\s;&|)]+\s+)*?(?::?[\w.-]+:)*(?:test|check|detekt|\w*Tests?)'
    r'|(?:\./)?mvnw?\s+(?:[^\s;&|)]+\s+)*?(?:test|verify|integration-test)'
    r'|sbt\s+(?:[^\s;&|)]+\s+)*?(?:[\w.:-]*:)?(?:test|testOnly)'
    r'|lein\s+(?:[^\s;&|)]+\s+)*?test|scala-cli\s+test'
    # .NET
    r'|dotnet\s+test|xunit|nunit'
    # package-manager script aliases (incl. 'npm t' / 'yarn t' shorthand), also after a
    # monorepo filter or flag: pnpm --filter web test, npm --prefix web test, yarn workspace
    # A filter flag always takes its value, so a package named `test` is not the script.
    r'|(?:npm|yarn|pnpm|bun)(?:\s+(?:(?:--filter|-F|-C|--dir|--prefix|-w|--workspace|--cwd)'
    r'(?:=[^\s;&|)]+|\s+[^\s;&|)]+)'
    r'|(?!(?:--filter|-F|-C|--dir|--prefix|-w|--workspace|--cwd)(?:[\s=]|$))'
    r'-[-\w]*(?:=[^\s;&|)]+)?(?:\s+[^-\s;&|)][^\s;&|)]*)?'
    # An `e2e` script runs the e2e suite, and so do `e2e:run`, `:ci`, `:headless` and
    # `:test`; `e2e:stack up`, `e2e:setup` and other `e2e:` scripts are setup.
    r'|workspace\s+[^\s;&|)]+))*?\s+(?:run\s+)?(?:test|t|e2e(?::(?:run|ci|headless|test)(?![\w:-])|(?!:)))'
    r'|just\s+test'
    # misc
    r'|bazel\s+test|elixir\s+test|mix\s+test|swift\s+test|flutter\s+test|deno\s+test|dart\s+test'
    r')(?=$|[\s;&|):])', re.I)   # trailing guard kills ava.json / nox/ / tox.ini / *cache; ':' keeps npm test:unit


# Commands that carry a runner's name as text, not run it: a commit message, an echo, a
# search pattern, a PR body, a lookup.
_NOT_RUNNERS = frozenset({
    "git", "gh", "echo", "printf", "grep", "egrep", "fgrep", "rg", "ag", "cat", "less", "more",
    "head", "tail", "sed", "awk", "jq", "yq", "find", "ls", "which", "whereis", "type", "man",
    "curl", "wc", "sort", "uniq", "diff", "ps", "pgrep", "pkill", "kill", "killall", "mkdir", "cd",
    "rm", "touch", "cp", "mv", "for", "case", "stat", "chmod", "chown", "fd", "tree",
    "dirname", "basename", "file", "realpath", "readlink", "export", "unset", "alias", "true", ":",
})
# The shell's file tests (`[ -x node_modules/.bin/jest ]`); after a launcher, `test` is a
# script (`hatch run test`).
_SHELL_TESTS = frozenset({"test", "[", "[["})
# Shell keywords that start a segment before its command (`then pytest`, `! grep -q jest f`).
_SHELL_KEYWORDS = frozenset({"if", "then", "do", "else", "elif", "while", "until", "!", "{"})
# Wrappers that run the rest of the line, with the flags that take a value; `timeout` also
# takes its duration before the command.
_WRAPPERS = {"timeout": {"-s", "--signal", "-k", "--kill-after"}, "nohup": set(), "exec": {"-a"},
             "stdbuf": set(), "watch": {"-n", "--interval"}}
# `$(cmd)` and backquoted commands run even inside double quotes.
_SUBSTITUTION_RE = re.compile(r"\$\(([^()]*(?:\([^()]*\)[^()]*)*)\)|`([^`]*)`")
_PM_VALUE_FLAGS = frozenset({"--filter", "-F", "-C", "--dir", "--prefix", "-w", "--workspace", "--cwd"})
_REDIRECT_RE = re.compile(r"\d*[<>]")


_V_IS_VERSION = frozenset({"jest", "vitest", "mocha", "rspec"})
# `-V` alone prints the version for these; `ctest -V` and `mvn test -V` run verbosely.
_CAPITAL_V_IS_VERSION = frozenset({"pytest", "py.test", "tox", "nox", "mocha"})
# Shells run a script handed to them: `bash -c "<cmd>"`, `bash <<EOF`, `ssh host <<EOF`.
_SHELLS = frozenset({"bash", "sh", "zsh", "dash", "ksh"})
_FIND_EXEC = frozenset({"-exec", "-execdir", "-ok", "-okdir"})
# ssh options that take the next word as their value (`ssh -p 2222 host`).
_SSH_VALUE_FLAGS = frozenset({"-B", "-b", "-c", "-D", "-E", "-e", "-F", "-I", "-i", "-J", "-L",
                              "-l", "-m", "-O", "-o", "-p", "-Q", "-R", "-S", "-W", "-w"})
# Package-manager subcommands that install, remove or look up a package: `pip install
# pytest` names the runner without running it.
_PACKAGE_MANAGERS = frozenset({"npm", "yarn", "pnpm", "bun", "pip", "pip3", "uv", "poetry", "pipx",
                               "pdm", "conda", "brew", "gem", "cargo", "go", "apt", "apt-get"})
_PACKAGE_SUBCOMMANDS = frozenset({"install", "i", "add", "remove", "rm", "uninstall", "un", "view",
                                  "info", "show", "update", "upgrade", "outdated", "why", "list",
                                  "ls", "get", "pip", "download", "explain"})


def _git_runs_tests(words):
    """git carries text (`git commit -m "fix jest"`) except where it runs a command:
    `git bisect run <cmd>`, each `git rebase -x/--exec <cmd>` and
    `git submodule foreach <cmd>`."""
    for i, word in enumerate(words):
        if word == "run" and "bisect" in words[1:i]:
            return _test_run_segment(words[i + 1:])
        if word == "foreach" and "submodule" in words[1:i]:
            # `--recursive` and other options come before the command; the command's own
            # flags stay (`foreach jest --version`).
            command = words[i + 1:]
            while command and command[0].startswith("-"):
                command = command[1:]
            return bash_runs_tests(" ".join(command))
        if "rebase" not in words[1:i]:
            continue
        if word in ("-x", "--exec") and i + 1 < len(words) and bash_runs_tests(words[i + 1]):
            return True
        if word.startswith("--exec=") and bash_runs_tests(word[len("--exec="):]):
            return True
    return False


def _ssh_remote_command(words):
    """The words of the remote command after `ssh [options] host`, or None without a host."""
    args = iter(range(1, len(words)))
    for i in args:
        if words[i] in _SSH_VALUE_FLAGS:
            next(args, None)
        elif not words[i].startswith("-"):
            return words[i + 1:]
    return None


def _shell_operand(args):
    """The index of the first non-option argument of a shell (`-o pipefail` takes a value)."""
    j = 0
    while j < len(args):
        if args[j] in ("-o", "+o"):
            j += 2
        elif args[j][:1] in ("-", "+") and len(args[j]) > 1:
            j += 1
        else:
            break
    return min(j, len(args))


def _find_runs_tests(words):
    """find only names files, except the command after `-exec`/`-execdir`/`-ok`/`-okdir`
    (`find tests -exec pytest {} +`)."""
    for i, word in enumerate(words):
        if word in _FIND_EXEC:
            command = []
            for arg in words[i + 1:]:
                if arg in (";", "+"):
                    break
                if arg != "{}":
                    command.append(arg)
            if _test_run_segment(command):
                return True
    return False


def _shell_script(words):
    """The script a shell runs from `-c` (`bash -lc "cd web && npm test"`), or None."""
    for i, word in enumerate(words):
        # A shell after the runner is the runner's argument (`pytest -k bash -c pytest.ini`).
        if os.path.basename(word) not in _SHELLS or _SHELL_TEST_RE.search(" ".join(words[:i])):
            continue
        args = words[i + 1:]
        operand = _shell_operand(args)
        if any(arg.startswith("-") and not arg.startswith("--") and "c" in arg[1:]
               for arg in args[:operand] if arg not in ("-o", "+o")):
            return args[operand] if operand < len(args) else ""
    return None


def _runner_tail(words):
    """The runner the line runs and the words after it, or None when none runs."""
    text = " ".join(words)
    match = _SHELL_TEST_RE.search(text)
    if not match:
        return None
    starts, offset = [], 0
    for word in words:
        starts.append(offset)
        offset += len(word) + 1
    return match.group(1).lower(), [w for w, start in zip(words, starts) if start >= match.end(1)]


def _package_subcommand(args):
    """A package manager's subcommand, past the flags and the workspace or filter they name
    (`pnpm --filter list test` runs the `test` script)."""
    args = iter(args)
    for arg in args:
        if arg in _PM_VALUE_FLAGS or arg == "workspace":
            next(args, None)
        elif not arg.startswith("-") and arg not in ("tool", "global"):
            return arg
    return None


def _skip_wrapper_args(words, value_flags):
    while words and words[0].startswith("-"):
        words = words[2:] if words[0] in value_flags else words[1:]
    return words


def _substitutions(cmd):
    """The commands in `$(...)` and backquotes outside heredoc bodies, single quotes and
    comments; an escaped backquote (`\\``) is text."""
    text = _SHELL_TEXT_RE.sub(_shell_text_part, _HEREDOC_RE.sub(r"\3", cmd or ""))
    text = re.sub(r"\\.", "", re.sub(
        r"""("(?:\\.|[^"\\])*")|'[^']*'""", lambda m: m.group(1) or "", text))
    for match in _SUBSTITUTION_RE.finditer(text):
        yield match.group(1) if match.group(1) is not None else match.group(2)


def _test_run_segment(words):
    while words and _ASSIGNMENT_RE.match(words[0]):
        words = words[1:]
    inner, launched = words, False
    # Peel launchers down to the command they run, refusing a text or lookup command at
    # any level (`xargs grep pytest`, `command -v jest`).
    while inner:
        name = os.path.basename(inner[0])
        if name == "git":
            return _git_runs_tests(inner)
        if name == "find":
            return _find_runs_tests(inner)
        if name in _NOT_RUNNERS or name in _SHELL_TESTS and not launched:
            return False
        if name == "ssh":
            remote = _ssh_remote_command(inner)
            return bool(remote) and bash_runs_tests(" ".join(remote))
        if name in _PACKAGE_MANAGERS and _package_subcommand(inner[1:]) in _PACKAGE_SUBCOMMANDS:
            return False
        if name == "command" and inner[1:2] in (["-v"], ["-V"]):
            return False
        if name in _SHELL_KEYWORDS:
            inner = inner[1:]
            continue
        if name == "rtk":
            # rtk runs the command it is given, directly or as `rtk proxy <cmd>`.
            inner = inner[2:] if inner[1:2] == ["proxy"] else inner[1:]
            continue
        if name in _WRAPPERS:
            inner = _skip_wrapper_args(inner[1:], _WRAPPERS[name])
            if name == "timeout":
                inner = inner[1:]
            continue
        launcher = _LAUNCHERS.get(name)
        if launcher == 1:
            inner, launched = _skip_launcher_args(inner[1:], name), True
        elif launcher and len(inner) > 1 and inner[1] in launcher:
            inner, launched = _skip_launcher_args(inner[2:], name), True
        else:
            break
    script = _shell_script(inner)
    if script is not None:
        return bash_runs_tests(script)
    runner = _runner_tail(words)
    if runner is None:
        return False
    name, tail = runner
    # A redirect ends the runner's arguments (`jest -v 2>&1`, `pytest -V >/dev/null`).
    for i, word in enumerate(tail):
        redirect = _REDIRECT_RE.search(word)
        if redirect:
            tail = tail[:i] + ([word[:redirect.start()]] if redirect.start() else [])
            break
    # Only the runner's own flags count: `docker run --init img pytest` still runs it.
    # A lone `-V` or `-v` prints the version only for the runners listed above: `pytest -v`
    # and `ctest -V` are verbose and run the suite.
    if any(word in _INFO_FLAGS for word in tail):
        return False
    return not (tail == ["-V"] and name in _CAPITAL_V_IS_VERSION
                or tail == ["-v"] and name in _V_IS_VERSION)


def _reads_script_from_stdin(words):
    """Whether the command is a shell that runs its stdin as a script: `bash`, `sh -s arg`,
    `ssh host`. With a script or a remote command (`bash deploy.sh`, `ssh host 'cat > f'`),
    stdin is that command's data."""
    for i in range(len(words) - 1, -1, -1):
        name = os.path.basename(words[i])
        if name in _SHELLS:
            args = words[i + 1:]
            operand = _shell_operand(args)
            return operand == len(args) or "-s" in args[:operand]
        if name == "ssh":
            # `ssh host` runs stdin itself; `ssh host 'bash -s'` hands it to a remote shell.
            remote = _ssh_remote_command(words[i:])
            if not remote:
                return remote == []
            segments = list(_command_segments(" ".join(remote)))
            return bool(segments) and _reads_script_from_stdin(segments[-1])
    return False


def _heredoc_scripts(cmd):
    """The bodies of heredocs fed to a shell (`bash <<EOF`, `ssh host <<EOF`); a heredoc
    piped into one (`cat <<EOF | bash`) is not read."""
    for match in _HEREDOC_RE.finditer(cmd or ""):
        line = cmd[cmd.rfind("\n", 0, match.start()) + 1:match.start()]
        segments = list(_command_segments(line))
        if segments and _reads_script_from_stdin(segments[-1]):
            yield match.group(4) or ""


@memoize_text()
def bash_runs_tests(cmd):
    """Whether a shell command runs a test suite. Each command of the line is checked on its
    own words, so a runner named in a commit message, an echo, a search, a heredoc body or a
    comment does not count, nor does a runner asked only for its version or help. The
    runner may sit behind a wrapper (`timeout`, `docker compose exec`, `bash -c`), and a
    script handed to a shell (`bash -c`, `bash <<EOF`, `find -exec`) is checked as commands."""
    return (any(_test_run_segment(words) for words in _command_segments(cmd))
            or any(bash_runs_tests(body) for body in _heredoc_scripts(cmd))
            or any(bash_runs_tests(inner) for inner in _substitutions(cmd)))


# Static checks: a typecheck or a linter. They prove the code compiles and follows its
# rules, not that it behaves, so a session verified only this way earns half credit.
# Package-manager scripts reuse the test regex's flag/filter prefix.
_PM_PREFIX = (r'(?:npm|yarn|pnpm|bun)(?:\s+(?:(?:--filter|-F|-C|--dir|--prefix|-w|--workspace|--cwd)'
              r'(?:=[^\s;&|)]+|\s+[^\s;&|)]+)'
              r'|(?!(?:--filter|-F|-C|--dir|--prefix|-w|--workspace|--cwd)(?:[\s=]|$))'
              r'-[-\w]*(?:=[^\s;&|)]+)?(?:\s+[^-\s;&|)][^\s;&|)]*)?'
              r'|workspace\s+[^\s;&|)]+))*?\s+(?:run\s+)?')
# A `:suffix` script that generates, updates or installs (`types:generate`,
# `check:updates`) checks nothing; fixers such as `lint:fix` still fail on what they
# cannot fix, so they count.
_PM_STATIC_SCRIPT_RE = re.compile(
    r'^' + _PM_PREFIX + r'(?:typecheck|type-check|types|tsc|lint|check)'
    r'(?::(?!(?:gen|generate|codegen|update|updates|upgrade|outdated|install|setup|init|clean)\b)'
    r'[\w-]+)?(?=$|\s)', re.I)
_CARGO_STATIC_RE = re.compile(
    r'^cargo(?:\s+(?:\+\S+|-[-\w]*(?:=\S+)?))*?\s+(?:check|clippy)(?=$|\s)', re.I)
_STATIC_TOOLS = frozenset({
    "tsc", "vue-tsc", "svelte-check", "eslint", "oxlint", "stylelint", "mypy", "pyright",
    "flake8", "pylint", "staticcheck", "swiftlint", "ktlint", "rubocop", "phpstan", "psalm",
})
# Tools that are a static check only with this subcommand.
_STATIC_SUBCOMMANDS = {"biome": {"check", "lint", "ci"}, "ruff": {"check"}, "go": {"vet"},
                       "golangci-lint": {"run"}}
# Launchers that run the rest of the line as the command (`npx eslint`, `uv run mypy`,
# `time pnpm typecheck`). A value is the subcommand that must follow; 1 means none.
_LAUNCHERS = {"npx": 1, "pnpx": 1, "bunx": 1, "uvx": 1, "time": 1, "command": 1, "env": 1, "nice": 1,
              "sudo": 1, "xargs": 1, "npm": ("exec", "x"), "pnpm": ("exec", "dlx"),
              "yarn": ("exec", "dlx"), "bun": ("x",), "uv": ("run",), "poetry": ("run",),
              "pipenv": ("run",), "pipx": ("run",), "pdm": ("run",), "hatch": ("run",), "bundle": ("exec",),
              "python": ("-m",), "python3": ("-m",)}
# Per launcher, the flags that take the next word as their value (`nice -n 10`,
# `npx -p pkg`). The same letter is boolean elsewhere (`sudo -n`, `time -p`).
_LAUNCHER_VALUE_FLAGS = {
    "nice": {"-n"}, "npx": {"-p", "--package"}, "pnpx": {"-p", "--package"},
    "bunx": {"-p", "--package"}, "yarn": {"-p", "--package"}, "pnpm": {"--package"},
    "sudo": {"-u", "--user", "-g", "--group"}, "env": {"-u", "--unset"},
    "xargs": {"-I", "-n", "-P", "-L", "-d"}, "time": {"-o", "-f"},
}
_ASSIGNMENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
# A heredoc body is data, not commands: `cat <<EOF ... EOF` drops from the scan. The
# rest of the opener line stays (`cat <<EOF | mypy -`); `<<<` here-strings and `1 << 3`
# shifts are not heredocs, and `<<-` allows a tab-indented terminator.
_HEREDOC_RE = re.compile(
    r"(?<!<)<<-?(?!<)\s*(['\"]?)([A-Za-z_][\w.-]*)\1([^\n]*)(?:\n(.*?))??(?:\n[ \t]*\2[ \t]*(?=\n|\Z)|\Z)",
    re.S)
# Outside quotes, a `#` that starts a word comments out the rest of its line and a
# newline ends a command. Quoted strings and escapes match first, so a `#` or a newline
# inside them, or a `#` inside a word, stays; a backslash-newline joins the lines.
_SHELL_TEXT_RE = re.compile(
    r"""('[^']*'|"(?:\\.|[^"\\])*"|\\.)|(?:^|(?<=[\s;&|()]))#[^\n]*|\n""", re.M | re.S)
_SEPARATORS = frozenset({";", "&&", "||", "|", "&", "(", ")"})
# Flags that only print information: the tool did not check anything.
_INFO_FLAGS = frozenset({"--init", "--version", "--help", "-h"})
# `-v`/`-V` print the version only as the sole argument (`tsc -v`, `mypy -V`); with a
# target they mean verbose (`mypy -v gnomon`), which still checks.
_VERSION_ONLY = frozenset({"-v", "-V"})


def _shell_text_part(match):
    kept = match.group(1)
    if kept is not None:
        return " " if kept == "\\\n" else kept
    return ";" if match.group(0) == "\n" else ""


def _command_segments(cmd):
    """The word lists of each command in a shell line, split on separators outside
    quotes; heredoc bodies and comments are skipped. Each call gets fresh lists."""
    for segment in _command_segment_tuples(cmd):
        yield list(segment)


@memoize_text()
def _command_segment_tuples(cmd):
    return tuple(tuple(segment) for segment in _parse_command_segments(cmd))


def _parse_command_segments(cmd):
    text = _SHELL_TEXT_RE.sub(_shell_text_part, _HEREDOC_RE.sub(r"\3", cmd or ""))
    lexer = shlex.shlex(text, posix=True, punctuation_chars=";&|()")
    lexer.commenters = ""
    lexer.whitespace_split = True
    segment = []
    try:
        for token in lexer:
            if token in _SEPARATORS or set(token) <= set(";&|()"):
                if segment:
                    yield segment
                segment = []
            else:
                segment.append(token)
    except ValueError:
        return
    if segment:
        yield segment


def _skip_launcher_args(words, launcher):
    """Drop the flags (and their values) and env assignments a launcher takes before
    the command it runs."""
    value_flags = _LAUNCHER_VALUE_FLAGS.get(launcher, ())
    while words:
        if words[0] == "--" or _ASSIGNMENT_RE.match(words[0]):
            words = words[1:]
        elif words[0] in value_flags:
            words = words[2:]
        elif words[0].startswith("-"):
            words = words[1:]
        else:
            break
    return words


def _is_static_command(words):
    if any(word in _INFO_FLAGS for word in words[1:]):
        return False
    # Yarn 1's built-in `yarn check` verifies the lockfile and wins over a `check`
    # script; `yarn run check` runs the script.
    if os.path.basename(words[0]) == "yarn" and words[1:2] == ["check"]:
        return False
    joined = " ".join(words)
    if _PM_STATIC_SCRIPT_RE.match(joined) or _CARGO_STATIC_RE.match(joined):
        return True
    head = os.path.basename(words[0])
    if head in ("pnpm", "yarn", "bun") and len(words) > 1:
        head, words = words[1], words[1:]   # a package manager running a local binary
    if len(words) == 2 and words[1] in _VERSION_ONLY:
        return False
    if head in _STATIC_TOOLS:
        return True
    return len(words) > 1 and words[1] in _STATIC_SUBCOMMANDS.get(head, ())


def _segment_runs(words, is_command):
    """Whether a segment runs a command `is_command` accepts, directly or through
    launchers (`npx eslint`, `time pnpm exec tsc`)."""
    while words and _ASSIGNMENT_RE.match(words[0]):
        words = words[1:]
    # Check the command at every level, then peel one launcher and look again.
    while words:
        if is_command(words):
            return True
        name = os.path.basename(words[0])
        if name == "command" and len(words) > 1 and words[1] in ("-v", "-V"):
            return False   # `command -v eslint` looks the tool up, like `which`
        launcher = _LAUNCHERS.get(name)
        if launcher == 1:
            words = _skip_launcher_args(words[1:], name)
        elif launcher and len(words) > 1 and words[1] in launcher:
            words = _skip_launcher_args(words[2:], name)
        else:
            return False
    return False


@memoize_text()
def bash_runs_static_check(cmd):
    """Whether a shell command runs a typecheck or a linter. The tool must be the command a
    segment runs, directly or through a launcher: installing it or looking it up is not."""
    return any(_segment_runs(words, _is_static_command) for words in _command_segments(cmd))


# Shell tools that read a browser or simulator back: `agent-browser` with a verb that
# returns the page (an image, the accessibility tree, a script's value, the console),
# a simulator or device screenshot, and Playwright's one-shot screenshot.
_AGENT_BROWSER_INSPECT_VERBS = frozenset({"screenshot", "snapshot", "eval", "console",
                                          "errors", "get", "is"})
# `agent-browser` global flags that take the next word as their value, kept by hand from
# the forms seen in transcripts. An unlisted one hides the verb behind its value, so the
# check is missed (never over-credited); `--flag=value` is one word and always skips.
_AGENT_BROWSER_VALUE_FLAGS = frozenset({
    "--session", "--session-name", "--profile", "--cdp", "-p", "--provider", "--state",
    "--proxy", "--headers", "--user-agent", "--executable-path", "--args", "--extension",
    "--device"})
_ADB_VALUE_FLAGS = frozenset({"-s", "-t", "-H", "-P", "-L"})


def _skip_flags(words, value_flags):
    while words and words[0].startswith("-"):
        words = words[2:] if words[0] in value_flags else words[1:]
    return words


def _is_inspect_command(words):
    head = os.path.basename(words[0])
    if any(word in _INFO_FLAGS for word in words[1:]):
        return False
    if head == "agent-browser":
        rest = _skip_flags(words[1:], _AGENT_BROWSER_VALUE_FLAGS)
        # `console --clear` and `errors --clear` empty the log instead of reading it.
        return (bool(rest) and rest[0] in _AGENT_BROWSER_INSPECT_VERBS
                and "--clear" not in rest[1:])
    if head == "xcrun":
        # `xcrun simctl io <device> screenshot <file>`: the device sits at words[3].
        return words[1:3] == ["simctl", "io"] and words[4:5] == ["screenshot"]
    if head == "adb":
        rest = _skip_flags(words[1:], _ADB_VALUE_FLAGS)
        return rest[:1] in (["exec-out"], ["shell"]) and rest[1:2] == ["screencap"]
    return head == "playwright" and words[1:2] == ["screenshot"]


# Container runtimes whose `exec` runs a command inside a container, with the `exec` flags
# that take a value. The container (or compose service) name follows the flags.
_CONTAINER_EXEC_VALUE_FLAGS = frozenset({"-e", "--env", "--env-file", "-u", "--user", "-w",
                                         "--workdir", "--detach-keys", "--index"})
# Global flags that take a value before the subcommand (`kubectl -n staging exec`,
# `docker --context remote exec`).
_CONTAINER_GLOBAL_VALUE_FLAGS = frozenset({
    "-n", "--namespace", "--context", "--cluster", "--kubeconfig", "-s", "--server",
    "--user", "--token", "-H", "--host", "-c", "--config", "-l", "--log-level",
    "-f", "--file", "-p", "--project-name", "--profile", "--env-file"})


# Every shell browser check names one of these tools.
_INSPECT_TOOL_RE = re.compile(r"agent-browser|simctl|screencap|playwright")


def _container_exec_command(words):
    """The command a container exec runs (`docker exec -w /app web <cmd>`, `docker compose
    exec app <cmd>`, `kubectl exec pod -- <cmd>`), or None when the words are not one."""
    name = os.path.basename(words[0])
    rest = _skip_flags(words[1:], _CONTAINER_GLOBAL_VALUE_FLAGS)
    if name == "kubectl":
        if rest[:1] != ["exec"] or "--" not in rest:
            return None
        return rest[rest.index("--") + 1:]
    if name == "docker" and rest[:1] in (["container"], ["compose"]):
        rest = _skip_flags(rest[1:], _CONTAINER_GLOBAL_VALUE_FLAGS)   # `compose -f x.yml`
    elif name not in ("docker", "podman", "docker-compose"):
        return None
    if rest[:1] != ["exec"]:
        return None
    rest = _skip_flags(rest[1:], _CONTAINER_EXEC_VALUE_FLAGS)
    return rest[1:]   # past the container or service name


def _inspect_segment(words):
    """Whether a segment runs a browser check, directly or behind the wrappers a shell test
    may sit behind: launchers, `timeout`, `rtk`, a container exec or a shell's `-c` script."""
    while words and _ASSIGNMENT_RE.match(words[0]):
        words = words[1:]
    while words:
        if _is_inspect_command(words):
            return True
        name = os.path.basename(words[0])
        if name in _SHELL_KEYWORDS:
            words = words[1:]
            continue
        if name == "rtk":
            words = words[2:] if words[1:2] == ["proxy"] else words[1:]
            continue
        if name in _WRAPPERS:
            words = _skip_wrapper_args(words[1:], _WRAPPERS[name])
            if name == "timeout":
                words = words[1:]   # the duration
            continue
        inner = _container_exec_command(words)
        if inner is not None:
            words = inner
            continue
        if name == "command" and words[1:2] in (["-v"], ["-V"]):
            return False   # `command -v agent-browser` looks the tool up
        if name in _NOT_RUNNERS:
            return False   # `echo bash -c "agent-browser screenshot"` only prints it
        launcher = _LAUNCHERS.get(name)
        if launcher == 1:
            words = _skip_launcher_args(words[1:], name)
        elif launcher and len(words) > 1 and words[1] in launcher:
            words = _skip_launcher_args(words[2:], name)
        else:
            script = _shell_script(words)
            return script is not None and bash_inspects_result(script)
    return False


@memoize_text()
def bash_inspects_result(cmd):
    """Whether a shell command reads a browser or simulator back (Verification evidence,
    like `mcp_inspects_result`): opening, clicking or waiting changes the page and does
    not count, and neither does a command that only names the tool in its text. The check
    may run inside a container or a script handed to a shell, as a shell test may."""
    if not _INSPECT_TOOL_RE.search(cmd or ""):
        return False   # most Bash calls: skip the parsing
    return (any(_inspect_segment(words) for words in _command_segments(cmd))
            or any(bash_inspects_result(body) for body in _heredoc_scripts(cmd))
            or any(bash_inspects_result(inner) for inner in _substitutions(cmd)))

# A browser or simulator tool that looks at the result (Verification evidence). Navigating,
# clicking or typing changes the page; these read it back.
_BROWSER_INSPECT_HINTS = ("screenshot", "snapshot", "console", "network", "evaluate",
                          "page_text", "read_page", "get_text", "elements", "describe",
                          "dump", "accessibility", "inspect", "assert", "expect", "verify",
                          "javascript")
# Simulator servers that `MCP_SERVER_HINTS` does not file as `browser` (kept out of it so
# the Tool command categories do not move), and the `computer` actions that read the screen.
_SIMULATOR_SERVER_HINTS = ("simulator", "xcodebuild")
_SCREEN_READING_ACTIONS = frozenset({"screenshot", "zoom"})
# A tool-name part that changes the browser's state rather than reading it
# (`emulate_network`, `browser_network_state_set`, `clear_console`).
_STATE_CHANGING_PARTS = frozenset({"emulate", "set", "clear", "reset", "throttle",
                                   "toggle", "override"})


def mcp_inspects_result(name, inp=None):
    """Whether an MCP call is a browser or simulator check: a `browser` or simulator server
    (Chrome, Playwright, a mobile or iOS simulator) and a tool name that reads the result,
    or a `computer` call whose action reads the screen. Only the server name decides: the
    tool-name fallback would let `describe_table` pass as a browser."""
    parts = (name or "").split("__")
    if len(parts) < 3 or parts[0] != "mcp":
        return False
    server, tool = parts[1], parts[-1]
    # A scraper or crawler reads someone else's site, not the app under change.
    if any(hint in server.lower() for hint in ("scraper", "crawl")):
        return False
    if (classify_mcp_subcategory(server) != "browser"
            and not any(hint in server.lower() for hint in _SIMULATOR_SERVER_HINTS)):
        return False
    if tool == "computer":
        return isinstance(inp, dict) and inp.get("action") in _SCREEN_READING_ACTIONS
    if _STATE_CHANGING_PARTS.intersection(re.split(r"[_-]", tool.lower())):
        return False
    return any(hint in tool.lower() for hint in _BROWSER_INSPECT_HINTS)

_SHELL_KNOWLEDGE_RE = re.compile(
    r'(?:^|[\s;&|(/])('
    r'codegraph\s+(?:explore|search|query)'
    r'|graphify'
    r'|gh\s+(?:issue|pr)\s+view'
    r')(?=$|[\s;&|):])',
    re.IGNORECASE,
)


def bash_runs_knowledge(cmd):
    return bool(_SHELL_KNOWLEDGE_RE.search(cmd or ""))


def _extract_clis(command):
    """Return the known-CLI heads invoked in a shell command (one per &&/|/;-separated part)."""
    found = []
    for part in _CLI_SPLIT.split(command or ""):
        toks = part.strip().split()
        i = 0
        while i < len(toks) and ("=" in toks[i] and not toks[i].startswith("-")):
            i += 1  # skip leading VAR=val env assignments
        if i < len(toks):
            head = toks[i].split("/")[-1]
            if head in KNOWN_CLIS:
                found.append(head)
    return found


def _is_compounding_path(path):
    """True if a write target is a compounding artifact (project memory / instructions / ADRs)."""
    return bool(path) and bool(_COMPOUNDING_RX.search(_norm_path_seps(path)))


def _canon_mcp_server(server, tool=""):
    """Normalize MCP server bucket names so plugin-wrapped Cursor tools collapse to the vendor.

    Cursor sometimes records `mcp__plugin__atlassian_atlassian_get_jira_issue` alongside
    `mcp__atlassian__get_jira_issue`; without this, mcp_servers_distinct is inflated."""
    s = str(server or "")
    if s.lower() != "plugin":
        return s
    t = str(tool or "").lower()
    m = re.match(r"^([a-z][a-z0-9-]*)_\1(?:_|$)", t)
    if m:
        return m.group(1)
    m = re.match(r"^([a-z][a-z0-9-]+?)_", t)
    if m and m.group(1) not in ("plugin", "tool", "get", "list", "search"):
        return m.group(1)
    return s


def _canon_tool(name):
    """Normalize Pi/opencode/Gemini lower-case tool names to the Claude-style taxonomy."""
    n = str(name or "tool")
    key = n.lower().replace("-", "_")
    leaf = key.rsplit(".", 1)[-1]
    mapping = {
        "bash": "Bash", "shell": "Bash", "exec": "Bash", "run": "Bash",
        "run_shell_command": "Bash",
        "read": "Read", "read_file": "Read",
        "grep": "Grep", "search_file_content": "Grep", "find_line_numbers": "Grep",
        "glob": "Glob", "list": "Glob", "ls": "Glob",
        "edit": "Edit", "patch": "Edit",
        "write": "Write", "write_file": "Write",
        "multi_edit": "MultiEdit",
        "todowrite": "TodoWrite", "todo_write": "TodoWrite", "todoread": "TodoRead",
        "task": "Agent", "agent": "Agent", "webfetch": "WebFetch", "web_fetch": "WebFetch",
        "websearch": "WebSearch", "web_search": "WebSearch",
    }
    if leaf in {"spawn_agent", "delegate", "dispatch_agent"}:
        return "Agent"
    return mapping.get(key, mapping.get(leaf, n))


def _canon_input(name, inp):
    """Normalize common argument names enough for churn/test metrics to work."""
    if not isinstance(inp, dict):
        return {}
    out = dict(inp)
    cname = _canon_tool(name)
    if cname == "Bash":
        out.setdefault("command", out.get("cmd") or out.get("command") or out.get("script") or "")
    elif cname in ("Read", "Write", "Edit", "MultiEdit"):
        if "filePath" in out and "file_path" not in out:
            out["file_path"] = out["filePath"]
        if "path" in out and "file_path" not in out:
            out["file_path"] = out["path"]
    if cname == "Write" and "content" not in out:
        out["content"] = out.get("text") or ""
    if cname == "Edit":
        out.setdefault("old_string", out.get("oldString") or out.get("old") or "")
        out.setdefault("new_string", out.get("newString") or out.get("new") or out.get("content") or "")
    if cname == "Agent":
        st = (out.get("subagent_type") or out.get("subagentType")
              or out.get("agent_type") or "general-purpose")
        if st in ("generalPurpose", "unspecified", ""):
            st = "general-purpose"
        out["subagent_type"] = st
    return out
