"""Check local_edit.py without a model or Resolve. Run by test_server.py."""

import asyncio
import io
import json
from types import SimpleNamespace
from unittest.mock import patch

import local_edit
from spoken_times import plain_seconds


class FakeClient:
    """Stands in for the MCP server. Edits at the times in fail_at are refused."""

    def __init__(self, fail_at: tuple = ()) -> None:
        self.fail_at, self.reason = fail_at, "no clip there"
        self.calls = []

    async def call_tool(self, name: str, arguments: dict):
        place = arguments.get("clip", arguments.get("seconds"))
        self.calls.append((name, place))
        text = "Should it be the earlier or the later one?" if place == "middle" else self.reason
        return SimpleNamespace(is_error=place in self.fail_at, content=[SimpleNamespace(text=text)])


def run(request: str, *edits: tuple, text: str = "", client: FakeClient | None = None, talk=None):
    """Run a request with the model's reply decided here. Returns the calls made and the text shown."""
    client = client or FakeClient()
    calls = [{"function": {"name": name, "arguments": arguments}} for name, arguments in edits]

    def reply(_):
        return {"content": text, "tool_calls": calls}

    with patch.object(local_edit, "ask_model", reply):
        try:
            shown = "\n".join(asyncio.run(local_edit.run_request(client, request, talk)))
        except ValueError as error:
            shown = str(error)
    return client.calls, shown


def cut(seconds, **more) -> tuple:
    return "cut_timeline", {"seconds": seconds, **more}


def delete(seconds, **more) -> tuple:
    return "delete_clip", {"seconds": seconds, **more}


def place(clip, **more) -> tuple:
    return "delete_clip_number", {"clip": clip, **more}


def ask(request: str, reply: str) -> tuple[str, dict]:
    """Run ask_model against a made-up Ollama. Returns the prompt it sent and what it understood."""
    sent = []

    def urlopen(call, timeout):
        sent.append(json.loads(call.data)["prompt"])
        return io.BytesIO(json.dumps({"response": reply}).encode())

    with patch("urllib.request.urlopen", urlopen):
        message = local_edit.ask_model(request)
    return sent[0], message


