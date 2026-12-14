"""Verification evidence beyond a shell test run: a browser or simulator check, and a
static check (typecheck, lint) that counts half."""
import unittest

from gnomon.cli.accumulator import Accumulator, aggregate_ordered
from gnomon.scoring.aq import compute_aq
from gnomon.taxonomy import (bash_inspects_result, bash_runs_static_check, bash_runs_tests,
                              mcp_inspects_result)
from tests.test_gnomon import _sample_stats
from tests.test_accumulator import _fact_event, _facts_for, _tool_result_event

SESSION = ("claude", "s1")


def _edits():
    return [
        {"name": "Edit", "target": "/repo/src/a.tsx", "cwd": "/repo", "order": 1,
         "file_class": "code", "loc": 90, "_session_key": SESSION},
        {"name": "Edit", "target": "/repo/src/b.tsx", "cwd": "/repo", "order": 2,
         "file_class": "code", "loc": 10, "_session_key": SESSION},
    ]


def _check(order, tool_use_id, **flags):
    fact = {"name": "mcp__playwright__browser_take_screenshot", "target": "", "cwd": "/repo",
            "order": order, "tool_use_id": tool_use_id, "_session_key": SESSION}
    fact.update(flags)
    return fact


class BrowserCheckNameTest(unittest.TestCase):
    def test_inspecting_tools_of_browser_and_simulator_servers_are_checks(self):
        for name in ("mcp__playwright__browser_take_screenshot",
                     "mcp__playwright__browser_snapshot",
                     "mcp__claude-in-chrome__read_console_messages",
                     "mcp__claude-in-chrome__read_network_requests",
                     "mcp__claude-in-chrome__get_page_text",
                     "mcp__chrome-devtools__evaluate_script",
                     "mcp__mobile-mcp__mobile_take_screenshot",
                     "mcp__mobile-mcp__mobile_list_elements_on_screen",
                     "mcp__argent__describe_ui", "mcp__claude-in-chrome__javascript_tool",
                     "mcp__ios-simulator__screenshot", "mcp__ios-simulator__ui_describe_all",
                     "mcp__XcodeBuildMCP__screenshot", "mcp__XcodeBuildMCP__describe_ui",
                     "mcp__playwright__browser_network_requests",
                     "mcp__chrome-devtools__list_console_messages"):
            self.assertTrue(mcp_inspects_result(name), name)

    def test_the_computer_tool_counts_only_when_it_reads_the_screen(self):
        name = "mcp__claude-in-chrome__computer"
        for action in ("screenshot", "zoom"):
            self.assertTrue(mcp_inspects_result(name, {"action": action}), action)
        for inp in ({"action": "left_click"}, {"action": "type"}, {}, None):
            self.assertFalse(mcp_inspects_result(name, inp), inp)

    def test_navigating_clicking_and_other_servers_are_not_checks(self):
        for name in ("mcp__playwright__browser_navigate", "mcp__playwright__browser_click",
                     "mcp__claude-in-chrome__tabs_create_mcp",
                     "mcp__mobile-mcp__mobile_launch_app",
                     "mcp__figma__get_screenshot", "mcp__engram__mem_search",
                     "Bash", "mcp__playwright", "mcp__clickhouse__describe_table",
                     "mcp__docs__read_page", "mcp__firecrawl-scraper__scrape_page_text",
                     "mcp__web-scraper__get_text", "mcp__browser-crawl__get_page_text",
                     "mcp__chrome-devtools__emulate_network",
                     "mcp__playwright__browser_network_state_set",
                     "mcp__chrome-devtools__clear_console"):
            self.assertFalse(mcp_inspects_result(name), name)


