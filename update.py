"""Asks an AI model on Groq for new questions, checks them, and adds them to questions.json.

The app downloads questions.json. Everything that does not pass every check is
dropped, because nobody reads these questions before players see them.
"""

import json
import os
import random
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).parent
OUTPUT = HERE / "questions.json"

# The only free model there whose Arabic is good enough. It checks its own work
# too, but in new requests that ask it to answer before it judges.
MODEL = "openai/gpt-oss-120b"
API = os.environ.get("GROQ_API", "https://api.groq.com/openai/v1/chat/completions")

# The free plan allows 8,000 tokens a minute, and 100 requests and 200,000
# tokens a day. That is why requests are small and far apart.
MAX_TOKENS = 5500
PAUSE = float(os.environ.get("PAUSE_SECONDS", "40"))

# The app keeps its built-in list too, so only the newest are worth carrying.
MAX_WORDS, MAX_PHRASES, MAX_SENTENCES = 2400, 800, 800

KINDS = ["noun", "noun", "verb", "adjective"]
CLASSES = ["n", "v", "a", "f"]

RULES = """You write questions for an English quiz played by Arabic speakers of
all ages. Use natural, correct, everyday British English and Modern Standard
Arabic. Write Arabic without short vowel marks. Keep everything suitable for
children: no violence, romance, alcohol, gambling, politics or religion, and no
real people or brands."""


# --- Asking the model --------------------------------------------------------


def ask(prompt, schema):
    """The model's answer, or None if it gave no usable one."""
    for attempt in range(3):
        time.sleep(PAUSE)
        try:
            return send(prompt, schema)
        except urllib.error.HTTPError as error:
            detail = " ".join(error.read().decode(errors="replace").split())[:300]
            print(f"HTTP {error.code} {detail}")
            if error.code in (401, 403):
                sys.exit("Groq refused the key")
            wait = float(error.headers.get("retry-after") or 0)
            if error.code == 429 and wait > 120:
                break  # Used up for today.
            time.sleep(wait if PAUSE else 0)
        except (OSError, KeyError, IndexError, ValueError) as error:
            print(repr(error))
    return None


def send(prompt, schema):
    body = {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": RULES},
            {"role": "user", "content": prompt},
        ],
        "max_completion_tokens": MAX_TOKENS,
        "reasoning_effort": "medium",
        "response_format": {
            "type": "json_schema",
            "json_schema": {
                "name": "answer",
                "strict": True,
                "schema": object_of(items=schema),
            },
        },
    }
    request = urllib.request.Request(
        API,
        json.dumps(body).encode(),
        {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {os.environ['GROQ_API_KEY']}",
            "User-Agent": "words-game-questions",
        },
    )
    with urllib.request.urlopen(request, timeout=120) as response:
        reply = json.load(response)
    return json.loads(reply["choices"][0]["message"]["content"])["items"]


def object_of(**properties):
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


def list_of(items):
    return {"type": "array", "items": items}


TEXT = {"type": "string"}
YES_OR_NO = {"type": "boolean"}
NUMBER = {"type": "integer"}


# --- Words -------------------------------------------------------------------


def write_words(topic, kind, examples):
    words = ask(
        f"""Write 20 English {kind}s about this topic, with the Arabic meaning of each: {topic}.

- Choose words for learners at levels A2 to C1, and leave out the ten most
  obvious ones, because the players know them.
- One English word each, in lower case, that has its own entry in a learner's
  dictionary. Verbs in their base form. No adjectives made from verbs, such as
  "bouncing".
- One short Arabic meaning each: the most usual one, one or two words, with no
  brackets, slashes or explanations. Nouns singular and without ال.
- No two words may have the same or nearly the same meaning.
- Use the same style as these: {"; ".join(f"{e} = {a}" for e, a in examples)}""",
        list_of(object_of(english=TEXT, arabic=TEXT)),
    )
    return [
        {
            "english": word["english"].strip().lower(),
            "arabic": word["arabic"].strip(),
            "partOfSpeech": kind,
            "topic": topic,
        }
        for word in words or []
    ]


