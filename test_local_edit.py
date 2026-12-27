"""Check local_edit.py without a model or Resolve. Run by test_server.py."""

import asyncio
from types import SimpleNamespace
from unittest.mock import patch

import local_edit


class FakeClient:
    """Stands in for the MCP server. Edits at the times in fail_at are refused."""

    def __init__(self, fail_at: tuple = ()) -> None:
        self.fail_at = fail_at
        self.calls = []

    async def list_tools(self):
        names = ["find_beats", "make_timeline", *local_edit.TOOLS]
        return SimpleNamespace(tools=[SimpleNamespace(name=n, description="", input_schema={}) for n in names])

    async def call_tool(self, name: str, arguments: dict):
        self.calls.append((name, arguments["seconds"]))
        failed = arguments["seconds"] in self.fail_at
        return SimpleNamespace(is_error=failed, content=[SimpleNamespace(text="no clip there")])


def run(request: str, *edits: tuple, text: str = "", client: FakeClient | None = None):
    """Run a request with the model's reply decided here. Returns the calls made and the text shown."""
    client = client or FakeClient()
    calls = [{"function": {"name": name, "arguments": arguments}} for name, arguments in edits]

    def reply(_, tools):
        assert {tool["function"]["name"] for tool in tools} == set(local_edit.TOOLS), "offered other tools"
        return {"content": text, "tool_calls": calls}

    with patch.object(local_edit, "ask_model", reply):
        try:
            shown = "\n".join(asyncio.run(local_edit.run_request(client, request)))
        except ValueError as error:
            shown = str(error)
    return client.calls, shown


def cut(seconds, **more) -> tuple:
    return "cut_timeline", {"seconds": seconds, **more}


def delete(seconds, **more) -> tuple:
    return "delete_clip", {"seconds": seconds, **more}


def check_all() -> None:
    calls, shown = run("cut at 2 and 4", cut(2), cut(4))
    assert calls == [("cut_timeline", 2), ("cut_timeline", 4)] and shown.count("Done") == 2, shown
    # Deletes go from the end backwards. Mixed edits keep the order they were said in.
    assert run("delete at 3 and 9", delete(3), delete(9))[0] == [("delete_clip", 9), ("delete_clip", 3)]
    assert run("cut at 3, delete at 9", cut(3), delete(9))[0] == [("cut_timeline", 3), ("delete_clip", 9)]
    assert run("delete the clip", text="Which time?") == ([], "Which time?")

    calls, shown = run("cut at 2, 4 and 6", cut(2), cut(4), cut(6), client=FakeClient(fail_at=(4,)))
    assert len(calls) == 2 and "no clip there" in shown and "1 more not tried" in shown, shown

    for request, edits, reason in [
        ("undo that", [delete(0, close_gap=False)], "Ctrl+Z"),
        ("undo the cut at 5 seconds", [delete(5)], "Ctrl+Z"),
        ("get rid of it", [delete(0)], "say the time"),
        ("delete at 7", [delete(7), delete(7, close_gap=True)], "same edit twice"),
        ("delete at 7", [("delete_clip", {})], "no usable time"),
        ("delete at 7", [delete("7")], "no usable time"),
        ("make it at 7", [("make_timeline", {"seconds": 7})], "not allowed"),
        ("cut every second for 11 seconds", [cut(n) for n in range(1, 12)], "10 is the most"),
    ]:
        calls, shown = run(request, *edits)
        assert not calls and reason in shown, (request, calls, shown)


if __name__ == "__main__":
    check_all()
    print("Local-model checks passed")
