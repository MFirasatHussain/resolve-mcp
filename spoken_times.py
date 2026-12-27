"""Turn spoken times into plain seconds: "a minute and a half" becomes "90 seconds".

The local model was trained on text that went through here, so it only has to copy
numbers. Changing the results means training it again.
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


def plain_seconds(text: str) -> str:
    text = text.lower().replace("’", "'")
    text = re.sub(r"\bhalf a minute\b", "30 seconds", text)
    text = re.sub(r"\b(a|one) minute and a half\b", "90 seconds", text)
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
    return " ".join(text.split())
