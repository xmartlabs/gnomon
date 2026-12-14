"""#176: Codex code-mode parsing without character loops.

`_js_code_mask`, `_js_literal`, `_js_template_text` and `_codex_call_is_unconditional`
run on every Codex exec compositor call. They moved to compiled regexes; each test
checks the new code against the loop it replaced, kept here as the specification.
"""
import ast
import random
import re
import unittest

from gnomon.sources.codex import (
    _JS_MAX_DEPTH, _JS_TEMPLATE_ESCAPES, _UnsupportedJsPayload, _codex_call_is_unconditional,
    _js_code_mask, _js_literal, _js_template_text,
)


def _reference_js_code_mask(text):
    """The character loop `_js_code_mask` replaced (#176), kept as its specification."""
    masked = list(text)
    index = 0
    while index < len(text):
        if text[index] in "\"'`":
            quote = text[index]
            masked[index] = " "
            index += 1
            escaped = False
            while index < len(text):
                current = text[index]
                masked[index] = " "
                index += 1
                if escaped:
                    escaped = False
                elif current == "\\":
                    escaped = True
                elif current == quote:
                    break
            continue
        if text.startswith("//", index):
            while index < len(text) and text[index] not in "\r\n":
                masked[index] = " "
                index += 1
            continue
        if text.startswith("/*", index):
            masked[index:index + 2] = [" ", " "]
            index += 2
            while index < len(text) and not text.startswith("*/", index):
                masked[index] = " "
                index += 1
            if index < len(text):
                masked[index:index + 2] = [" ", " "]
                index += 2
            continue
        index += 1
    return "".join(masked)


class JsCodeMaskTest(unittest.TestCase):
    def test_masks_strings_and_comments_like_the_character_loop(self):
        cases = [
            'const a = "x // y"; tools.exec_command({cmd: `ls ${d}`}) // done',
            "let s = 'it\\'s'; /* tools.x( */ tools.y({})",
            'unterminated "string\nwith newline',
            "trailing backslash 'abc\\",
            "open /* block\n never closed",
            "line // comment\r\nnext",
            "",
        ]
        rng = random.Random(176)
        alphabet = "ab \"'`/\\*\n\r{}();"
        cases += ["".join(rng.choice(alphabet) for _ in range(rng.randint(0, 40)))
                  for _ in range(5000)]
        for text in cases:
            self.assertEqual(_js_code_mask(text), _reference_js_code_mask(text), repr(text))


def _reference_js_template_text(body):
    """The character loop `_js_template_text` replaced (#176). Decode a template literal body to the string the script passed.

    Only the simple escapes are decoded; any other (\\u, \\x, octal, ...) leaves the
    call unparsed, so a command never pairs on text that differs from what ran.
    """
    out = []
    index = 0
    while index < len(body):
        current = body[index]
        if current == "\\":
            index += 1
            if index >= len(body) or body[index] not in _JS_TEMPLATE_ESCAPES:
                raise _UnsupportedJsPayload()
            out.append(_JS_TEMPLATE_ESCAPES[body[index]])
        else:
            out.append(current)
        index += 1
    return "".join(out)


def _reference_js_skip_ws(text, index):
    while index < len(text) and text[index].isspace():
        index += 1
    return index


def _reference_js_literal(text, index, variables=None, _depth=0):
    """The character-loop parser `_js_literal` replaced (#176), kept as its
    specification. Parse the small, data-only JS subset used by Codex compositor calls.

    This intentionally rejects expressions, template interpolation, functions, and
    unknown identifiers. Returning no tool is safer than inventing telemetry from an
    executable language we do not evaluate.
    """
    if _depth > _JS_MAX_DEPTH:
        raise _UnsupportedJsPayload()
    variables = variables or {}
    index = _reference_js_skip_ws(text, index)
    if index >= len(text):
        raise _UnsupportedJsPayload()
    ch = text[index]
    if ch in "\"'":
        quote = ch
        end = index + 1
        escaped = False
        while end < len(text):
            current = text[end]
            if escaped:
                escaped = False
            elif current == "\\":
                escaped = True
            elif current == quote:
                token = text[index:end + 1]
                try:
                    return ast.literal_eval(token), end + 1
                except Exception as exc:
                    raise _UnsupportedJsPayload() from exc
            end += 1
        raise _UnsupportedJsPayload()
    if ch == "`":
        # A template literal without `${...}` interpolation is a plain string; with
        # interpolation its value is unknown, so it stays unsupported (fail closed).
        end = index + 1
        escaped = False
        while end < len(text):
            current = text[end]
            if not escaped and text.startswith("${", end):
                raise _UnsupportedJsPayload()
            if escaped:
                escaped = False
            elif current == "\\":
                escaped = True
            elif current == "`":
                return _reference_js_template_text(text[index + 1:end]), end + 1
            end += 1
        raise _UnsupportedJsPayload()
    if ch == "{":
        out = {}
        index = _reference_js_skip_ws(text, index + 1)
        while index < len(text) and text[index] != "}":
            if text[index] in "\"'":
                key, index = _reference_js_literal(text, index, variables, _depth + 1)
            else:
                match = re.match(r"[A-Za-z_$][A-Za-z0-9_$]*", text[index:])
                if not match:
                    raise _UnsupportedJsPayload()
                key = match.group(0)
                index += len(key)
            index = _reference_js_skip_ws(text, index)
            if index >= len(text) or text[index] != ":":
                raise _UnsupportedJsPayload()
            value, index = _reference_js_literal(text, index + 1, variables, _depth + 1)
            out[str(key)] = value
            index = _reference_js_skip_ws(text, index)
            if index < len(text) and text[index] == ",":
                index = _reference_js_skip_ws(text, index + 1)
                continue
            if index >= len(text) or text[index] != "}":
                raise _UnsupportedJsPayload()
        if index >= len(text):
            raise _UnsupportedJsPayload()
        return out, index + 1
    if ch == "[":
        out = []
        index = _reference_js_skip_ws(text, index + 1)
        while index < len(text) and text[index] != "]":
            value, index = _reference_js_literal(text, index, variables, _depth + 1)
            out.append(value)
            index = _reference_js_skip_ws(text, index)
            if index < len(text) and text[index] == ",":
                index = _reference_js_skip_ws(text, index + 1)
                continue
            if index >= len(text) or text[index] != "]":
                raise _UnsupportedJsPayload()
        if index >= len(text):
            raise _UnsupportedJsPayload()
        return out, index + 1
    number = re.match(r"-?(?:0|[1-9]\d*)(?:\.\d+)?(?:[eE][+-]?\d+)?", text[index:])
    if number:
        token = number.group(0)
        return (float(token) if any(c in token for c in ".eE") else int(token)), index + len(token)
    ident = re.match(r"[A-Za-z_$][A-Za-z0-9_$]*", text[index:])
    if ident:
        name = ident.group(0)
        if name in variables:
            return variables[name], index + len(name)
        if name in {"true", "false", "null"}:
            return {"true": True, "false": False, "null": None}[name], index + len(name)
    raise _UnsupportedJsPayload()