def check_words(words, existing, examples):
    """Keeps correct new words. Returns them with the words they are close to."""
    examples = "، ".join(examples)
    english = {word["english"] for word in existing}
    meanings = {plain(word["arabic"]) for word in existing}
    fresh = []
    for word in words:
        if (
            re.fullmatch(r"[a-z]{2,18}", word["english"])
            and is_arabic(word["arabic"], 24)
            and word["english"] not in english
            and plain(word["arabic"]) not in meanings
        ):
            english.add(word["english"])
            meanings.add(plain(word["arabic"]))
            fresh.append(word)
    if not fresh:
        return [], []

    # It does not see the meaning being checked, so that it cannot just agree.
    lines = "\n".join(
        f"{i}. {word['english']} ({word['partOfSpeech']})" for i, word in enumerate(fresh)
    )
    answers = ask(
        f"""Translate these English words for a printed school dictionary.

{lines}

For every number, give:
- usual: true only if the English word is spelled correctly, is commonly used as
  that kind of word, and suits children.
- meanings: its one to three most usual Arabic meanings as that kind of word.
  Arabic only, each one or two words, without tashkeel, in the same form as
  these: {examples}
- synonyms: up to six other English words, single words only, that could have
  one of those Arabic meanings. Include any from the list above.""",
        list_of(
            object_of(
                number=NUMBER,
                usual=YES_OR_NO,
                meanings=list_of(TEXT),
                synonyms=list_of(TEXT),
            )
        ),
    )
    good, similar = [], []
    seen = set()
    for answer in answers or []:
        number = answer["number"]
        if not answer["usual"] or number in seen or not 0 <= number < len(fresh):
            continue
        seen.add(number)
        word = fresh[number]
        if plain(word["arabic"]) not in {plain(meaning) for meaning in answer["meanings"]}:
            print(f"Dropped {word['english']} = {word['arabic']}: {answer['meanings']}")
            continue
        close = {other.lower() for other in answer["synonyms"]} & english
        close.discard(word["english"])
        good.append(word)
        if close:
            similar.append([word["english"], *sorted(close)])
    return keep_full_topics(good, similar)


def keep_full_topics(words, similar):
    """The hard level needs three wrong meanings from the same topic."""
    kept = []
    for topic in dict.fromkeys(word["topic"] for word in words):
        group = [word for word in words if word["topic"] == topic]
        while True:
            names = {word["english"] for word in group}
            usable = [
                word
                for word in group
                if len(names - near(word["english"], similar) - {word["english"]}) >= 3
            ]
            if len(usable) == len(group):
                break
            group = usable
        kept += group
    names = {word["english"] for word in kept}
    return kept, [group for group in similar if group[0] in names]


def near(word, similar):
    return {other for group in similar if word in group for other in group}


# --- Phrases and sentences ---------------------------------------------------


GAP_RULES = """For each one:
- text: the full text, with square brackets around the one missing word, such as
  "She is good [at] drawing."
- kind: n for a noun, v for a verb, a for an adjective, f for any other word.
- wrong: 8 single English words of the same kind that learners confuse with the
  answer, but that are clearly wrong in this gap.

Someone who has never seen the text must be able to work out the answer. So the
gap needs one of these:
- A fixed combination: "[make] a mistake", "good [at] maths", "[heavy] rain".
- A phrasal verb: "[turn] off the light before you go".
- A meaning that the rest of the text gives away: "the [heir] who inherits the
  castle", "She was so [thirsty] that she drank three glasses of water."
Never leave out a thing, place or tool that others could replace. "The cat sat on
the [chair]" and "he tightened the bolt with a [wrench]" are bad questions."""


def write_phrases(topics, examples):
    return ask(
        f"""Write 16 short everyday English phrases of 3 to 7 words, each with one word
missing. Some can be about {", ".join(topics)}. They are parts of
sentences, so they have no capital letter at the start and no full stop.

{GAP_RULES}

Good examples:
{examples}""",
        list_of(object_of(**GAP)),
    )


