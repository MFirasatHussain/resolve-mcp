"""MCP server: a menu of video editing tools that Claude can call.

Each @server.tool() function becomes one tool. Claude sees its name, its
docstring and its typed inputs, and decides when to call it.

Do not print() in here. The server talks to Claude over standard output, and
a stray print would corrupt the conversation.
"""

from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

import beats

server = MCPServer("resolve-mcp")


def load_audio(path: str):
    """Load audio, passing any problem on to Claude in plain words.

    Only a ToolError's message reaches Claude. Other errors are hidden.
    """
    try:
        return beats.load_audio(path)
    except ValueError as error:
        raise ToolError(str(error)) from error


@server.tool()
def find_beats(audio_path: str, sensitivity: float = 1.0) -> dict[str, Any]:
    """List the musical hits in an audio file, with their times in seconds.

    Use a full file path. Lower sensitivity finds more hits.
    """
    samples = load_audio(audio_path)
    return {
        "duration_seconds": round(len(samples) / beats.SAMPLE_RATE, 2),
        "hits": beats.find_hits(samples, sensitivity),
    }


@server.tool()
def suggest_cuts(audio_path: str, clip_count: int, fps: float = 30.0, min_gap_seconds: float = 0.25) -> dict[str, Any]:
    """Suggest where to cut between clips so each cut lands on a musical hit.

    Only suggests: it changes nothing in Resolve. Show the cuts to the user and
    get a yes before using them. It may return fewer cuts than requested if the
    song does not have enough hits.
    """
    if clip_count < 2:
        raise ToolError("clip_count must be at least 2")
    if fps <= 0:
        raise ToolError("fps must be above 0")
    samples = load_audio(audio_path)
    duration = len(samples) / beats.SAMPLE_RATE
    cuts = beats.choose_cuts(beats.find_hits(samples), clip_count, duration, min_gap_seconds)
    return {
        "cuts_requested": clip_count - 1,
        "cuts_found": len(cuts),
        "cuts": [{"seconds": time, "frame": round(time * fps)} for time in cuts],
    }


if __name__ == "__main__":
    server.run()