class BrowserCheckCoverageTest(unittest.TestCase):
    def test_a_successful_check_after_the_first_code_write_covers_the_session(self):
        # MCP results usually carry no is_error flag; a seen result that is not an
        # error is a success (recorded as None).
        result = aggregate_ordered([_edits() + [_check(3, "t1", browser_check=True)]],
                                   tool_result_is_error={(*SESSION, "t1"): None})
        self.assertEqual(result["test_covered"], 1)
        self.assertEqual(result["browser_checked"], 1)

    def test_a_check_before_the_first_code_write_does_not_cover(self):
        result = aggregate_ordered([[_check(0.5, "t1", browser_check=True)] + _edits()],
                                   tool_result_is_error={(*SESSION, "t1"): None})
        self.assertEqual(result["test_covered"], 0)
        self.assertEqual(result["browser_checked"], 0)

    def test_an_errored_or_unseen_check_does_not_cover(self):
        errored = aggregate_ordered([_edits() + [_check(3, "t1", browser_check=True)]],
                                    tool_result_is_error={(*SESSION, "t1"): True})
        unseen = aggregate_ordered([_edits() + [_check(3, "t1", browser_check=True)]],
                                   tool_result_is_error={})
        self.assertEqual((errored["test_covered"], unseen["test_covered"]), (0, 0))

    def test_a_shell_test_still_needs_an_explicit_success(self):
        test_run = {"name": "Bash", "target": "", "cwd": "/repo", "order": 3,
                    "tool_use_id": "t1", "_session_key": SESSION, "runs_tests": True}
        unflagged = aggregate_ordered([_edits() + [test_run]],
                                      tool_result_is_error={(*SESSION, "t1"): None})
        passed = aggregate_ordered([_edits() + [test_run]],
                                   tool_result_is_error={(*SESSION, "t1"): False})
        self.assertEqual((unflagged["test_covered"], passed["test_covered"]), (0, 1))
        self.assertEqual(passed["browser_checked"], 0)


class BrowserCheckThroughTheAccumulatorTest(unittest.TestCase):
    def _session(self, result_flag, source="claude",
                 tool=("mcp__playwright__browser_take_screenshot", {})):
        acc = Accumulator()
        acc.begin_file(source, "f.jsonl")
        for i, path in enumerate(("src/a.tsx", "src/b.tsx")):
            acc.observe(_fact_event("s1", "2026-01-01T00:00:0%dZ" % i, "Write",
                                    {"file_path": path, "content": "x\n"}), None, None)
        acc.observe(_fact_event("s1", "2026-01-01T00:00:02Z", tool[0], tool[1],
                                tool_use_id="shot"), None, None)
        result = _tool_result_event("s1", "2026-01-01T00:00:03Z", "shot")
        if result_flag == "missing":
            result["message"]["content"][0].pop("is_error")
        else:
            result["message"]["content"][0]["is_error"] = result_flag
        acc.observe(result, None, None)
        return aggregate_ordered([_facts_for(acc, source, "s1")], acc._tool_result_is_error)

    def test_an_mcp_screenshot_without_an_error_flag_covers_the_session(self):
        agg = self._session("missing")
        self.assertEqual((agg["eligible"], agg["test_covered"], agg["browser_checked"]),
                         (1, 1, 1))

    def test_an_mcp_screenshot_that_errored_does_not(self):
        agg = self._session(True)
        self.assertEqual((agg["test_covered"], agg["browser_checked"]), (0, 0))

    def test_a_computer_screenshot_covers_the_session_and_a_click_does_not(self):
        shot = ("mcp__claude-in-chrome__computer", {"action": "screenshot"})
        click = ("mcp__claude-in-chrome__computer", {"action": "left_click"})
        self.assertEqual(self._session("missing", tool=shot)["browser_checked"], 1)
        self.assertEqual(self._session("missing", tool=click)["browser_checked"], 0)

    def test_outside_claude_a_result_without_a_flag_is_unknown_not_success(self):
        # Codex sets is_error only when the output parses with a boolean `success`.
        agg = self._session("missing", source="codex")
        self.assertEqual((agg["eligible"], agg["test_covered"], agg["browser_checked"]),
                         (1, 0, 0))
        agg = self._session(False, source="codex")
        self.assertEqual((agg["test_covered"], agg["browser_checked"]), (1, 1))

def _bash(order, tool_use_id, **flags):
    fact = {"name": "Bash", "target": "", "cwd": "/repo", "order": order,
            "tool_use_id": tool_use_id, "_session_key": SESSION}
    fact.update(flags)
    return fact


