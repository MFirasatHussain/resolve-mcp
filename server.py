"""MCP server: a menu of video editing tools that Claude can call.

Each @server.tool() function becomes one tool. Claude sees its name, its
docstring and its typed inputs, and decides when to call it.

Do not print() in here. The server talks to Claude over standard output, and
a stray print would corrupt the conversation.
"""

from typing import Any, Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel, Field

import beats
import build
import comic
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
def cut_timeline_to_beat(
    cut_seconds: list[float], section_starts_at: float = 0.0, video_track: int = 1
) -> dict[str, Any]:
    """Cut the timeline that is open in DaVinci Resolve right now at many musical hits, in one go.

    Use this when the user asks to cut the open timeline to the beat or to the music.
    First call suggest_cuts on the song's file, with one more clip than the cuts wanted.
    Show the user the cuts and get a yes. Then give all its edit_seconds here as cut_seconds.

    edit_seconds count from the start of the section of the song. section_starts_at is where
    that moment of the song plays on the timeline, in seconds, and is added to every cut. It is
    0 if the section starts together with the timeline. If you do not know where the song
    starts on the timeline, ask the user, because this cannot see it.

    It splits the clips on that video track, with their linked sound, and leaves other
    tracks, such as the music, whole. Nothing moves and nothing is removed. Cuts that are
    already there stay. If any time has no clip, nothing is cut. It takes about a second per
    cut, for up to 60 cuts, and the user should not use Resolve meanwhile. To undo it all in
    Resolve, press Ctrl+Z once per new cut, plus twice for each other track.
    """
    try:
        times = [section_starts_at + seconds for seconds in cut_seconds]
        project = live.cut_many(times, video_track)
    except ValueError as error:
        raise ToolError(str(error)) from error
    return {"project": project, "cuts_at_seconds": [round(time, 3) for time in sorted(times)], "video_track": video_track}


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
    For cuts made with cut_timeline_to_beat, give the times it returned.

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


@server.tool()
def zoom_clip(
    zoom: float = 1.2,
    seconds: float | None = None,
    clip: int | Literal["middle", "earlier middle", "later middle"] | None = None,
    set_back: bool = False,
    video_track: int = 1,
) -> dict[str, Any]:
    """Punch in on a clip in the timeline that is open in DaVinci Resolve right now, or set it back.

    Use this when the user asks to punch in, zoom in, go closer or wider on a clip. It is
    an instant, steady zoom for the whole clip. A zoom that moves needs build_edit.
    zoom counts from how the clip looks now: 1.2 is a normal punch in, 1.5 a strong one,
    2 twice as close, and 0.8 goes wider, which can show black around the picture. The
    middle of the frame stays in the middle.

    Say which clip with either seconds or clip, not both. seconds is any moment inside it,
    counted from the start of the timeline, so "1 minute 5 seconds" is 65. clip is its
    place on the track: 1 is the first, -1 the last, or "middle". With an even number of
    clips, "middle" changes nothing: ask which one, and use "earlier middle" or "later middle".

    To punch in for only a part, such as from 5 to 7 seconds, first call cut_timeline at 5
    and at 7, then this with a time in between.

    With set_back, zoom is not used: the clip goes back to how it looked before the first
    zoom made with this tool, also after several zooms or on another day.

    Nothing moves on the timeline. The user does not need to click anything. To undo it in
    Resolve, press Ctrl+Z once, or up to three times if the clip had been moved off-center.
    """
    try:
        project = live.zoom(None if set_back else zoom, seconds, video_track, clip)
    except ValueError as error:
        raise ToolError(str(error)) from error
    place = {"clip_at_seconds": seconds} if clip is None else {"clip": clip}
    change = {"set_back": True} if set_back else {"times_closer": zoom}
    return {"project": project, **place, "video_track": video_track, **change}


class TimedTitle(BaseModel):
    """Words that appear on the open timeline."""

    text: str
    seconds: float = Field(description="When it appears")
    length: float | None = Field(None, description=(
        "Seconds it stays. Leave out to stay until the next title, or 2 seconds for the last one"
    ))


