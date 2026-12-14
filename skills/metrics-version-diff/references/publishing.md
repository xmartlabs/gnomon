# Offering an audit and an issue

The report stays the only file that leaves the machine. An issue or comment is the one exception, and only with the user's yes. Only axes classified as a suspect measurement qualify. Practice gaps belong to the user, not to gnomon: if the user thinks one is a measurement error, reclassify it as suspect with the reason, and it takes this path.

1. **Offer.** After the five-line chat reply, add one line offering to run `skills/miraudit` on the suspect axes and to draft an issue from what it confirms. Load miraudit from the same repository and ref as this skill. That repository, the one this skill was loaded from (`xmartlabs/gnomon` unless the prompt names another), is `<repo>` below; never the repository you run in. If the user says no or does not answer, stop.
2. **Audit.** Run miraudit on those axes, on the same window. Only its `findings[]` can become an issue. When it confirms nothing, say so and stop.
3. **Check for an existing issue.** For each finding, search the open issues: `gh issue list --repo <repo> --state open --search "<axis or signal name>"`. When one already covers it, draft a comment with the new numbers on that issue. Otherwise draft a new issue.
4. **Draft.** Use miraudit's Phase 5 (`skills/miraudit/scripts/render-issue.py`). Do not write the draft by hand. It holds axis and signal names, contract IDs, the window and numbers. Never a prompt, a path, a session id, or a project or repository name from the corpus.
5. **Publish only on a second yes.** Show the whole draft and wait for the user's approval of that exact text. Publish it with `gh issue create --repo <repo>` or `gh issue comment --repo <repo>`, then return the link.