class StaticCheckCommandTest(unittest.TestCase):
    def test_typecheck_and_lint_commands_are_static_checks(self):
        for cmd in ("pnpm typecheck", "pnpm type-check", "pnpm run typecheck",
                    "pnpm --filter web lint", "npm run lint", "yarn lint:fix",
                    "pnpm check:boundaries", "npx tsc --noEmit", "tsc -b", "vue-tsc --noEmit",
                    "eslint src", "npx biome check .", "ruff check .", "mypy gnomon",
                    "pyright", "cargo check", "cargo clippy --all-targets",
                    "cargo +nightly clippy", "go vet ./...", "golangci-lint run",
                    "swiftlint", "rubocop", "phpstan analyse", "npx eslint src", "uv run mypy gnomon",
                    "python -m mypy gnomon", "./node_modules/.bin/eslint .",
                    "pnpm exec tsc --noEmit", "bundle exec rubocop", "FORCE_COLOR=0 eslint src",
                    "cd web && pnpm lint", "time pnpm typecheck", "env CI=1 npm run lint",
                    "time cargo clippy", "nice -n 10 mypy .", "npx -p typescript tsc",
                    "env NODE_ENV=ci eslint src", "npm exec -- eslint src", "npm x eslint src",
                    "sudo -E ruff check .", "uvx ruff check .", "pipx run mypy .",
                    "sudo -n ruff check .", "time -p mypy .", "xargs -n 1 eslint",
                    "sudo -u ci eslint src", "bunx -p typescript tsc",
                    "yarn dlx -p typescript tsc", "pnpm dlx --package typescript tsc",
                    "env -u FOO eslint src", "time -o out.txt mypy .", "xargs -I {} eslint {}",
                    "pnpm eslint .", "yarn tsc --noEmit", "bun eslint src",
                    "eslint --fix src", "ruff check --fix .", "mypy -v gnomon",
                    "cd web\npnpm lint", "git add -A && eslint src", "pnpm typecheck:watch",
                    "npm run check:types", "yarn run check", "pnpm check", "npm run check"):
            self.assertTrue(bash_runs_static_check(cmd), cmd)
            self.assertFalse(bash_runs_tests(cmd), cmd)

    def test_other_commands_are_not_static_checks(self):
        for cmd in ("pnpm test", "pnpm build", "cat tsconfig.json", "git commit -m lint",
                    "echo typecheck", "cargo build", "go build ./...", "ruff format .",
                    "pnpm --filter lint build", "orca orchestration check", "ls eslint.config.js",
                    "npm install -D eslint", "pip install mypy", "which tsc",
                    "brew install swiftlint", "uv add pyright", "git log --grep=eslint",
                    "sudo rm -rf build", "xargs rm", "uvx cowsay hi", "pipx run black .",
                    "npm exec -- prettier --write .", "time -p pnpm build", "nice -n 10 make",
                    "command -v eslint", "command -V tsc", "tsc --init", "eslint --version", "tsc --help",
                    "mypy --help", 'git commit -m "fix; eslint ."', "pnpm types:generate",
                    "npm run check:updates", "pnpm lint:init", "yarn typecheck:clean",
                    "tsc -v", "eslint -v", "mypy -V", "yarn check", "yarn check --integrity",
                    "cat <<'EOF' > notes.md\nrun eslint .\neslint .\nEOF",
                    'echo "a | tsc"'):
            self.assertFalse(bash_runs_static_check(cmd), cmd)

    def test_a_comment_ends_at_its_line_and_only_starts_a_word(self):
        for cmd in ("cd web  # frontend\npnpm lint", "curl http://x/#a\npnpm lint",
                    "echo a#b; eslint .", "echo '#'; eslint .", "echo \\# x; eslint ."):
            self.assertTrue(bash_runs_static_check(cmd), cmd)
        for cmd in ("# eslint .", "echo hi # eslint .", 'git commit -m "#12; eslint ."'):
            self.assertFalse(bash_runs_static_check(cmd), cmd)

    def test_a_newline_inside_quotes_does_not_start_a_command(self):
        for cmd in ('git commit -m "x\ntsc"', 'git commit -m "fix\n\ncargo check passes"',
                    "gh pr create --body 'Summary\npnpm typecheck\nmore'"):
            self.assertFalse(bash_runs_static_check(cmd), cmd)
        for cmd in ('git commit -m "a\nb"\npnpm lint', "eslint \\\n  src"):
            self.assertTrue(bash_runs_static_check(cmd), cmd)

    def test_a_heredoc_drops_only_its_body(self):
        for cmd in ('grep x <<< "foo"\npnpm lint', "echo $((1 << 3))\npnpm lint",
                    "cat <<EOF | mypy -\nx = 1\nEOF", "cat <<-EOF\n\teslint .\n\tEOF\npnpm lint"):
            self.assertTrue(bash_runs_static_check(cmd), cmd)


