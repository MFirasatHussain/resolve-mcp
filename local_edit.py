"""Edit the open Resolve timeline with a small model on this computer, not Claude.

    .venv\\Scripts\\python local_edit.py "cut at 2, 4 and 6 seconds"
    .venv\\Scripts\\python local_edit.py            (asks for one request after another)

The model is FunctionGemma 270M, trained on cut and delete requests. It runs in Ollama
and only picks the edits, or asks when a request is unclear. The edits go through
server.py, the same MCP server Claude uses. What is printed comes from the tools, so
the model cannot claim an edit that did not happen.
"""

import asyncio
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

from mcp import Client, StdioServerParameters

from spoken_times import MOST_EDITS, ORDINALS, plain_seconds

SERVER = Path(__file__).with_name("server.py")
OLLAMA = "http://127.0.0.1:11434/api/generate"
MODEL = os.environ.get("RESOLVE_LOCAL_MODEL", "voice-davinci-gemma")
# The model names a clip by its place with a tool of its own: 1 first, -1 last, 0 middle.
TOOLS = ("cut_timeline", "delete_clip", "delete_clip_number")
MIDDLE, LAST = 0, -1
UNDO = re.compile(r"\b(undo|revert|take (that|it) back|put (that|it) back|bring (that|it) back)\b", re.I)
CANNOT = "I can only cut clips and delete clips."  # Any other text from the model is a question.
NEW_REQUEST = re.compile(r"\b(cut|split|slice|chop|delete|remove|get rid of|take out)\b", re.I)
NEVER_MIND = re.compile(r"\b(never ?mind|cancel|forget it|neither|none|nothing|stop)\b|^no\b[^\d]*$", re.I)
EARLIER = re.compile(r"\b(earlier|first|1st|left|before|1)\b", re.I)
LATER = re.compile(r"\b(later|second|2nd|last|right|after|2)\b", re.I)
# The exact text the model was trained on, with its own short copy of the two tools.
PROMPT = Path(__file__).with_name("local_prompt.txt")
CALL = re.compile(r":(\w+)\{(.*?)\}")  # The model sometimes leaves out the word "call" before this.


def read_calls(reply: str) -> list[dict]:
    """The edits in a reply such as "call:cut_timeline{seconds:5,video_track:1}"."""
    calls = []
    for name, inside in CALL.findall(reply):
        arguments = {}
        for pair in inside.split(","):
            key, _, value = pair.partition(":")
            try:
                arguments[key] = json.loads(value)
            except ValueError:
                arguments[key] = value
        calls.append({"function": {"name": name, "arguments": arguments}})
    return calls


class Question(ValueError):
    """Nothing was changed, because something needs an answer first."""


class Talk:
    """Remembers a question that was asked, so that a short answer finishes the request."""

    def __init__(self) -> None:
        self.unclear = None  # The request that was not clear
        self.middle = None  # The delete that had two clips to choose from

    def finish(self, said: str) -> str:
        """The whole request, if this is the answer to a question."""
        unclear, self.unclear = self.unclear, None
        if not unclear or NEW_REQUEST.search(said):
            return said
        if NEVER_MIND.search(said):
            raise ValueError("Okay, nothing was changed")
        if re.search(r"\bevery\b", unclear, re.I) and not re.search(r"\b(until|till?|to)\b", said, re.I):
            said = f"until {said}"
        return f"{unclear.rstrip(' .?!')}, {said}"

    def choose_middle(self, said: str) -> tuple[str, dict] | None:
        """The delete to make, if this answers "the earlier or the later one"."""
        waiting, self.middle = self.middle, None
        if not waiting or NEW_REQUEST.search(said):
            return None
        if NEVER_MIND.search(said):
            raise ValueError("Okay, nothing was changed")
        earlier, later = EARLIER.search(said), LATER.search(said)
        if bool(earlier) == bool(later):
            self.middle = waiting
            raise Question("Should I delete the earlier or the later one?")
        return "delete_clip", {**waiting, "clip": "earlier middle" if earlier else "later middle"}


