"""Runs a whole update against stand-ins for the AI models."""

import json
import random
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent.parent))
import update

LETTERS = "ابتثجحخدذرزسشصضطظعغفقكلمنهوي"


def word(i):
    return "".join("abcdefghijklmnopqrstuvwxyz"[i // 26**n % 26] for n in range(3)) + "ish"


def arabic(i):
    return "".join(LETTERS[i // len(LETTERS) ** n % len(LETTERS)] for n in range(3)) + "ون"


class FakeModels:
    """Writes correct questions, apart from the ones listed in the tests."""

    def __init__(self):
        self.count = 0
        self.meanings = {}

    def next(self):
        self.count += 1
        return self.count

    def __call__(self, prompt, schema):
        if prompt.startswith("Write 20 English"):
            return [self.remember(self.word()) for _ in range(12)]
        if prompt.startswith("Translate these"):
            numbers = re.findall(r"^(\d+)\. (\w+)", prompt, re.M)
            return [
                {
                    "number": int(n),
                    "usual": True,
                    "meanings": ["آخر"] if w in self.bad else ["آخر", self.meanings[w]],
                    "synonyms": self.close.get(w, []),
                }
                for n, w in numbers
            ]
        raise AssertionError(prompt)

    bad, close = (), {}

    def remember(self, word):
        self.meanings[word["english"]] = word["arabic"]
        return word

    def word(self):
        i = self.next()
        return {"english": word(i), "arabic": arabic(i)}


EMPTY = {"words": [], "similar": [], "phrases": [], "sentences": []}
BUILT_IN = {"words": [["father", "أب", "noun"]]}


class UpdateTest(unittest.TestCase):
    def setUp(self):
        random.seed(1)
        self.models = FakeModels()
        patch = mock.patch.object(update, "ask", self.models)
        patch.start()
        self.addCleanup(patch.stop)

    def test_everything_good_is_kept(self):
        data = update.update(EMPTY, BUILT_IN, 1000)
        self.assertEqual(len(data["words"]), 96)
        again = update.update(data, BUILT_IN, 2000)
        self.assertEqual(len(again["words"]), 192)

    def test_wrong_and_repeated_words_are_dropped(self):
        self.models.bad = [word(1)]
        self.models.close = {word(2): [word(3), "father", "unknown"]}
        with mock.patch.object(FakeModels, "word", autospec=True) as make:
            words = iter(
                [{"english": "father", "arabic": "والد"}, {"english": "dad", "arabic": "الأب"}]
            )
            real = lambda: {"english": word(i := self.models.next()), "arabic": arabic(i)}
            make.side_effect = lambda _: next(words, None) or real()
            data = update.update(EMPTY, BUILT_IN, 1000)
        names = {item["english"] for item in data["words"]}
        self.assertEqual(len(names), 96 - 3)
        self.assertFalse(names & {"father", "dad", word(1)})
        self.assertEqual(data["similar"], [[word(2), *sorted([word(3), "father"])]])

    def test_a_failed_run_changes_nothing(self):
        with mock.patch.object(update, "ask", lambda prompt, schema: None):
            with self.assertRaises(SystemExit):
                update.update(EMPTY, BUILT_IN, 1000)

    def test_small_topics_are_dropped(self):
        words = [{"english": word(i), "topic": "t"} for i in range(4)]
        self.assertEqual(len(update.keep_full_topics(words, [])[0]), 4)
        self.assertEqual(update.keep_full_topics(words, [[word(0), word(1)]])[0], [])

    def test_old_questions_make_room(self):
        items = [{"group": i // 5} for i in range(20)]
        kept = update.newest(items, 12, lambda item: item["group"])
        self.assertEqual([item["group"] for item in kept], [2] * 5 + [3] * 5)


if __name__ == "__main__":
    unittest.main()