class StaticCheckCoverageTest(unittest.TestCase):
    def test_a_passing_static_check_alone_is_a_static_only_session(self):
        result = aggregate_ordered([_edits() + [_bash(3, "t1", static_check=True)]],
                                   tool_result_is_error={(*SESSION, "t1"): False})
        self.assertEqual((result["test_covered"], result["static_only"]), (0, 1))

    def test_a_test_run_in_the_same_session_takes_the_full_credit(self):
        facts = _edits() + [_bash(3, "t1", static_check=True), _bash(4, "t2", runs_tests=True)]
        result = aggregate_ordered([facts], tool_result_is_error={
            (*SESSION, "t1"): False, (*SESSION, "t2"): False})
        self.assertEqual((result["test_covered"], result["static_only"]), (1, 0))

    def test_a_failed_unflagged_or_early_static_check_does_not_count(self):
        for facts, flag in (([_bash(3, "t1", static_check=True)], True),
                            ([_bash(3, "t1", static_check=True)], None),
                            ([_bash(0.5, "t1", static_check=True)], False)):
            events = (facts + _edits()) if facts[0]["order"] < 1 else (_edits() + facts)
            result = aggregate_ordered([events], tool_result_is_error={(*SESSION, "t1"): flag})
            self.assertEqual(result["static_only"], 0, (facts[0]["order"], flag))


class StaticCheckHalfCreditTest(unittest.TestCase):
    def _verification(self, test_covered, static_only):
        stats = _sample_stats()
        b = stats["behavior"]
        b.update({"eligible_change_sessions": 20, "test_covered_change_sessions": test_covered,
                  "review_covered_change_sessions": 0, "ordered_facts_state": "measured"})
        if static_only is not None:
            b["static_only_change_sessions"] = static_only
        aq = compute_aq(stats)
        axis = next(a for p in aq["pillars"] for a in p["axes"] if a["name"] == "Verification")
        return axis["signals"]

    def test_a_static_only_session_counts_half_a_test_covered_one(self):
        signals = self._verification(test_covered=4, static_only=6)
        self.assertAlmostEqual(signals["test_coverage"], (4 + 0.5 * 6) / 20)
        self.assertEqual(signals["static_only_change_sessions"], 6)

    def test_a_payload_without_the_field_scores_tests_alone(self):
        signals = self._verification(test_covered=4, static_only=None)
        self.assertAlmostEqual(signals["test_coverage"], 4 / 20)


class StaticCheckThroughTheAccumulatorTest(unittest.TestCase):
    def _session(self, command, is_error):
        acc = Accumulator()
        acc.begin_file("claude", "f.jsonl")
        for i, path in enumerate(("src/a.ts", "src/b.ts")):
            acc.observe(_fact_event("s1", "2026-01-01T00:00:0%dZ" % i, "Write",
                                    {"file_path": path, "content": "x\n"}), None, None)
        acc.observe(_fact_event("s1", "2026-01-01T00:00:02Z", "Bash", {"command": command},
                                tool_use_id="tc"), None, None)
        acc.observe(_tool_result_event("s1", "2026-01-01T00:00:03Z", "tc", is_error=is_error),
                    None, None)
        return aggregate_ordered([_facts_for(acc, "claude", "s1")], acc._tool_result_is_error)

    def test_an_observed_passing_typecheck_is_a_static_only_session(self):
        agg = self._session("pnpm typecheck", False)
        self.assertEqual((agg["eligible"], agg["test_covered"], agg["static_only"]), (1, 0, 1))

    def test_a_failing_typecheck_or_an_install_earns_nothing(self):
        self.assertEqual(self._session("pnpm typecheck", True)["static_only"], 0)
        self.assertEqual(self._session("npm install -D eslint", False)["static_only"], 0)

