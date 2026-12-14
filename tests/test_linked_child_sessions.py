import unittest
from types import MappingProxyType

from gnomon.cli.accumulator import Accumulator
from gnomon.sources.codex_exec_links import CodexExecLinkIndex


class TestLinkedChildSessions(unittest.TestCase):
    def test_linked_child_ordered_facts_fold_into_parent(self):
        links = CodexExecLinkIndex(MappingProxyType({"child": ("parent", "call")}),
                                   frozenset({("parent", "call")}))
        acc = Accumulator(codex_exec_links=links)
        acc.begin_file("codex", "/tmp/child.jsonl")
        for i, name in enumerate(("Edit", "Bash", "Bash")):
            inp = ({"file_path": f"/r/{i}.py", "new_string": "x", "old_string": ""}
                   if name == "Edit" else {"command": "python3 -m pytest"})
            ev = {"type": "assistant", "sessionId": "child", "isSidechain": True,
                  "cwd": "/r", "timestamp": f"2026-12-03T12:00:0{i}Z",
                  "message": {"role": "assistant", "model": "gpt-5", "content": [
                      {"type": "tool_use", "id": f"e{i}", "name": name, "input": inp}]}}
            acc.observe(ev, None, None)
        self.assertEqual(set(acc.session_ordered_tools), {("claude", "parent")})
        self.assertEqual(len(acc.session_ordered_tools[("claude", "parent")]), 3)
        source = acc.to_source_stats("codex", None, None)
        self.assertEqual(source["behavior"]["eligible_change_sessions"], 0)

    def test_source_sessions_excludes_linked_child(self):
        links = CodexExecLinkIndex(MappingProxyType({"child": ("parent", "call")}), frozenset())
        acc = Accumulator(codex_exec_links=links)
        acc.begin_file("codex", "/tmp/child.jsonl")
        acc.observe({"type": "assistant", "sessionId": "child", "timestamp": "2026-12-03T12:00:00Z",
                     "message": {"role": "assistant", "content": []}}, None, None)
        stats = acc.to_corpus_stats(None, None, False)
        self.assertEqual(stats["corpus"]["sources"]["codex"]["sessions"], 0)


if __name__ == "__main__":
    unittest.main()