def check_all() -> None:
    for spoken, plain in [
        ("Cut at 1:15", "cut at 75 seconds"),
        ("cut at a minute and a half", "cut at 90 seconds"),
        ("cut at 1 minute and 5 seconds", "cut at 65 seconds"),
        ("cut at two and a half seconds", "cut at 2.5 seconds"),
        ("cut at three point five seconds", "cut at 3.5 seconds"),
        ("delete the one at thirty five seconds", "delete the one at 35 seconds"),
        ("cut track one at one second", "cut track 1 at 1 second"),
        ("cut at 2, 4 and 6 seconds", "cut at 2, 4 and 6 seconds"),
        ("cut at the 5th and the tenth second", "cut at the 5 and the 10 second"),
        ("delete the third clip", "delete the 3rd clip"),
        ("cut two seconds after 10 seconds", "cut at 12 seconds"),
        ("cut at 2 seconds before the 1 minute mark", "cut at 58 seconds"),
        ("cut half a second after 5 seconds", "cut at 5.5 seconds"),
        ("cut 9 seconds from the start", "cut at 9 seconds"),
        ("cut every 5 seconds until 20", "cut at 5, 10, 15 and 20 seconds"),
        ("cut every 5 seconds from 10 to 20 seconds", "cut at 10, 15 and 20 seconds"),
        ("cut every 5 seconds", "cut every 5 seconds"),
    ]:
        assert plain_seconds(spoken) == plain, (spoken, plain_seconds(spoken))

    prompt, message = ask("Delete the clip at 1:10", "call:delete_clip{seconds:70,video_track:1,close_gap:false}")
    assert "\ndelete the clip at 70 seconds<end_of_turn>" in prompt and "REQUEST" not in prompt, prompt[-120:]
    assert message["tool_calls"] == [{"function": {"name": "delete_clip", "arguments": {
        "seconds": 70, "video_track": 1, "close_gap": False,
    }}}], message
    message = ask("cut at 3", "<start_function_call>:cut_timeline{seconds:3,video_track:1}<end_function_call>")[1]
    assert message["tool_calls"][0]["function"]["name"] == "cut_timeline", message
    assert ask("play", "I can only cut.")[1] == {"content": "I can only cut.", "tool_calls": []}

    calls, shown = run("cut at 2 and 4", cut(2), cut(4))
    assert calls == [("cut_timeline", 2), ("cut_timeline", 4)] and shown.count("Done") == 2, shown
    assert run("delete at 3", delete(3, video_track=2, close_gap=False))[1] == (
        "Done: delete the clip at 3 seconds on track 2, leaving the gap"
    )
    # Deletes go from the end backwards. Mixed edits keep the order they were said in.
    assert run("delete at 3 and 9", delete(3), delete(9))[0] == [("delete_clip", 9), ("delete_clip", 3)]
    assert run("cut at 3, delete at 9", cut(3), delete(9))[0] == [("cut_timeline", 3), ("delete_clip", 9)]
    assert run("delete the clip", text="Which time?") == ([], "Question: Which time?")

    calls, shown = run("cut at 2, 4 and 6", cut(2), cut(4), cut(6), client=FakeClient(fail_at=(4,)))
    assert len(calls) == 2 and "no clip there" in shown and "1 more not tried" in shown, shown

    # A cut that is already there does not stop the rest, unless it was the only thing asked.
    client = FakeClient(fail_at=(5,))
    client.reason = "video track 1 already has a cut at 5 seconds"
    calls, shown = run("cut at 5 and 9", cut(5), cut(9), client=client)
    assert len(calls) == 2 and shown == "Already done: cut at 5 seconds\nDone: cut at 9 seconds", shown
    assert run("cut at 5", cut(5), client=client)[1].startswith("Failed")

    for request, edits, reason in [
        ("undo that", [delete(0, close_gap=False)], "Ctrl+Z"),
        ("undo the cut at 5 seconds", [delete(5)], "Ctrl+Z"),
        ("get rid of it", [delete(0)], "What time"),
        ("split it 18 seconds in", [cut(19)], "What time"),
        ("delete the first clip", [place(3)], "Which clip"),
        ("delete the last clip", [place(0)], "Which clip"),
        ("cut at 2, 4 and 6, delete the middle one", [cut(2), cut(4), cut(6), place(0)], "Which piece"),
        ("delete the clip at 3 and the last one", [delete(3), place(-1)], "one clip at a time"),
        ("delete the second and the last 2", [place(2), place(-1), place(-2)], "one clip at a time"),
        ("delete the last clip", [place("last")], "no usable time or clip"),
        ("delete at 7", [delete(7), delete(7, close_gap=True)], "same edit twice"),
        ("delete at 7", [("delete_clip", {})], "no usable time"),
        ("delete at 7", [delete("7")], "no usable time"),
        ("make it at 7", [("make_timeline", {"seconds": 7})], "not allowed"),
        ("cut every second until 11 seconds", [cut(n) for n in range(1, 12)], "10 is the most"),
        ("cut at 1 2 3 4 5 6 7 8 9 10 11", [cut(n) for n in range(1, 12)], "10 is the most"),
    ]:
        calls, shown = run(request, *edits)
        assert not calls and reason in shown, (request, calls, shown)

    # Clips named by place. Several go in an order that never renumbers one that is still to go.
    for request, edits, expected in [
        ("delete the middle one", [place(0)], ["middle"]),
        ("delete the first and last clip", [place(1), place(-1)], [-1, 1]),
        ("delete the last 2 clips", [place(-1), place(-2)], [-2, -1]),
        ("delete the first 3 clips", [place(1), place(2), place(3)], [3, 2, 1]),
        ("cut at 5 and 10 and delete the middle one", [cut(5), cut(10), place(0)], [5, 10, 5]),
        ("cut at 5 and delete the first one", [cut(5), place(1)], [5, 1]),
        ("cut at 5 and 10 on track 2 and delete the middle one", [cut(5, video_track=2), cut(10, video_track=2),
                                                                   place(0)], [5, 10, "middle"]),
    ]:
        calls, shown = run(request, *edits)
        assert [at for _, at in calls] == expected and "Question" not in shown, (request, calls, shown)
    shown = run("cut at 10 and 5 and delete the middle one", cut(10), cut(5), place(0))[1]
    assert shown.endswith("Done: delete everything from 5 to 10 seconds"), shown
    assert run("delete the last clip", place(-1, close_gap=False))[1] == "Done: delete the last clip, leaving the gap"

    assert run("cut at 1 second", cut(1.0))[1] == "Done: cut at 1 second"

    # A short answer finishes the request. A new request or "never mind" drops the question.
    talk = local_edit.Talk()
    assert run("delete the blurry one", text="Which clip is the blurry one?", talk=talk)[1].startswith("Question: Which")
    assert talk.finish("the second one") == "delete the blurry one, the second one"
    assert talk.finish("play") == "play"
    talk.unclear = "cut every 5 seconds"
    assert plain_seconds(talk.finish("15 seconds")) == "cut at 5, 10 and 15 seconds"
    for said, heard in [("cut at 5 seconds", "cut at 5 seconds"), ("never mind", None)]:
        talk.unclear = "cut it"
        try:
            assert talk.finish(said) == heard
        except ValueError as error:
            assert heard is None and "Okay" in str(error)
        assert talk.unclear is None
    assert run("play the clip", text=local_edit.CANNOT)[1] == local_edit.CANNOT

    # Two clips share the middle: ask, keep asking until it is clear, then delete that one.
    calls, shown = run("delete the middle one", place(0, close_gap=False), client=FakeClient(("middle",)), talk=talk)
    assert calls == [("delete_clip", "middle")] and shown.startswith("Question"), shown
    assert run("the nice one", talk=talk) == ([], "Question: Should I delete the earlier or the later one?")
    calls, shown = run("the second one", talk=talk)
    assert calls == [("delete_clip", "later middle")] and "leaving the gap" in shown, (calls, shown)
    assert talk.middle is None


if __name__ == "__main__":
    check_all()
    print("Local-model checks passed")