class BrowserCheckFromTheShellTest(unittest.TestCase):
    def test_commands_that_read_a_browser_or_simulator_back_are_checks(self):
        for cmd in ("agent-browser screenshot /tmp/a.png",
                    "agent-browser --session mirdash screenshot --full /tmp/a.png",
                    "agent-browser --session-name finshot snapshot -i 2>&1 | head -40",
                    "agent-browser eval 'document.title'",
                    "agent-browser console 2>&1 | tail -20",
                    "agent-browser errors",
                    "agent-browser --session $S get url",
                    "agent-browser --session=mirdash screenshot",
                    "agent-browser --headed --json snapshot -i",
                    "agent-browser is visible @e3",
                    "agent-browser open http://localhost:3000 && agent-browser screenshot",
                    "npx agent-browser snapshot",
                    "xcrun simctl io booted screenshot /tmp/s.png",
                    "adb exec-out screencap -p > /tmp/s.png",
                    "adb -s emulator-5554 shell screencap /sdcard/s.png",
                    "npx playwright screenshot http://localhost:3000 /tmp/p.png"):
            self.assertTrue(bash_inspects_result(cmd), cmd)

    def test_acting_on_the_page_or_naming_the_tool_is_not(self):
        for cmd in ("agent-browser open http://localhost:3000",
                    "agent-browser click @e2", "agent-browser wait 4000",
                    "agent-browser set viewport 1920 1080", "agent-browser reload",
                    "agent-browser console --clear", "agent-browser errors --clear",
                    "agent-browser skills get core", "agent-browser session id",
                    # An unlisted flag that takes a value hides the verb: missed, never
                    # over-credited.
                    "agent-browser --timeout 5000 screenshot",
                    "agent-browser screenshot --help", "agent-browser --version",
                    "echo 'run agent-browser screenshot'",
                    "grep -r 'agent-browser snapshot' docs",
                    "git commit -m 'agent-browser screenshot after the fix'",
                    "cat <<EOF\nagent-browser screenshot\nEOF",
                    "xcrun simctl boot 'iPhone 15'", "adb install app.apk",
                    "npx playwright test", "npx playwright install chromium"):
            self.assertFalse(bash_inspects_result(cmd), cmd)