@server.tool()
def add_titles(
    titles: list[TimedTitle],
    position: Literal["top", "center", "bottom"] = "center",
    size: float = 0.1,
    color: str = "#FFFFFF",
    section_starts_at: float = 0.0,
) -> dict[str, Any]:
    """Add text to the timeline that is open in DaVinci Resolve right now, over the picture.

    Use this when the user asks for a title, caption, text or words at a time. seconds counts from
    the start of the timeline, so "1 minute 5 seconds" is 65. "A title that says HELLO at 5 seconds
    for 3 seconds" is one title. Several titles in one call share their look and may not overlap.

    For words one by one on the beat, give one title per word, without a length. First call
    suggest_cuts on the song's file for the section, with one more clip than there are words. Show the
    user which word lands where and get a yes. Then use its edit_seconds as the seconds, and give
    where that section starts on the timeline as section_starts_at, which is added to every time.
    If you do not know where the song starts on the timeline, ask, because this cannot see it.

    size 0.1 suits a caption, and 0.3 a single short word that should fill much of the frame. Long
    text breaks into lines by itself, and a title with a word too long for the frame gets smaller, so
    lyrics can share a big size. The font is Arial Bold. color is written like #FFCC00.

    Nothing else on the timeline moves. The titles go on the lowest video track that is above the
    picture there, or on a new one. The result says which. To remove one, use delete_clip with that
    video_track and close_gap false. A title that would run past the end of the timeline stops there.
    It takes about a second per title, and the user should not use Resolve meanwhile. To undo it, press
    Ctrl+Z in Resolve twice for each title, or three times for one shorter than a second, plus once if
    it needed a new track.
    """
    try:
        words = [(title.text, title.seconds + section_starts_at, title.length) for title in titles]
        project, track = live.titles(words, position, size, color)
    except ValueError as error:
        raise ToolError(str(error)) from error
    return {"project": project, "titles": len(titles), "video_track": track}


@server.tool()
def undo_edit() -> dict[str, Any]:
    """Undo the last edit made with these tools on the timeline that is open in DaVinci Resolve right now.

    Use this when the user says undo, take that back, or that was wrong. It takes back one whole
    edit: one call of cut_timeline, cut_timeline_to_beat, delete_clip, trim_clip, zoom_clip or
    add_titles, with everything that call did. The result says which kind it was. Call it again for
    the edit before that. If one request took several calls, such as two cuts and a delete, call
    it once for each, and only for those.

    It changes nothing and says so if anything else was done in Resolve since, because that would be
    lost too. It also cannot undo build_edit, which only adds a new timeline, or edits from before this server started. It takes
    about a second for each step, so many cuts or titles can take a minute. The user should not
    use Resolve meanwhile. In Resolve, Ctrl+Shift+Z brings the edit back, one step at a time.
    """
    try:
        project, undone = live.undo()
    except ValueError as error:
        raise ToolError(str(error)) from error
    return {"project": project, "undone": undone}


class Move(BaseModel):
    """A zoom or pan that happens while the clip plays. Leave out what should not change."""

    zoom: float | None = None
    x: float | None = None
    y: float | None = None
    start_frame: int = Field(0, description="When the move starts, in frames from the clip's own start")
    end_frame: int | None = Field(None, description="When it ends. Leave out for the end of the clip")


class Crop(BaseModel):
    """How much to cut off each side of the picture, in percent of its width or height."""

    left: float = 0
    right: float = 0
    top: float = 0
    bottom: float = 0


class Clip(BaseModel):
    """A video or still image on the timeline."""

    path: str = Field(description="Full path of the file")
    start_frame: int = Field(description="Where it starts on the timeline, in frames from 0")
    frames: int = Field(description="How long it lasts on the timeline, in frames")
    from_seconds: float = Field(0, description="Where in the file to start playing")
    track: int = Field(1, description="1 is the bottom track. Higher ones cover it")
    speed: float = Field(100, description="Percent. 50 is half-speed slow motion")
    zoom: float = Field(1, description="1 fills the frame. 2 is twice as close")
    whole_picture: bool = Field(False, description=(
        "Zoom 1 then shows all of it, with bars if its shape differs from the frame. Use this for a logo"
    ))
    x: float = Field(0, description="Pixels to the right of the center")
    y: float = Field(0, description="Pixels above the center")
    move: Move | None = Field(None, description="Zoom or pan to here while it plays")
    rotate: float = Field(0, description="Degrees to tilt it clockwise. Negative tilts it the other way")
    crop: Crop | None = Field(None, description=(
        "Show only part of the picture, such as a strip with the eyes. That part stays where it was, so use x and y to move it"
    ))
    fade_in: int = Field(0, description="Frames it takes to appear from nothing. What is on the tracks below shows through")
    fade_out: int = Field(0, description="Frames it takes to disappear at its end")
    black_and_white: bool = False
    grain: float = Field(0, description="Film grain, from 0 for none to 1 for heavy")
    video_inside: bool = Field(False, description=(
        "For an image with a clear background, such as a logo: the video on the track above shows only inside it"
    ))


