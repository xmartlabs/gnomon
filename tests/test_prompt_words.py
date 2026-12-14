import unittest

import paxel
from gnomon.analysis.quotes import _POLITE_RE, FUN_WORDS, fun_words
from tests.test_smoke import _claude_turn, _run_claude_transcript


class TestPoliteInSpanish(unittest.TestCase):
    def test_counts_spanish_and_english_thanks(self):
        for prompt in ("arreglalo por favor", "porfa corré los tests", "gracias!",
                       "buen trabajo", "please fix it", "thanks"):
            self.assertTrue(_POLITE_RE.search(prompt), prompt)

    def test_ignores_prompts_without_them(self):
        for prompt in ("arreglá el bug", "favorito", "agraciado", "fix it"):
            self.assertFalse(_POLITE_RE.search(prompt), prompt)


class TestFunWords(unittest.TestCase):
    def test_names_each_word_once_per_prompt_by_its_fixed_label(self):
        self.assertEqual(fun_words("Dale, dale. Arregla el bug y espera"),
                         {"dale", "arreglá", "bug", "esperá"})

    def test_never_returns_anything_outside_the_fixed_list(self):
        labels = {label for label, _ in FUN_WORDS}
        self.assertTrue(fun_words("ok perfecto, why? wtf, no anda otra vez") <= labels)
        self.assertEqual(fun_words("mi contraseña es hunter2"), set())

    def test_labels_fit_mirdash(self):
        self.assertLessEqual(max(len(label) for label, _ in FUN_WORDS), 40)


class TestFunWordsInSummary(unittest.TestCase):
    def test_monthly_noticed_stats_carry_top_words_and_spanish_polite(self):
        prompts = ["dale, gracias", "dale", "fix the bug por favor", "listo"]
        rows = []
        for i, prompt in enumerate(prompts):
            rows += _claude_turn(f"fw-{i}", f"2026-03-1{i}T10:00:00.000Z", prompt=prompt)
        summary = paxel.build_summary(_run_claude_transcript(self, rows))
        month = next(m for m in summary["noticed_stats_monthly"] if m["month"] == "2026-03")
        p = month["stats"]["prompts"]
        self.assertEqual(p["polite_prompts"], 2)
        self.assertEqual(p["top_words"][0], {"word": "dale", "count": 2})
        self.assertEqual({w["word"] for w in p["top_words"]}, {"dale", "fix", "bug", "listo"})


if __name__ == "__main__":
    unittest.main()
