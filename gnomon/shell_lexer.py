"""A faster drop-in for the three `shlex` configurations gnomon parses commands with.

`shlex` reads one character at a time from a StringIO, which made shell parsing the
largest single cost of a local run (#176). This tokenizer follows the same posix state
machine with `whitespace_split` on, but consumes runs of ordinary characters with one
regex match. It yields the same tokens and raises the same ValueError at the same point,
so callers that keep the tokens read before an error see the same prefix.
tests/test_shell_lexer.py pins it to `shlex` on generated input."""
import functools
import re

_DOUBLE_QUOTED = re.compile(r'[^"\\]*')


@functools.lru_cache(maxsize=None)
def _plain_run(whitespace, commenters, punctuation):
    special = set(whitespace) | set(commenters) | set(punctuation) | {"'", '"', "\\"}
    return re.compile("[^" + "".join(re.escape(c) for c in sorted(special)) + "]+")


def shell_tokens(text, punctuation="", whitespace=" \t\r\n", comments=False):
    """Tokens of `text` as `shlex.shlex(text, posix=True, punctuation_chars=punctuation)`
    with `whitespace_split = True`, `whitespace` and `commenters` ("#" when `comments`)
    would produce them."""
    commenters = "#" if comments else ""
    plain = _plain_run(whitespace, commenters, punctuation)
    n = len(text)
    i = 0
    while i < n:
        c = text[i]
        if c in whitespace:
            i += 1
            continue
        if c in commenters:
            j = text.find("\n", i)
            i = n if j < 0 else j + 1
            continue
        if c in punctuation:
            j = i + 1
            while j < n and text[j] in punctuation:
                j += 1
            yield text[i:j]
            i = j
            continue
        parts = []
        while i < n:
            c = text[i]
            if c in whitespace:
                i += 1
                break
            if c in commenters:
                j = text.find("\n", i)
                i = n if j < 0 else j + 1
                break
            if c in punctuation:
                break
            if c == "'":
                j = text.find("'", i + 1)
                if j < 0:
                    raise ValueError("No closing quotation")
                parts.append(text[i + 1:j])
                i = j + 1
            elif c == '"':
                i += 1
                while True:
                    run = _DOUBLE_QUOTED.match(text, i)
                    parts.append(run.group())
                    i = run.end()
                    if i >= n:
                        raise ValueError("No closing quotation")
                    if text[i] == '"':
                        i += 1
                        break
                    if i + 1 >= n:
                        raise ValueError("No escaped character")
                    escaped = text[i + 1]
                    if escaped not in '"\\':
                        parts.append("\\")
                    parts.append(escaped)
                    i += 2
            elif c == "\\":
                if i + 1 >= n:
                    raise ValueError("No escaped character")
                parts.append(text[i + 1])
                i += 2
            else:
                run = plain.match(text, i)
                parts.append(run.group())
                i = run.end()
        yield "".join(parts)