class Title(BaseModel):
    """Centered white text."""

    text: str
    start_frame: int
    frames: int
    track: int = Field(1, description="Must be free at that time")
    font: str = Field("Arial", description="A font installed on this computer")
    style: str = Field("Bold", description="The font's style, such as Regular or Bold")
    size: float = Field(0.1, description=(
        "0.1 suits a caption. A 5-letter word about fills a vertical video's width at 0.45"
    ))
    x: float = Field(0, description="Pixels to the right of the center")
    y: float = Field(0, description="Pixels above the center")
    fade_in: int = Field(0, description="Frames it takes to appear from nothing. What is on the tracks below shows through")
    fade_out: int = Field(0, description="Frames it takes to disappear at its end")
    video_inside: bool = Field(False, description="The video on the track above shows only inside the letters")


@server.tool()
def build_edit(
    name: str,
    clips: list[Clip],
    titles: list[Title] | None = None,
    audio_path: str | None = None,
    audio_start_seconds: float = 0.0,
    new_project: str | None = None,
    fps: int = 30,
    width: int = 1080,
    height: int = 1920,
) -> dict[str, Any]:
    """Build a whole edit in DaVinci Resolve as a new timeline, and open it.

    Use this to make an edit from clips: several tracks, any part of each clip,
    slow motion, zooms and pans, tilted or cropped pictures, fades, black and white,
    film grain, titles, a logo, and black where nothing is placed. The user does not need to click anything. It never changes a timeline
    that already exists. To change a finished edit, use the other tools or build
    it again under a new name. To cut on the beat, get frames from suggest_cuts,
    with the same fps. The default size is vertical video.

    For video that shows only inside letters or a logo, with black around it: put
    the title or image on track 1 with video_inside, and the video on track 2 at
    the same time. To flash a picture over a shot, put it on a higher track for a few
    frames. An image with a clear background covers only its own shape. To change a shot
    slowly to black and white, put the same part of it on a higher track with
    black_and_white and fade_in. For lyrics word by word, use one title per word.

    With new_project it saves and closes the open project, then makes a project
    with that name. Only do that when the user asks for a new project. Otherwise
    the timeline goes into the open project. Either way it saves the project afterwards.
    Clips play without their own sound.
    """
    try:
        return build.build(
            name, [clip.model_dump() for clip in clips], [title.model_dump() for title in titles or []],
            audio_path, audio_start_seconds, new_project, fps, (width, height),
        )
    except ValueError as error:
        raise ToolError(str(error)) from error


@server.tool()
def make_comic_picture(
    path: str,
    output_path: str,
    seconds: float = 0,
    outlines: list[list[tuple[float, float]]] | None = None,
    colors: list[str] | None = None,
) -> str:
    """Turn one moment of a video, or an image, into a comic-book picture, saved as a PNG.

    It draws ink lines, flat shades and printed dots. Use it to flash comic art over
    a shot in build_edit: put the picture on a higher track for 1 to 4 frames, with
    the same zoom and position the shot has at that moment, and it covers the shot
    exactly. Take seconds from the same moment of the clip that is on screen then.

    To turn only a person or thing into art, trace it: outlines is a list of shapes,
    each a list of [x, y] points in percent from the picture's top left. Everything
    outside is clear. It does not find people or things by itself, so look at the
    frame before tracing. Colors, such as ["#120308", "#C4122F", "#FFE08A"], replace
    the real ones, from shadows to highlights. Leave them out to keep the real colors,
    made stronger. It never replaces a file that already exists.
    """
    try:
        return comic.make(path, output_path, seconds, outlines, colors)
    except ValueError as error:
        raise ToolError(str(error)) from error


if __name__ == "__main__":
    server.run()