def _random_js_value(rng, depth):
    """A JS literal of the compositor subset: strings, templates, numbers, names,
    arrays and objects, with random spacing."""
    space = lambda: rng.choice(["", " ", "\n  "])
    kind = rng.randrange(7 if depth else 4)
    if kind == 0:
        quote = rng.choice("\"'`")
        body = "".join(rng.choice(["a", " ", "\\n", "\\" + quote, "${x}", "$", "\n"])
                       for _ in range(rng.randint(0, 5)))
        return quote + body + quote
    if kind == 1:
        return rng.choice(["0", "-12", "3.5", "1e3", "-0.25E-2"])
    if kind in (2, 3):
        return rng.choice(["true", "false", "null", "known", "unknown"])
    items = [_random_js_value(rng, depth - 1) for _ in range(rng.randint(0, 3))]
    if kind == 4:
        return "[" + space() + ("," + space()).join(items) + rng.choice(["", ","]) + "]"
    keys = [rng.choice(["cmd", "'k'", '"workdir"', "a_1"]) for _ in items]
    pairs = [key + space() + ":" + space() + item for key, item in zip(keys, items)]
    return "{" + space() + ("," + space()).join(pairs) + space() + "}"


def _js_outcome(parse, text):
    try:
        return parse(text, 0, {"known": [1, "two"]})
    except _UnsupportedJsPayload:
        return "unsupported"


class JsLiteralTest(unittest.TestCase):
    def test_parses_like_the_character_loops(self):
        cases = [
            '{cmd: "ls -la", "workdir": \'/repo\', n: 3, ok: true, x: null}',
            '["a\\"b", `tpl ${x}`, `plain\\n`, -1.5e3, known]',
            '`escaped \\${not interp}`', '"unterminated', "'it\\'s'", '"\\u00e9"',
            '{a: [1, 2,], b: {c: "d"}}', '  \t\n "ws"', '', '`a\\',
        ]
        rng = random.Random(1760)
        alphabet = 'ab01 :,{}[]"\'`$\\\n-.eknowntrue'
        cases += ["".join(rng.choice(alphabet) for _ in range(rng.randint(0, 30)))
                  for _ in range(20000)]
        for _ in range(3000):
            text = _random_js_value(rng, 3)
            cases.append(text)
            spot = rng.randint(0, len(text))
            cases.append(text[:spot] + rng.choice(alphabet) + text[spot + 1:])
        for text in cases:
            self.assertEqual(_js_outcome(_js_literal, text),
                             _js_outcome(_reference_js_literal, text), repr(text))


def _reference_call_is_unconditional(code, position):
    """The full rescan `_codex_call_is_unconditional` replaced (#176). Accept eager calls while rejecting conditional or deferred scopes."""
    frames = []
    statement_start = 0
    for index, char in enumerate(code[:position]):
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


class CodexCallScopeTest(unittest.TestCase):
    def test_scopes_calls_like_the_full_rescan(self):
        cases = [
            "tools.exec_command({cmd: 'ls'}); if (x) { tools.exec_command({}) }",
            "const r = await tools.a({}); () => { tools.b({}) }; for (;;) { tools.c({}) }",
            "{ tools.a({}) } x && tools.b({}); try { tools.c({}) } finally {}",
        ]
        rng = random.Random(17600)
        words = ["tools.x(", ")", "(", "{", "}", "[", "]", ";", " if ", " for ", "=>",
                 " && ", " ok ", "\n", " do ", " const a = "]
        cases += ["".join(rng.choice(words) for _ in range(rng.randint(0, 25)))
                  for _ in range(5000)]
        for code in cases:
            for position in range(len(code) + 1):
                self.assertEqual(_codex_call_is_unconditional(code, position),
                                 _reference_call_is_unconditional(code, position),
                                 (code, position))

    def test_template_text_decodes_like_the_character_loop(self):
        rng = random.Random(176000)
        alphabet = "ab\\ntr`$'\"\nux0"
        for _ in range(20000):
            body = "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 20)))
            try:
                expected = _reference_js_template_text(body)
            except _UnsupportedJsPayload:
                expected = "unsupported"
            try:
                actual = _js_template_text(body)
            except _UnsupportedJsPayload:
                actual = "unsupported"
            self.assertEqual(actual, expected, repr(body))


if __name__ == "__main__":
    unittest.main()
