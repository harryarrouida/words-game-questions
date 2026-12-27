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
        self.checks = 0

    def next(self):
        self.count += 1
        return self.count

    def __call__(self, model, prompt, schema):
        assert (model == update.WRITER) == prompt.startswith("Write")
        if prompt.startswith("Write 20 English"):
            return [self.word() for _ in range(12)]
        if prompt.startswith("Check these vocabulary"):
            numbers = re.findall(r"^(\d+)\. (\w+)", prompt, re.M)
            return [
                {"number": int(n), "correct": w not in self.bad, "synonyms": self.close.get(w, [])}
                for n, w in numbers
            ]
        if prompt.startswith("Write 16 short"):
            return [self.gap("phrase") for _ in range(16)]
        if prompt.startswith("Write 6 English"):
            return [self.gap("Sentence") | {"arabic": arabic(self.next())} for _ in range(5)]
        self.checks += 1
        verdicts = []
        for number, text in re.findall(r"^(\d+)\. (.*)$", prompt, re.M):
            self.assertNoAnswer(text)
            fits = ["right"] + (["wrongone"] if (self.checks, int(number)) in self.ambiguous else [])
            verdicts.append(
                {"number": int(number), "fits": fits, "natural": True, "translation": True}
            )
        return verdicts

    bad, close, ambiguous = (), {}, ()

    def assertNoAnswer(self, text):
        assert "[" not in text

    def word(self):
        i = self.next()
        return {"english": word(i), "arabic": arabic(i)}

    def gap(self, start):
        return {
            "text": f"{start} {word(self.next())} [right] here.",
            "kind": "a",
            "wrong": ["wrongone", "wrongtwo", "wrongthree", "right"],
        }


EMPTY = {"words": [], "similar": [], "phrases": [], "sentences": []}
BUILT_IN = {"words": [["father", "أب", "noun"]], "prompts": ["make a mistake"]}


class UpdateTest(unittest.TestCase):
    def setUp(self):
        random.seed(1)
        self.models = FakeModels()
        patch = mock.patch.object(update, "ask", self.models)
        patch.start()
        self.addCleanup(patch.stop)

    def test_everything_good_is_kept(self):
        data = update.update(EMPTY, BUILT_IN, 1000)
        self.assertEqual(len(data["words"]), 48)
        self.assertEqual(len(data["phrases"]), 16)
        self.assertEqual(len(data["sentences"]), 20)
        again = update.update(data, BUILT_IN, 2000)
        self.assertEqual(len(again["words"]), 96)
        ids = [item["id"] for item in again["phrases"] + again["sentences"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(len({item["group"] for item in again["sentences"]}), 8)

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
        self.assertEqual(len(names), 48 - 3)
        self.assertFalse(names & {"father", "dad", word(1)})
        self.assertEqual(data["similar"], [[word(2), *sorted([word(3), "father"])]])

    def test_questions_with_two_right_answers_are_dropped(self):
        # A phrase, then two sentences of the first group, which ends the group.
        self.models.ambiguous = ((1, 0), (2, 0), (2, 1))
        data = update.update(EMPTY, BUILT_IN, 1000)
        self.assertEqual(len(data["phrases"]), 15)
        self.assertEqual(len(data["sentences"]), 15)

    def test_missing_answers_only_shrink_the_batch(self):
        real = self.models
        silent = lambda model, prompt, schema: (
            None if prompt.startswith(("Write 16", "Check these")) else real(model, prompt, schema)
        )
        with mock.patch.object(update, "ask", silent):
            data = update.update(EMPTY, BUILT_IN, 1000)
        self.assertEqual((data["words"], data["phrases"]), ([], []))
        self.assertEqual(len(data["sentences"]), 20)

    def test_small_topics_are_dropped(self):
        words = [{"english": word(i), "topic": "t"} for i in range(4)]
        self.assertEqual(len(update.keep_full_topics(words, [])[0]), 4)
        self.assertEqual(update.keep_full_topics(words, [[word(0), word(1)]])[0], [])

    def test_broken_gaps_are_refused(self):
        def read(text, wrong=("one", "two", "three"), kind="n"):
            item = {"text": text, "kind": kind, "wrong": list(wrong)}
            return update.read_gap(item, set(), 60)

        self.assertIsNotNone(read("the [bus] is late"))
        self.assertIsNone(read("the bus is late"))
        self.assertIsNone(read("the [bus] is [late]"))
        self.assertIsNone(read("the [big bus] is late"))
        self.assertIsNone(read("the [bus] is late", ["one", "two", "bus"]))
        self.assertIsNone(read("the [bus] is late", kind="x"))
        self.assertIsNone(read("the [bus] is متأخر"))

    def test_old_questions_make_room(self):
        items = [{"group": i // 5} for i in range(20)]
        kept = update.newest(items, 12, lambda item: item["group"])
        self.assertEqual([item["group"] for item in kept], [2] * 5 + [3] * 5)


if __name__ == "__main__":
    unittest.main()