def write_sentences(topic, examples):
    return ask(
        f"""Write 8 English sentences of 5 to 12 words, each with one word missing, about
this topic: {topic}. They describe different things about it, so that their
meanings are easy to confuse but clearly different. Sentences start with a
capital letter and end with a full stop.

{GAP_RULES}
- arabic: the full Arabic meaning of the sentence, as a professional
  translator would write it, with the missing word included.

A good example, about another topic:
{examples}""",
        list_of(object_of(**GAP, arabic=TEXT)),
    )


GAP = {
    "text": TEXT,
    "kind": {"type": "string", "enum": CLASSES},
    "wrong": list_of(TEXT),
}


def read_gap(item, used, longest):
    """One question in the app's format, or None if it breaks a rule."""
    parts = re.split(r"[\[\]]", item["text"].strip())
    if len(parts) != 3 or item["kind"] not in CLASSES:
        return None
    before, answer, after = parts
    full = before + answer + after
    close = list(dict.fromkeys(word.strip() for word in item["wrong"]))
    close = [word for word in close if word.lower() != answer.lower()]
    word = r"[A-Za-z]+(?:['’-][A-Za-z]+)?"
    if (
        not all(re.fullmatch(word, text) for text in [answer, *close])
        or len(close) < 3
        or not re.fullmatch(r"[A-Za-z0-9 ,.;:'’?!-]+", full)
        or not 8 <= len(full) <= longest
        or full.lower() in used
    ):
        return None
    used.add(full.lower())
    return {
        "class": item["kind"],
        "prompt": f"{before}___{after}",
        "answer": answer,
        "close": close,
    }


def check_gaps(items):
    """Checks twice, because one look misses some choices that would fit."""
    for _ in range(2):
        items = drop_unclear(items)
    return [{**item, "close": item["close"][:4]} for item in items]


def drop_unclear(items):
    """Asks a model that isn't told the answers, and drops what it disagrees with.

    A wrong choice that would fit is left out, if enough others remain.
    """
    if not items:
        return []
    lines = []
    for i, item in enumerate(items):
        choices = [item["answer"], *item["close"]]
        random.shuffle(choices)
        line = f"{i}. {item['prompt']}  Choices: {', '.join(choices)}"
        if "arabic" in item:
            line += f"  Arabic: {item['arabic']}"
        lines.append(line)
    verdicts = ask(
        "Check these questions for a printed school book. Be strict: most have a problem.\n\n"
        + "\n".join(lines)
        + """

For every number, give:
- fits: try every choice in the gap, one by one, and list all that give correct
  English with a possible meaning, even if another choice is likelier. Copy them
  exactly. Empty if none is right.
- translation: your own best Arabic translation of the completed text.
- mistakes: everything wrong with the completed English text or the given
  Arabic, such as grammar, unnatural wording, a wrong or missing word, spelling,
  or Arabic that is not a full sentence. Texts that start with a small letter are
  only parts of sentences, which is fine. Leave out missing tashkeel, spaces and
  anything about the other choices. Empty if a teacher would change nothing.""",
        list_of(
            object_of(
                number=NUMBER,
                fits=list_of(TEXT),
                translation=TEXT,
                mistakes=list_of(TEXT),
            )
        ),
    )
    good = {}
    for verdict in verdicts or []:
        if not 0 <= verdict["number"] < len(items):
            continue
        item = items[verdict["number"]]
        close = [word for word in item["close"] if word not in verdict["fits"]]
        if item["answer"] in verdict["fits"] and len(close) >= 3 and not verdict["mistakes"]:
            good[verdict["number"]] = {**item, "close": close}
        else:
            print(f"Dropped {item}: {verdict['fits']} {verdict['mistakes']}")
    return [good[number] for number in sorted(good)]


# --- Everything together -----------------------------------------------------


def is_arabic(text, longest):
    return (
        2 <= len(text) <= longest
        and re.fullmatch(r"[\u0621-\u063A\u0641-\u064A ،؛؟.!]+", text) is not None
    )


def plain(arabic):
    """Without the differences that readers overlook."""
    text = re.sub("[\u064B-\u0652]", "", arabic)
    text = re.sub("[أإآ]", "ا", text).replace("ى", "ي").replace("ة", "ه")
    return " ".join(re.sub(r"\bال", "", text).split())


