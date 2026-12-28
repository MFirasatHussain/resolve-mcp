"""MCP server: a menu of video editing tools that Claude can call.

Each @server.tool() function becomes one tool. Claude sees its name, its
docstring and its typed inputs, and decides when to call it.

Do not print() in here. The server talks to Claude over standard output, and
a stray print would corrupt the conversation.
"""

from typing import Any, Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

import beats
import live
import timeline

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
def suggest_cuts(
    audio_path: str,
    clip_count: int,
    start_seconds: float = 0.0,
    end_seconds: float | None = None,
    fps: float = 30.0,
    min_gap_seconds: float = 0.25,
) -> dict[str, Any]:
    """Suggest where to cut between clips so each cut lands on a musical hit.

    Only suggests: it changes nothing in Resolve. Show the cuts to the user and
    get a yes before using them. It may return fewer cuts than requested if the
    song does not have enough hits.

    To use only part of the song, set start_seconds and end_seconds. Without
    them it uses the whole song. In the result, song_seconds is the position in
    the song, while edit_seconds and edit_frame count from the section's start.
    """
    if clip_count < 2:
        raise ToolError("clip_count must be at least 2")
    if fps <= 0:
        raise ToolError("fps must be above 0")
    samples = load_audio(audio_path)
    song_length = len(samples) / beats.SAMPLE_RATE
    if end_seconds is None:
        end_seconds = song_length
    if start_seconds < 0 or end_seconds > song_length + 0.01:
        raise ToolError(f"The section must be inside the song, which is {song_length:.2f} seconds long")
    if end_seconds - start_seconds < 1:
        raise ToolError("end_seconds must be at least 1 second after start_seconds")

    # Hits are judged against the section alone, so a quiet part still gets cuts.
    # Starting on a whole analysis step keeps hit strengths the same as in the full song.
    first_sample = round(start_seconds * beats.SAMPLE_RATE / beats.HOP) * beats.HOP
    start_seconds = first_sample / beats.SAMPLE_RATE
    samples = samples[first_sample:int(end_seconds * beats.SAMPLE_RATE)]
    duration = len(samples) / beats.SAMPLE_RATE
    cuts = beats.choose_cuts(beats.find_hits(samples), clip_count, duration, min_gap_seconds)
    return {
        "cuts_requested": clip_count - 1,
        "cuts_found": len(cuts),
        "section": {"start_seconds": round(start_seconds, 3), "end_seconds": round(end_seconds, 3)},
        "cuts": [
            {
                "song_seconds": round(start_seconds + time, 3),
                "edit_seconds": time,
                "edit_frame": round(time * fps),
            }
            for time in cuts
        ],
    }


@server.tool()
def make_timeline(
    name: str,
    clip_paths: list[str],
    cut_frames: list[int],
    audio_path: str,
    start_seconds: float = 0.0,
    end_seconds: float | None = None,
    fps: int = 30,
    width: int = 1080,
    height: int = 1920,
) -> dict[str, Any]:
    """Write a timeline file for DaVinci Resolve, with the clips cut to the song.

    Only call this after the user has approved the cuts. cut_frames are the
    edit_frame values from suggest_cuts, and clip_paths needs one more entry
    than cut_frames, in playing order. Use the same section and fps as in
    suggest_cuts. Each clip plays from its beginning, without its own sound.
    The default size is vertical video.

    This does not open or change Resolve. Tell the user to import the file with
    File > Import > Timeline.
    """
    try:
        if end_seconds is None:
            end_seconds = float(timeline.probe(audio_path)["seconds"])
        return timeline.write_timeline(
            name, clip_paths, cut_frames, audio_path, start_seconds, end_seconds, fps, (width, height)
        )
    except ValueError as error:
        raise ToolError(str(error)) from error


