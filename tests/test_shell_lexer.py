import random
import shlex
import unittest

from gnomon.shell_lexer import shell_tokens

CONFIGS = (
    dict(punctuation=";&|()", whitespace=" \t\r\n", comments=False),
    dict(punctuation=";&|\n", whitespace=" \t\r", comments=False),
    dict(punctuation="", whitespace=" \t\r\n", comments=True),
)
ALPHABET = list("ab c\t\n\r;&|()#'\"\\$`x=-/") + [
    "&&", "||", "2>&1", "<<'EOF'", "\\\n", '\\"', "''", '""']


def _reference(text, punctuation, whitespace, comments):
    lexer = shlex.shlex(text, posix=True, punctuation_chars=punctuation)
    lexer.whitespace_split = True
    lexer.whitespace = whitespace
    lexer.commenters = "#" if comments else ""
    return lexer


def _drain(tokens):
    out = []
    try:
        for token in tokens:
            out.append(token)
    except ValueError as exc:
        return out, str(exc)
    return out, None


class ShellLexerTest(unittest.TestCase):
    def test_matches_shlex_on_generated_commands(self):
        rng = random.Random(176)
        for _ in range(20000):
            text = "".join(rng.choice(ALPHABET) for _ in range(rng.randint(0, 40)))
            for config in CONFIGS:
                self.assertEqual(_drain(shell_tokens(text, **config)),
                                 _drain(_reference(text, **config)), (text, config))

    def test_tokens_before_an_error_are_kept(self):
        self.assertEqual(_drain(shell_tokens("pytest -q && echo 'x", punctuation=";&|()")),
                         (["pytest", "-q", "&&", "echo"], "No closing quotation"))
        self.assertEqual(_drain(shell_tokens("echo a\\", punctuation=";&|()")),
                         (["echo"], "No escaped character"))

    def test_shlex_split_with_comments(self):
        for text in ('cat a.md # tail', 'sed -n "1,2p" x#y', "a 'b # c' d"):
            self.assertEqual(list(shell_tokens(text, comments=True)),
                             shlex.split(text, comments=True))


if __name__ == "__main__":
    unittest.main()