def sample(items, count):
    return random.sample(items, min(count, len(items)))


def as_lines(items):
    return "\n".join(
        json.dumps({k: v for k, v in item.items() if k != "group"}, ensure_ascii=False)
        for item in items
    )


def newest(items, count, group):
    """The last items, without cutting a group in half."""
    while len(items) > count:
        first = group(items[0])
        items = [item for item in items if group(item) != first]
    return items


def update(data, built_in, now):
    existing = [
        {"english": english, "arabic": arabic} for english, arabic, _ in built_in["words"]
    ] + data["words"]
    topics = (HERE / "topics.txt").read_text().split("\n")
    topics = random.sample([topic for topic in topics if topic], 11)

    words, similar = [], []
    for topic, kind in zip(topics[:4], KINDS):
        same_kind = [word for word in built_in["words"] if word[2] == kind]
        examples = [word[:2] for word in sample(same_kind, 8)]
        good, close = check_words(
            write_words(topic, kind, examples), existing + words, [arabic for _, arabic in examples]
        )
        words += good
        similar += close

    used = {
        re.sub(r"[\[\]]", "", item["text"]).lower()
        for item in built_in["phrases"] + built_in["sentences"]
    }
    used |= {
        item["prompt"].replace("___", item["answer"]).lower()
        for item in data["phrases"] + data["sentences"]
    }
    written = write_phrases(topics[4:7], as_lines(sample(built_in["phrases"], 6))) or []
    phrases = [read_gap(item, used, 60) for item in written]
    phrases = check_gaps([item for item in phrases if item])

    groups = []
    for topic in topics[7:]:
        number = random.choice([item["group"] for item in built_in["sentences"]])
        examples = as_lines(item for item in built_in["sentences"] if item["group"] == number)
        sentences = []
        for item in write_sentences(topic, examples) or []:
            arabic = item["arabic"].strip()
            sentence = read_gap(item, used, 90)
            others = {plain(other["arabic"]) for other in sentences}
            if sentence and is_arabic(arabic, 110) and plain(arabic) not in others:
                sentences.append(sentence | {"arabic": arabic})
        sentences = check_gaps(sentences)
        # A sentence takes its wrong meanings from the rest of its group.
        if len(sentences) >= 4:
            groups.append(sentences)

    for word in words:
        # Its own topic, apart from the built-in ones that this list can't see.
        word["topic"] = f"{word['topic']} {now}"
    sentences = [
        item | {"group": now * 10 + i} for i, group in enumerate(groups) for item in group
    ]
    for i, item in enumerate(phrases + sentences):
        item["id"] = f"ai{now}-{i}"
    for item in words + phrases + sentences:
        item["added"] = now

    print(f"Added {len(words)} words, {len(phrases)} phrases, {len(sentences)} sentences")
    if not words + phrases + sentences:
        sys.exit("Nothing passed the checks")
    all_words = newest(data["words"] + words, MAX_WORDS, lambda word: word["topic"])
    names = {word["english"] for word in all_words}
    return {
        "version": 2,
        "words": all_words,
        "similar": [group for group in data["similar"] + similar if group[0] in names],
        "phrases": newest(data["phrases"] + phrases, MAX_PHRASES, lambda item: item["id"]),
        "sentences": newest(
            data["sentences"] + sentences, MAX_SENTENCES, lambda item: item["group"]
        ),
    }


def main():
    data = {"words": [], "similar": [], "phrases": [], "sentences": []}
    if OUTPUT.exists():
        data = json.loads(OUTPUT.read_text())
    built_in = json.loads((HERE / "built_in.json").read_text())
    result = update(data, built_in, int(time.time()))
    # One item a line, so that each update is easy to read on GitHub.
    lines = ",\n".join(
        f'"{key}": '
        + (
            "[\n"
            + ",\n".join(json.dumps(item, ensure_ascii=False) for item in value)
            + "\n]"
            if isinstance(value, list)
            else json.dumps(value)
        )
        for key, value in result.items()
    )
    OUTPUT.write_text("{\n" + lines + "\n}\n")


if __name__ == "__main__":
    main()
