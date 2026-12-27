"""Edit the open Resolve timeline with a small model on this computer, not Claude.

    .venv\\Scripts\\python local_edit.py "cut at 2, 4 and 6 seconds"
    .venv\\Scripts\\python local_edit.py            (asks for one request after another)

The model is FunctionGemma 270M, trained on cut and delete requests. It runs in Ollama
and only picks the tools. The edits go through server.py,
the same MCP server Claude uses. What is printed comes from the tools, so the model
cannot claim an edit that did not happen.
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

from spoken_times import plain_seconds

SERVER = Path(__file__).with_name("server.py")
OLLAMA = "http://127.0.0.1:11434/api/generate"
MODEL = os.environ.get("RESOLVE_LOCAL_MODEL", "voice-davinci-gemma")
TOOLS = ("cut_timeline", "delete_clip")
MOST_EDITS = 10
UNDO = re.compile(r"\b(undo|revert|take (that|it) back|put (that|it) back|bring (that|it) back)\b", re.I)
TIME = re.compile(
    r"\d|\b(one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|\w+teen|twenty|thirty|forty|fifty|sixty"
    r"|half|minute|first|start|beginning)\b", re.I,
)
# The exact text the model was trained on, with its own short copy of the two tools.
PROMPT = Path(__file__).with_name("local_prompt.txt")
CALL = re.compile(r"call:(\w+)\{(.*?)\}")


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


def plan_edits(request: str, message: dict) -> list[tuple[str, dict]]:
    """The edits the model asked for, in a safe order. Refuses a plan that looks wrong."""
    edits = [(call["function"]["name"], call["function"]["arguments"]) for call in message.get("tool_calls") or []]
    seen = set()
    for name, arguments in edits:
        if name not in TOOLS:
            raise ValueError(f"Nothing was changed: the model asked for {name}, which is not allowed here")
        seconds = arguments.get("seconds")
        if type(seconds) not in (int, float):
            raise ValueError("Nothing was changed: the model gave no usable time")
        edit = name, seconds, arguments.get("video_track", 1)
        if edit in seen:
            raise ValueError("Nothing was changed: the model asked for the same edit twice")
        seen.add(edit)
    if edits and not TIME.search(request):
        raise ValueError("Nothing was changed: say the time of the edit, such as \"at 7 seconds\"")
    if len(edits) > MOST_EDITS:
        raise ValueError(f"Nothing was changed: the model asked for {len(edits)} edits, and {MOST_EDITS} is the most")
    if all(name == "delete_clip" for name, _ in edits):
        # Closing a gap moves later clips, so the times stay right only from the end backwards.
        edits.sort(key=lambda edit: edit[1]["seconds"], reverse=True)
    return edits


def describe(name: str, arguments: dict) -> str:
    """An edit in plain words, such as "cut at 5 seconds on track 2"."""
    text = f"{'cut' if name == 'cut_timeline' else 'delete the clip'} at {arguments['seconds']:g} seconds"
    if arguments.get("video_track", 1) != 1:
        text += f" on track {arguments['video_track']}"
    return text if arguments.get("close_gap", True) else text + ", leaving the gap"


async def run_request(client: Client, request: str) -> list[str]:
    """Do what the request asks. Returns lines to show the user."""
    check_request(request)
    message = await asyncio.to_thread(ask_model, request)
    edits = plan_edits(request, message)
    if not edits:
        return [message.get("content", "").strip() or "The model did not choose an edit."]
    lines = []
    for number, (name, arguments) in enumerate(edits, 1):
        shown = describe(name, arguments)
        result = await client.call_tool(name, arguments)
        if result.is_error:
            lines.append(f"Failed: {shown}: {result.content[0].text}")
            if number < len(edits):
                lines.append(f"Stopped. {len(edits) - number} more not tried.")
            break
        lines.append(f"Done: {shown}")
    return lines


async def main() -> None:
    async with Client(StdioServerParameters(command=sys.executable, args=[str(SERVER)])) as client:
        request = " ".join(sys.argv[1:])
        once = bool(request)
        while request or (request := (await asyncio.to_thread(input, "Edit: ")).strip()):
            try:
                print("\n".join(await run_request(client, request)))
            except ValueError as error:
                print(error)
            if once:
                return
            request = ""


if __name__ == "__main__":
    asyncio.run(main())