class BrowserCheckBehindWrappersTest(unittest.TestCase):
    def test_a_check_inside_a_container_or_a_shell_script_counts(self):
        for cmd in ("docker exec web agent-browser screenshot /tmp/a.png",
                    "docker exec -it -w /app -e DEBUG=1 web agent-browser snapshot -i",
                    "docker exec --user node web agent-browser --session s get text body",
                    "docker container exec web agent-browser eval 'document.title'",
                    "podman exec web agent-browser screenshot",
                    "docker compose exec -T app agent-browser console",
                    "docker-compose exec app agent-browser errors",
                    "kubectl exec -it web-0 -c app -- agent-browser screenshot",
                    "docker exec web sh -c 'agent-browser open http://x && agent-browser snapshot'",
                    "docker exec web bash -lc \"cd /app && agent-browser get url\"",
                    "timeout 30 agent-browser screenshot /tmp/a.png",
                    "rtk proxy agent-browser snapshot",
                    "docker exec -i web bash <<EOF\nagent-browser screenshot /tmp/a.png\nEOF",
                    "URL=$(docker exec web agent-browser get url)",
                    "kubectl -n staging exec web-0 -- agent-browser screenshot",
                    "kubectl --context prod exec -it web-0 -- agent-browser snapshot",
                    "docker --context remote exec web agent-browser screenshot",
                    "docker -H ssh://box exec web agent-browser get url",
                    "docker exec --workdir=/app web agent-browser screenshot",
                    "docker compose -f compose.e2e.yml -p e2e exec app agent-browser snapshot",
                    "docker-compose -f compose.yml exec app agent-browser screenshot"):
            self.assertTrue(bash_inspects_result(cmd), cmd)

    def test_acting_or_looking_up_inside_a_container_does_not(self):
        for cmd in ("docker exec web agent-browser open http://localhost:3000",
                    "docker exec web agent-browser click @e2",
                    "docker exec -it web agent-browser fill @e1 hello",
                    "docker exec web agent-browser press Enter",
                    "docker exec web which agent-browser",
                    "docker exec web echo agent-browser screenshot",
                    "docker exec web sh -c 'echo agent-browser screenshot'",
                    "kubectl exec web-0 -- agent-browser open http://x",
                    "docker exec web",
                    "kubectl exec web-0 agent-browser screenshot",   # no `--`: not run
                    "docker exec web command -v agent-browser",
                    "docker --context remote ps",
                    "docker ps", "docker compose up -d"):
            self.assertFalse(bash_inspects_result(cmd), cmd)

    def test_a_shell_script_quoted_by_a_text_command_does_not(self):
        # echo and grep only print or search the words; nothing runs the script.
        for cmd in ('echo bash -c "agent-browser screenshot"',
                    'grep -r bash -c "agent-browser screenshot" .',
                    'docker exec web echo sh -c "agent-browser snapshot"'):
            self.assertFalse(bash_inspects_result(cmd), cmd)


class BrowserCheckFromTheShellThroughTheAccumulatorTest(unittest.TestCase):
    def _session(self, command, is_error):
        acc = Accumulator()
        acc.begin_file("claude", "f.jsonl")
        for i, path in enumerate(("src/a.tsx", "src/b.tsx")):
            acc.observe(_fact_event("s1", "2026-01-01T00:00:0%dZ" % i, "Write",
                                    {"file_path": path, "content": "x\n"}), None, None)
        acc.observe(_fact_event("s1", "2026-01-01T00:00:02Z", "Bash", {"command": command},
                                tool_use_id="shot"), None, None)
        result = _tool_result_event("s1", "2026-01-01T00:00:03Z", "shot")
        if is_error == "missing":
            result["message"]["content"][0].pop("is_error")
        else:
            result["message"]["content"][0]["is_error"] = is_error
        acc.observe(result, None, None)
        return aggregate_ordered([_facts_for(acc, "claude", "s1")], acc._tool_result_is_error)

    def test_a_shell_screenshot_after_the_write_covers_the_session(self):
        agg = self._session("agent-browser screenshot /tmp/a.png", False)
        self.assertEqual((agg["eligible"], agg["test_covered"], agg["browser_checked"]),
                         (1, 1, 1))

    def test_a_shell_screenshot_that_errored_or_a_click_does_not(self):
        agg = self._session("agent-browser screenshot /tmp/a.png", True)
        self.assertEqual((agg["test_covered"], agg["browser_checked"]), (0, 0))
        agg = self._session("agent-browser click @e2", False)
        self.assertEqual((agg["test_covered"], agg["browser_checked"]), (0, 0))

    def test_a_shell_screenshot_needs_an_explicit_success_like_a_shell_test(self):
        # MCP results often omit is_error on success; a shell result carries it, so a
        # Bash result without the flag is unknown, as it is for a shell test run.
        agg = self._session("agent-browser screenshot /tmp/a.png", "missing")
        self.assertEqual((agg["test_covered"], agg["browser_checked"]), (0, 0))

    def test_a_shell_test_run_still_covers_the_session_without_a_browser_check(self):
        agg = self._session("pnpm test", False)
        self.assertEqual((agg["test_covered"], agg["browser_checked"]), (1, 0))


if __name__ == "__main__":
    unittest.main()