@server.tool()
def cut_timeline(seconds: float, video_track: int = 1) -> dict[str, Any]:
    """Cut the timeline that is open in DaVinci Resolve right now.

    Use this when the user asks for a cut at a time. seconds counts from the
    start of the timeline, so "1 minute 5 seconds" is 65. It splits the clip on
    that video track, with its linked sound, and leaves other tracks whole. The
    user does not need to click anything. To undo it in Resolve, press Ctrl+Z
    once, plus twice for each other track, because the other tracks are locked
    during the cut and those are steps too. For several cuts, call it once per cut, one after another.
    """
    try:
        project = live.cut(seconds, video_track)
    except ValueError as error:
        raise ToolError(str(error)) from error
    return {"project": project, "cut_at_seconds": seconds, "video_track": video_track}


@server.tool()
def delete_clip(
    seconds: float | None = None,
    video_track: int = 1,
    close_gap: bool = True,
    clip: int | Literal["middle", "earlier middle", "later middle"] | None = None,
    until_seconds: float | None = None,
) -> dict[str, Any]:
    """Delete a clip from the timeline that is open in DaVinci Resolve right now.

    Use this when the user asks to delete or remove a clip. Say which one with
    either seconds or clip, not both. seconds is any moment inside that clip,
    counted from the start of the timeline, so "1 minute 5 seconds" is 65. clip
    is its place on the track: 1 is the first, 2 the second, -1 the last, -2 the
    one before it, or "middle". With an even number of clips there are two in the
    middle: this then changes nothing and says so. Ask the user which one they
    mean, and use "earlier middle" or "later middle". Its linked sound goes too,
    and the source file is kept.

    To delete everything between two cuts, however many clips that is, give the
    first cut as seconds and the second as until_seconds. Both must already be
    cuts, or the start or end of a clip, so call cut_timeline first if needed.

    With close_gap, later clips on that track and its sound's track move earlier
    to fill the hole. Set it to false when the user wants an empty space there,
    wants later clips to stay in time with the music, or is deleting an overlay
    from track 2 or higher. Other tracks, such as music, never move.

    The user does not need to click anything. To undo it in Resolve, press Ctrl+Z
    once. If the gap was closed, add two presses for each other track, because
    those are locked during the edit and that adds steps. Times and places after the clip change once it is gone, so
    delete the latest clip first when removing several.
    """
    try:
        project = live.delete(seconds, video_track, close_gap, clip, until_seconds)
    except ValueError as error:
        raise ToolError(str(error)) from error
    place = {"deleted_clip_at_seconds": seconds} if clip is None else {"deleted_clip": clip}
    if until_seconds is not None:
        place = {"deleted_from_seconds": seconds, "deleted_until_seconds": until_seconds}
    return {"project": project, **place, "video_track": video_track, "gap_closed": close_gap}


@server.tool()
def trim_clip(
    seconds: float,
    edge: Literal["start", "end"],
    remove_seconds: float | None = None,
    video_track: int = 1,
    close_gap: bool = True,
) -> dict[str, Any]:
    """Shorten a clip in the timeline that is open in DaVinci Resolve right now.

    Use this when the user asks to trim, shorten or tighten a clip. seconds is
    counted from the start of the timeline. There are two ways to use it:
    - "take 2 seconds off the end of the clip at 7 seconds": seconds is any
      moment inside the clip (7), edge is "end" and remove_seconds is 2.
    - "make that clip end at 9 seconds": leave remove_seconds out. seconds is
      where the clip should now start or end (9), and must be inside the clip.

    Its linked sound is trimmed too, and the source file is kept. It cannot make
    a clip longer.

    With close_gap, later clips on that track and its sound's track move earlier
    to fill the hole, so trimming a start leaves the clip where it began. Set it
    to false when the user wants an empty space, wants later clips to stay in
    time with the music, or is trimming an overlay on track 2 or higher. Other
    tracks, such as music, never move.

    The user does not need to click anything. To undo it in Resolve, press Ctrl+Z
    twice, plus twice for each other track, because those are locked during the
    edit. When trimming several clips, do the latest first, because
    times after a trim change when the gap closes.
    """
    try:
        project = live.trim(seconds, edge, remove_seconds, video_track, close_gap)
    except ValueError as error:
        raise ToolError(str(error)) from error
    return {"project": project, "trimmed": edge, "video_track": video_track, "gap_closed": close_gap}


if __name__ == "__main__":
    server.run()
