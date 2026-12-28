"""Turn spoken times into plain seconds: "a minute and a half" becomes "90 seconds".

Sums happen here too, because small models are bad at them: "two seconds after 10"
becomes "at 12 seconds". The local model was trained on text that went through here,
so it only has to copy numbers. Changing the results means training it again.
"""

import re

ONES = {word: number for number, word in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
    "sixteen seventeen eighteen nineteen".split()
)}
TENS = {word: 10 * number for number, word in enumerate(
    "twenty thirty forty fifty sixty seventy eighty ninety".split(), 2
)}
NUMBER = r"(\d+(?:\.\d+)?)"
UNITS = "|".join(list(ONES)[1:10])
# "second" stays a word, because it is also the unit of time.
ORDINALS = {"third": "3rd", "fifth": "5th", "eighth": "8th", "ninth": "9th", "twelfth": "12th"} | {
    f"{word}th": f"{number}th" for word, number in ONES.items() if number in (4, 6, 7, 10, 11) or number > 12
}
MOST_EDITS = 10


def every(match: re.Match) -> str:
    """ "every 5 seconds until 15 seconds" as "at 5, 10 and 15 seconds"."""
    step, start, end = float(match[1] or 1), float(match[2] or 0), float(match[3])
    if step <= 0:
        return match[0]
    times = [start] if start else []
    while len(times) <= MOST_EDITS and start + step <= end + 0.001:
        start += step
        times.append(start)
    if len(times) > MOST_EDITS:
        raise ValueError(f"Nothing was changed: that is more than {MOST_EDITS} edits, and {MOST_EDITS} is the most")
    if not times:
        return match[0]
    words = [f"{time:g}" for time in times]
    return "at " + " and ".join(filter(None, [", ".join(words[:-1]), words[-1]])) + " seconds"


def shifted(match: re.Match) -> str:
    """ "2 seconds after 10 seconds" as "at 12 seconds"."""
    by, time = float(match[1]), float(match[3])
    result = time - by if match[2] == "before" else time + by
    return f"at {result:g} seconds" if result >= 0 else "before the start"


def plain_seconds(text: str) -> str:
    text = text.lower().replace("’", "'")
    text = re.sub(r"\bhalf a minute\b", "30 seconds", text)
    text = re.sub(r"\b(a|one) minute and a half\b", "90 seconds", text)
    text = re.sub(r"\bhalf a second\b", "0.5 seconds", text)
    text = re.sub(r"\ba minute\b", "1 minute", text)
    # Words to digits
    text = re.sub(
        rf"\b({'|'.join(TENS)})(?:[ -]({UNITS}))?\b", lambda m: str(TENS[m[1]] + ONES.get(m[2], 0)), text
    )
    # "one" often means a clip ("delete the one at 5"), so it only counts next to these words.
    text = re.sub(
        r"\bone(?= (minute|second)s?\b)|(?<=track )one\b|(?<=at )one\b(?! of)|(?<=point )one\b", "1", text
    )
    text = re.sub(rf"\b({'|'.join(word for word in ONES if word != 'one')})\b", lambda m: str(ONES[m[1]]), text)
    text = re.sub(r"(\d+) point (\d+)", r"\1.\2", text)
    text = re.sub(r"(\d+) and a half", r"\1.5", text)
    # Minutes to seconds
    text = re.sub(r"\b(\d+):(\d\d)\b", lambda m: f"{int(m[1]) * 60 + int(m[2])} seconds", text)
    text = re.sub(
        rf"{NUMBER} minutes?(?:(?: and)? {NUMBER}(?: seconds?)?)?(?! clip)",
        lambda m: f"{float(m[1]) * 60 + float(m[2] or 0):g} seconds", text,
    )
    text = re.sub(r"seconds seconds?\b", "seconds", text)
    # Ordinals: "the 5th and the 10th second" are times, but "the 5th clip" is not.
    text = re.sub(rf"\b({'|'.join(ORDINALS)})\b", lambda m: ORDINALS[m[1]], text)
    if re.search(r"\d(st|nd|rd|th) seconds?\b", text):
        text = re.sub(r"\b(\d+)(?:st|nd|rd|th)\b(?! (?:clip|one|shot|piece|part|track))", r"\1", text)
    # Sums
    text = re.sub(rf"(?:\bat )?{NUMBER} seconds? (?:in )?(?:from|after) the (?:start|beginning)\b", r"at \1 seconds", text)
    text = re.sub(rf"(?:\bat )?{NUMBER} seconds? (after|past|before) (?:the )?{NUMBER}(?: seconds?)?(?: mark)?\b", shifted, text)
    text = re.sub(
        rf"\bevery (?:{NUMBER} )?seconds?,? (?:from (?:the )?{NUMBER}(?: seconds?)?,? )?"
        rf"(?:up to|until|till|til|to) (?:the )?{NUMBER}(?: seconds?)?(?: mark)?\b", every, text,
    )
    return " ".join(text.split())