def ask_model(request: str, model: str = MODEL) -> dict:
    """Send one request to Ollama and return the model's text and the edits it chose."""
    body = {
        "model": model,
        "prompt": PROMPT.read_text(encoding="utf-8").replace("REQUEST", plain_seconds(request)),
        "raw": True,
        "stream": False,
        "options": {"temperature": 0, "num_ctx": 1024, "num_predict": 300},
    }
    call = urllib.request.Request(OLLAMA, json.dumps(body).encode(), {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(call, timeout=120) as reply:
            text = json.load(reply)["response"]
    except urllib.error.HTTPError as error:
        raise ValueError(f"Ollama could not run {model}: {error.read().decode(errors='replace')[:200]}") from error
    except OSError as error:
        raise ValueError(f"Ollama did not answer. Is it running? ({error})") from error
    calls = read_calls(text)
    return {"content": "" if calls else text, "tool_calls": calls}


def check_request(request: str) -> None:
    """Small models answered "undo that" by deleting a clip, so undo never reaches the model."""
    if UNDO.search(request):
        raise ValueError("Nothing was changed: undo is not available here. Press Ctrl+Z in Resolve")


def names_place(text: str, place: int) -> bool:
    """Whether the request really says this place, such as "the last two clips" for -2."""
    if place == MIDDLE:
        return bool(re.search(r"\b(middle|cent(er|re)|between|central)\b", text))
    if place < 0:
        counted = re.search(r"\blast (\d+)\b", text)
        return bool(re.search(r"\b(last|final|end|ending|closing)\b", text)) and (
            place == LAST or place == -2 or bool(counted) and -place <= int(counted[1])
        )
    counted = re.search(r"\bfirst (\d+)\b", text)
    if counted and place <= int(counted[1]):
        return True
    words = {1: "first|opening|start|beginning|(?:clip|number) one", 2: "second"}.get(place, "")
    return bool(re.search(rf"\b({place}(st|nd|rd|th)?{'|' + words if words else ''})\b", text))


def check_said(request: str, edits: list[tuple[str, dict]]) -> None:
    """Small models sometimes write a number that nobody said. Ask instead of trusting it."""
    text = plain_seconds(request)
    times = {float(number) for number in re.findall(r"\d+(?:\.\d+)?", text)}
    if re.search(r"\b(start|beginning)\b", text):
        times.add(0.0)
    for name, arguments in edits:
        if name == "delete_clip_number":
            if not names_place(text, arguments["clip"]):
                raise Question("Which clip should I delete? Say its number, or a time.")
        elif float(arguments["seconds"]) not in times:
            raise Question("What time do you mean? Say it such as at 7 seconds.")


def use_places(edits: list[tuple[str, dict]]) -> list[tuple[str, dict]]:
    """Turn the model's own delete_clip_number into calls of the delete_clip tool."""
    planned, cuts = [], []
    for name, arguments in edits:
        if name == "delete_clip_number":
            place = arguments["clip"]
            track = arguments.get("video_track", 1)
            here = sorted(seconds for seconds, on in cuts if on == track)
            arguments = {key: value for key, value in arguments.items() if key != "clip"}
            if place == MIDDLE and len(here) == 2:
                # "Cut at 5 and 10 and delete the middle one" means all that is between the cuts.
                arguments["seconds"], arguments["until_seconds"] = here
            elif place == MIDDLE and len(here) > 2:
                raise Question("Which piece is the middle one? Say a time inside it.")
            else:
                arguments["clip"] = "middle" if place == MIDDLE else place
        elif name == "cut_timeline":
            cuts.append((arguments["seconds"], arguments.get("video_track", 1)))
        planned.append(("delete_clip" if name == "delete_clip_number" else name, arguments))
    return planned


def last_first(edits: list[tuple[str, dict]]) -> list[tuple[str, dict]]:
    """Order deletes so that none of them moves or renumbers a clip that is still to go."""
    places = [arguments.get("clip") for _, arguments in edits]
    if places == [None] * len(places):
        return sorted(edits, key=lambda edit: edit[1]["seconds"], reverse=True)
    if len(edits) == 1:
        return edits
    numbers = [place for place in places if type(place) is int]
    # "The second and the last two" could be the same clip, and so could a time and a place.
    if len(numbers) < len(places) or min(numbers) < LAST and max(numbers) > 0:
        raise ValueError("Nothing was changed: those could overlap, so ask for one clip at a time")
    return sorted(edits, key=lambda edit: (edit[1]["clip"] > 0, -abs(edit[1]["clip"])))


def plan_edits(request: str, message: dict) -> list[tuple[str, dict]]:
    """The edits the model asked for, in a safe order. Refuses a plan that looks wrong."""
    edits = [(call["function"]["name"], call["function"]["arguments"]) for call in message.get("tool_calls") or []]
    seen = set()
    for name, arguments in edits:
        if name not in TOOLS:
            raise ValueError(f"Nothing was changed: the model asked for {name}, which is not allowed here")
        seconds = arguments.get("clip" if name == "delete_clip_number" else "seconds")
        if type(seconds) not in ((int,) if name == "delete_clip_number" else (int, float)):
            raise ValueError("Nothing was changed: the model gave no usable time or clip")
        edit = name, seconds, arguments.get("video_track", 1)
        if edit in seen:
            raise ValueError("Nothing was changed: the model asked for the same edit twice")
        seen.add(edit)
    if len(edits) > MOST_EDITS:
        raise ValueError(f"Nothing was changed: the model asked for {len(edits)} edits, and {MOST_EDITS} is the most")
    check_said(request, edits)
    edits = use_places(edits)
    if all(name == "delete_clip" for name, _ in edits):
        edits = last_first(edits)
    return edits


def describe(name: str, arguments: dict) -> str:
    """An edit in plain words, such as "cut at 5 seconds on track 2"."""
    clip = arguments.get("clip")
    if clip is not None:
        number = {1: "first", 2: "second", 3: "third", -1: "last", -2: "second to last"}
        text = f"delete the {number.get(clip, clip)} clip" if clip in number or type(clip) is str else (
            f"delete clip {clip}" if clip > 0 else f"delete clip {-clip} from the end")
    else:
        text = f"{'cut' if name == 'cut_timeline' else 'delete the clip'} at {arguments['seconds']:g} second{'' if arguments['seconds'] == 1 else 's'}"
    if "until_seconds" in arguments:
        text = f"delete everything from {arguments['seconds']:g} to {arguments['until_seconds']:g} seconds"
    if arguments.get("video_track", 1) != 1:
        text += f" on track {arguments['video_track']}"
    return text if arguments.get("close_gap", True) else text + ", leaving the gap"


async def plan_request(request: str, talk: Talk) -> list[tuple[str, dict]]:
    """The edits to make. Raises Question if the request, or the answer, is not clear."""
    check_request(request)
    chosen = talk.choose_middle(request)
    if chosen:
        return [chosen]
    request = talk.finish(request)
    message = await asyncio.to_thread(ask_model, request)
    try:
        edits = plan_edits(request, message)
        text = message.get("content", "").strip()
        if not edits and text != CANNOT:
            raise Question(text if text and "{" not in text else "What should I cut or delete?")
    except Question:
        talk.unclear = request
        raise
    return edits


async def run_request(client: Client, request: str, talk: Talk | None = None) -> list[str]:
    """Do what the request asks. Returns lines to show the user."""
    talk = talk or Talk()
    try:
        edits = await plan_request(request, talk)
    except Question as question:
        return [f"Question: {question}"]
    lines = [] if edits else [CANNOT]
    for number, (name, arguments) in enumerate(edits, 1):
        shown = describe(name, arguments)
        result = await client.call_tool(name, arguments)
        if result.is_error and "earlier or the later" in result.content[0].text and number == len(edits):
            talk.middle = {key: value for key, value in arguments.items() if key != "clip"}
            lines.append("Question: Two clips share the middle. Should I delete the earlier or the later one?")
            break
        if result.is_error and "already has a cut" in result.content[0].text and number < len(edits):
            lines.append(f"Already done: {shown}")  # What comes next can still use that cut.
            continue
        if result.is_error:
            lines.append(f"Failed: {shown}: {result.content[0].text}")
            if number < len(edits):
                lines.append(f"Stopped. {len(edits) - number} more not tried.")
            break
        lines.append(f"Done: {shown}")
    return lines


async def main() -> None:
    async with Client(StdioServerParameters(command=sys.executable, args=[str(SERVER)])) as client:
        request, talk = " ".join(sys.argv[1:]), Talk()
        once = bool(request)
        while request or (request := (await asyncio.to_thread(input, "Edit: ")).strip()):
            try:
                print("\n".join(await run_request(client, request, talk)))
            except ValueError as error:
                print(error)
            if once:
                return
            request = ""


if __name__ == "__main__":
    asyncio.run(main())
