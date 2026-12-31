"""Edit the timeline that is open in DaVinci Resolve, without the user clicking.

Free Resolve runs Lua scripts only from its own menu. So this writes the edit
into a script there and presses the menu item through Windows accessibility,
the same way a screen reader does. No MCP code in here.
"""

import contextlib
import ctypes
import json
import re
import sys
import tempfile
import textwrap
import threading
import time
import uuid
from ctypes import wintypes
from pathlib import Path

sys.coinit_flags = 0  # Lets any of the server's threads use accessibility.
import comtypes  # noqa: E402
import comtypes.client  # noqa: E402

TEMPLATE = Path(__file__).with_name("resolve_scripts") / "edit.lua"
SCRIPT = Path(
    r"C:\ProgramData\Blackmagic Design\DaVinci Resolve\Fusion\Scripts\Utility\resolve-mcp edit.lua"
)
IDLE = "-- resolve-mcp writes each edit here just before running it.\n"

# What the script can show. The numbers match those in edit.lua.
RUNNING, READY, DONE, READY_AGAIN = 2, 3, 4, 21
STEP, STEP_AGAIN = 23, 1  # For an undo.
REQUESTS = {READY, READY_AGAIN, STEP, STEP_AGAIN}
# How long to wait for the script's next step. Longer than the script itself waits, and it first reads every clip,
# which takes seconds in a big project. Giving up sooner would call an edit failed that is still going on.
STEP_SECONDS = 20
SETTLE_SECONDS = 0.3  # How long a script may take to end after its last visible step.
REASONS = {
    5: "Nothing was changed: video track {track} has no clip at {when}",
    6: "Nothing was cut: video track {track} already has a cut at {when}",
    7: "Nothing was changed: video track {track}, or the track with that clip's sound, is locked",
    8: "Nothing was changed: timelines with drop-frame timecode are not supported yet",
    9: "Resolve did not make the edit as expected. Check the timeline before trying again",
    10: "Nothing was changed: sound on that clip's track runs past its picture, so closing the gap would "
        "cut into other clips. It can still be deleted if the gap is left open",
    11: "Nothing was changed: video track {track} has too few clips for that",
    12: "Nothing was changed: video track {track} has an even number of clips, so two share the middle. "
        "Should it be the earlier or the later one?",
    15: "Nothing was changed: deleting a stretch needs a cut at both of its ends on video track {track}",
    16: "Nothing was changed: that stretch is shorter than one frame",
    17: "Nothing was changed: there is an empty space in that stretch on video track {track}, which Resolve "
        "cannot close. The clips can still be deleted if the gap is left open",
    13: "Nothing was changed: that trim would take off all of the clip on video track {track}, or none of it",
    14: "Nothing was changed: that clip's sound does not start or end together with its picture there, so "
        "one trim would not fit both",
    18: "Nothing was made: this project already has a timeline with that name. Pick another name",
    19: "Nothing was made: a project with that name already exists. Pick another name",
    20: "Resolve could not import the edit, so no timeline was made",
    22: "Nothing was changed: the sound of these clips is on different tracks, and some of it would be cut "
        "in the wrong place. Make these cuts one at a time",
}

CHANGED = (
    "Nothing was undone: the timeline was changed in another way since the last edit made here, and that would be "
    "lost too. Use Ctrl+Z in Resolve instead"
)

# A zoom shares these numbers with refusals of other edits, because a number must stay below 24.
ZOOM_REASONS = {
    **REASONS,
    6: "Nothing was changed: that clip looks the way it did before any zoom made here, so there is nothing to set back",
    13: "Nothing was changed: that is closer than Resolve can zoom",
    14: "Nothing was changed: that is a title or another clip without a file, which cannot be zoomed this way",
    15: "Nothing was changed: that clip already has a zoom or position that moves while it plays, and "
        "Resolve would not show another one",
    16: "Nothing was changed: could not check whether that clip already has a moving zoom",
}

TITLE_REASONS = {
    **REASONS,
    5: "Nothing was changed: the timeline ends before one of those titles would start",
    9: "Resolve did not add the titles as expected, so they were taken out again. Check the timeline before trying again",
    13: "Nothing was changed: one of those titles would last less than one frame",
}

UNDO_REASONS = {
    **REASONS,
    5: "Nothing was undone: another timeline is open than the one with the last edit",
    6: "Nothing was undone: Resolve no longer remembers the last edit, such as after a restart",
    9: "Resolve did not take the edit back as expected. Check the timeline, and Edit > History in Resolve, before "
       "trying again",
    11: CHANGED,
}

# What Resolve calls the settings a zoom changes, in an exported timeline.
MOVES = {"transformationZoomX", "transformationZoomY", "transformationPan", "transformationTilt"}

MOST_CUTS = 60  # In one edit. Claude waits for the answer, so it cannot take minutes.
MOST_TITLES = 40  # In one edit.
HEIGHTS = {"top": 0.8, "center": 0.5, "bottom": 0.2}  # Of the text, from the frame's bottom. More lines grow inward.
MOST_WIDTH = 0.94  # Of the frame, for a line of a title.
MIDDLES = ("middle", "earlier middle", "later middle")

comtypes.client.GetModule("UIAutomationCore.dll")
from comtypes.gen import UIAutomationClient as uia  # noqa: E402

user32 = ctypes.WinDLL("user32")
user32.GetForegroundWindow.restype = wintypes.HWND
gdi32 = ctypes.WinDLL("gdi32")
gdi32.CreateCompatibleDC.restype, gdi32.CreateFontW.restype = wintypes.HDC, wintypes.HFONT
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
gdi32.GetTextExtentPoint32W.argtypes = [wintypes.HDC, wintypes.LPCWSTR, ctypes.c_int, ctypes.POINTER(wintypes.SIZE)]
gdi32.DeleteDC.argtypes, gdi32.DeleteObject.argtypes = [wintypes.HDC], [wintypes.HGDIOBJ]
one_at_a_time = threading.RLock()

# The edits that can still be undone, oldest first: what the script keeps each one's timeline under,
# what it was, Resolve's undo history right after it, and how many steps it added there, if known.
done_edits: list[tuple[str, str, list[str], int | None]] = []


class Resolve:
    """Resolve's main window, seen through Windows accessibility."""

    def __init__(self) -> None:
        self.api = comtypes.client.CreateObject(uia.CUIAutomation, interface=uia.IUIAutomation)
        wanted = self.where(uia.UIA_ClassNamePropertyId, "UiMainWindowImp")
        # During playback the window can be missing from the list for a moment.
        deadline = time.monotonic() + 3
        while True:
            # FindAll would go on to ask every other window, which can take seconds.
            self.window = self.api.GetRootElement().FindFirst(uia.TreeScope_Children, wanted)
            if self.window:
                break
            if time.monotonic() > deadline:
                raise ValueError("DaVinci Resolve has no project open. Open one, then try again")
            time.sleep(0.1)
        self.handle = self.window.CurrentNativeWindowHandle
        if user32.IsIconic(wintypes.HWND(self.handle)):
            raise ValueError("The Resolve window is minimized. Bring it back, then try again")
        if not self.window.CurrentIsEnabled:
            raise ValueError("Resolve is showing a dialog. Close it, then try again")

    def where(self, property_id: int, value):
        return self.api.CreatePropertyCondition(property_id, value)

    def status(self) -> int | None:
        """The number the script is showing: the In/Out length, in frames."""
        try:
            labels = self.window.FindAll(
                uia.TreeScope_Descendants, self.where(uia.UIA_ClassNamePropertyId, "UiTimeCodeLabel")
            )
            for index in range(labels.Length):
                label = labels.GetElement(index)
                if "widgetEditTimelinePlayer" in label.CurrentAutomationId:
                    hours, minutes, seconds, frames = (int(part) for part in re.split("[:;]", label.CurrentName))
                    return None if hours or minutes or seconds else frames
        except comtypes.COMError:
            pass  # The window is being redrawn, such as while a project opens.
        return None

    def press(self, *path: str) -> None:
        """Press a menu item, such as press("Timeline", "Razor")."""
        with self.opened(*path[:-1]) as menu:
            item = self.find_item(menu, path[-1])
            item.GetCurrentPattern(uia.UIA_InvokePatternId).QueryInterface(uia.IUIAutomationInvokePattern).Invoke()

    def history(self) -> list[str]:
        """The latest steps in Resolve's undo history, newest first. Steps that were undone stay in it."""
        with self.opened("Edit", "History") as menu:
            last = "Open History Window"
            self.find_item(menu, last)  # Waits until the menu is there.
            items = menu.FindAll(
                uia.TreeScope_Descendants, self.where(uia.UIA_ControlTypePropertyId, uia.UIA_MenuItemControlTypeId)
            )
            names = [items.GetElement(index).CurrentName for index in range(items.Length)]
            return [name for name in names if name and name != last]

    @contextlib.contextmanager
    def opened(self, *path: str):
        """Hold a menu open, such as opened("Edit", "History")."""
        previous = user32.GetForegroundWindow()
        item = self.window.FindFirst(
            uia.TreeScope_Children, self.where(uia.UIA_ControlTypePropertyId, uia.UIA_MenuBarControlTypeId)
        )
        opened = []
        try:
            for name in path:
                item = self.find_item(item, name)
                menu = item.GetCurrentPattern(uia.UIA_ExpandCollapsePatternId).QueryInterface(
                    uia.IUIAutomationExpandCollapsePattern
                )
                menu.Expand()
                opened.append(menu)
            yield item
        finally:
            # Pressing an item this way leaves the menu open.
            for menu in reversed(opened):
                try:
                    menu.Collapse()
                except comtypes.COMError:
                    pass
            # Opening a menu brings Resolve to the front. Go back to the user's window.
            if previous and previous != self.handle:
                user32.SetForegroundWindow(wintypes.HWND(previous))

    def find_item(self, parent, name: str):
        condition = self.api.CreateAndCondition(
            self.where(uia.UIA_NamePropertyId, name),
            self.where(uia.UIA_ControlTypePropertyId, uia.UIA_MenuItemControlTypeId),
        )
        deadline = time.monotonic() + 1.5
        while time.monotonic() < deadline:
            item = parent.FindFirst(uia.TreeScope_Descendants, condition)
            if item:
                return item
            time.sleep(0.03)
        raise ValueError(f"Resolve's menu has no '{name}'. If resolve-mcp was just set up, restart Resolve once")


def wait_for(resolve: Resolve, accepted: set[int], seconds: float) -> int | None:
    """Wait until the script shows one of these numbers. None if time runs out."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        status = resolve.status()
        if status in accepted:
            return status
        time.sleep(0.02)
    return None


def wait_until_finished(resolve: Resolve, status: int | None) -> None:
    """Wait for the script to clear its last number and end.

    Resolve ignores a script that is started while another is still running, so
    without this a second edit right after the first would not happen.
    """
    deadline = time.monotonic() + 2
    while status and resolve.status() == status and time.monotonic() < deadline:
        time.sleep(0.02)
    time.sleep(SETTLE_SECONDS)


def cut(seconds: float, track: int = 1) -> str:
    """Cut the open timeline and return the name of its project."""
    if seconds <= 0:
        raise ValueError("The cut must be after the start of the timeline")
    return edit("cut", seconds, track)


def cut_many(times: list[float], track: int = 1) -> str:
    """Cut the open timeline at all of these times, as one edit, and return the project's name.

    Checks every time before the first cut. Cuts that are already there are left as they are.
    """
    if not 1 <= len(times) <= MOST_CUTS:
        raise ValueError(f"Give between 1 and {MOST_CUTS} times to cut at")
    if not all(0 < time < float("inf") for time in times):
        raise ValueError("Every cut must be after the start of the timeline")
    return edit("cuts", 0, track, times=sorted(times), repeats=len(times))


def delete(
    seconds: float | None = None, track: int = 1, close_gap: bool = True, clip: int | str | None = None,
    until: float | None = None,
) -> str:
    """Delete the clip at this time or place, with its sound, and return the project's name.

    With until, delete every clip from the cut at seconds to the cut at until.
    """
    check_place(seconds, clip)
    if until is not None and clip is not None:
        raise ValueError("A stretch needs a time to start at, not the place of a clip")
    if until is not None and until <= seconds:
        raise ValueError("The end of the stretch must be after its start")
    return edit("delete", seconds or 0, track, close_gap, clip, until=until)


def trim(seconds: float, edge: str, remove: float | None = None, track: int = 1, close_gap: bool = True) -> str:
    """Shorten the clip at this time, with its sound, and return the project's name.

    Takes this many seconds off its start or end. Without remove, the clip starts or
    ends at the given time instead.
    """
    if edge not in ("start", "end"):
        raise ValueError('The edge to trim must be "start" or "end"')
    if seconds < 0:
        raise ValueError("The time must be inside the timeline, which starts at 0")
    if remove is not None and remove <= 0:
        raise ValueError("The length to trim off must be above 0 seconds. A trim can only make a clip shorter")
    return edit(f"trim {edge}", seconds, track, close_gap, remove=remove)


def zoom(
    closer: float | None, seconds: float | None = None, track: int = 1, clip: int | str | None = None,
) -> str:
    """Show the clip at this time or place this many times closer, and return the project's name.

    With None, set the clip back to how it looked before the first zoom.
    """
    if closer is not None and not 0.1 <= closer <= 10:
        raise ValueError("The zoom must be between 0.1 and 10 times. Above 1 goes closer, below 1 goes wider")
    check_place(seconds, clip)
    with tempfile.TemporaryDirectory(prefix="resolve-mcp ") as folder:
        return edit(
            "zoom back" if closer is None else "zoom", seconds or 0, track, clip=clip, closer=closer, folder=Path(folder)
        )


def titles(
    words: list[tuple[str, float, float | None]], place: str = "center", size: float = 0.1, color: str = "#FFFFFF",
) -> tuple[str, int | None]:
    """Add titles over everything in the open timeline, as one edit. Returns the project's name and their track.

    Each is a text, when it starts and how long it stays, in seconds. Without a length it stays
    until the next one, or 2 seconds if it is the last.
    """
    if not 1 <= len(words) <= MOST_TITLES:
        raise ValueError(f"Give between 1 and {MOST_TITLES} titles")
    if place not in HEIGHTS:
        raise ValueError('Titles can go at the "top", "center" or "bottom"')
    if not 0.01 <= size <= 1:
        raise ValueError("The size must be between 0.01 and 1. 0.1 suits a caption")
    if not re.fullmatch("#[0-9a-fA-F]{6}", color):
        raise ValueError("Give the color written like #1E9A3C")
    words = sorted(words, key=lambda word: word[1])
    parts = []
    for index, (text, start, length) in enumerate(words):
        following = words[index + 1][1] if index + 1 < len(words) else None
        end = start + length if length is not None else following if following is not None else start + 2
        if not text.strip():
            raise ValueError("A title needs some text")
        if not 0 <= start < end < float("inf"):
            raise ValueError(f'"{text}" must start at 0 seconds or later and stay for a while')
        if following is not None and end > following + 0.0005:
            raise ValueError(f'"{text}" would still be there when "{words[index + 1][0]}" starts. Make it shorter')
        lines = wrap(text, size)
        parts.append(f"{{{json.dumps(lines, ensure_ascii=False)}, {float(start)!r}, {float(end)!r}, {fit(lines, size)!r}}}")
    red, green, blue = (int(color[at:at + 2], 16) / 255 for at in (1, 3, 5))
    look = f"height = {HEIGHTS[place]}, color = {{{red:.4f}, {green:.4f}, {blue:.4f}}}"
    with tempfile.TemporaryDirectory(prefix="resolve-mcp ") as folder:
        project = edit("titles", 0, 1, folder=Path(folder), titles=f"{{{look}, {', '.join(parts)}}}", patience=STEP_SECONDS + 3 * len(parts),
                       repeats=len(parts))
        return project, next((int(file.stem) for file in Path(folder).glob("*.otio")), None)


def undo() -> tuple[str, str]:
    """Take back the last edit made here. Returns the project's name and what the edit was.

    Can be repeated for the edits before it. Refuses if anything else was changed since.
    """
    with one_at_a_time:
        if not done_edits:
            raise ValueError("There is no edit to undo. Only edits made since this server started can be undone here")
        key, action, history, steps = done_edits[-1]
        if Resolve().history() != history:
            raise ValueError(CHANGED)
        project = run_script(
            TEMPLATE.read_text(encoding="utf-8"), script_values("undo", KEY=f'"{key}"'), reasons=UNDO_REASONS,
            button=("Edit", "Undo"), most_presses=steps,
        )
        done_edits.pop()
        if done_edits:
            # The undone steps stay in the list, so it is not what it was after the edit before.
            key, earlier, _, steps = done_edits.pop()
            remember(key, earlier, steps=steps)
        return project, action


def remember(key: str, action: str, before: list[str] | None = None, steps: int | None = None) -> None:
    """Keep an edit for undo. The edit itself is done, so a problem here only means it cannot be undone.

    before is the undo history from before the edit, if its number of steps is to be found.
    """
    try:
        after = Resolve().history()
        done_edits.append((key, action, after, steps_between(before, after) if before else steps))
    except (ValueError, comtypes.COMError):
        done_edits.clear()


def steps_between(before: list[str], after: list[str]) -> int | None:
    """How many steps a small edit added to the undo history, or None if its latest steps do not show that for sure."""
    # Fewer than 5 steps, or steps that all have the same name, can match by chance.
    fits = [
        count for count in range(1, len(after) - 4)
        if after[count:] == before[:len(after) - count] and len(set(after[count:])) > 1
    ]
    return fits[0] if len(fits) == 1 else None


def forget_if_changed() -> list[str] | None:
    """Before a new edit, drop the earlier ones if something else was changed after them. Returns the undo history."""
    history = None
    try:
        history = Resolve().history()
    except (ValueError, comtypes.COMError):
        pass  # A new project has none. If Resolve is not ready, the edit itself says so.
    if done_edits and history != done_edits[-1][2]:
        done_edits.clear()
    return history


def wrap(text: str, size: float) -> str:
    """Break lines that would run past the sides of the frame. A single long word is left whole."""
    width = max(1, int(2 / size))
    lines = [textwrap.wrap(line, width, break_long_words=False, break_on_hyphens=False) for line in text.strip().splitlines()]
    return "\n".join("\n".join(line) for line in lines)


def fit(text: str, size: float) -> float:
    """This size, or the largest one at which the longest line of the text fits in the frame."""
    font = gdi32.CreateFontW(-1000, 0, 0, 0, 700, 0, 0, 0, 1, 0, 0, 0, 0, "Arial")  # 700 is bold.
    screen = gdi32.CreateCompatibleDC(None)
    try:
        gdi32.SelectObject(screen, font)
        widest, extent = 1, wintypes.SIZE()
        for line in text.splitlines():
            units = len(line.encode("utf-16-le")) // 2  # An emoji counts as two.
            gdi32.GetTextExtentPoint32W(screen, line, units, ctypes.byref(extent))
            widest = max(widest, extent.cx)
    finally:
        gdi32.DeleteDC(screen)
        gdi32.DeleteObject(font)
    # At size 1, Text+ makes a line this wide 0.72 times the frame's width. Measured in exported frames.
    return min(float(size), round(MOST_WIDTH / (0.72 * widest / 1000), 4))


def answer_moves(folder: Path) -> None:
    """Tell the zoom script whether its clip can be zoomed, from the timeline it exported here."""
    try:
        answer = "stop" if clip_moves(next(folder.glob("*.otio"))) else "go"
    except (OSError, ValueError, LookupError, StopIteration):  # Not a file as expected.
        answer = "unknown"
    (folder / answer).touch()


def clip_moves(file: Path) -> bool:
    """Whether the zoom or position of one clip has keyframes. The file's name says which clip."""
    track, place, count = (int(number) for number in file.stem.split())
    tracks = json.loads(file.read_text(encoding="utf-8"))["tracks"]["children"]
    items = [item for item in tracks if item["kind"] == "Video"][track - 1]["children"]
    clips = [item for item in items if not item["OTIO_SCHEMA"].startswith(("Gap.", "Transition."))]
    if len(clips) != count:
        raise ValueError("The exported timeline has other clips than the open one")
    for effect in clips[place - 1].get("effects") or []:
        for parameter in effect["metadata"].get("Resolve_OTIO", {}).get("Parameters", []):
            if parameter["Parameter ID"] in MOVES and parameter.get("Key Frames"):
                return True
    return False


def check_place(seconds: float | None, clip: int | str | None) -> None:
    """Refuse a clip that is not named by exactly one time or place."""
    if (seconds is None) == (clip is None):
        raise ValueError("Give either a time or the place of the clip, not both")
    if clip is None and not 0 <= seconds < float("inf"):
        raise ValueError("The time must be inside the timeline, which starts at 0")
    if clip is not None and clip not in MIDDLES and (type(clip) is not int or clip == 0):
        raise ValueError("The clip must be a number, such as 1 for the first or -1 for the last, or \"middle\"")


def edit(
    action: str, seconds: float, track: int, close_gap: bool = False, clip: int | str | None = None,
    remove: float | None = None, until: float | None = None, times: list[float] | None = None,
    closer: float | None = None, folder: Path | None = None, titles: str | None = None, patience: float = STEP_SECONDS, repeats: int = 1,
) -> str:
    """Run one edit in Resolve and return the name of its project. repeats is how many cuts or titles it makes."""
    if track < 1:
        raise ValueError("Video tracks are numbered from 1")
    key = f"resolve_mcp_{uuid.uuid4().hex}"
    values = script_values(
        action, KEY=f'"{key}"', SECONDS=repr(float(seconds)), TRACK=str(int(track)),
        CLOSE_GAP="true" if close_gap else "false",
        CLIP="nil" if clip is None else f'"{clip}"' if clip in MIDDLES else str(clip),
        UNTIL="nil" if until is None else repr(float(until)),
        REMOVE="nil" if remove is None else repr(float(remove)),
        TIMES="nil" if times is None else "{" + ", ".join(repr(float(time)) for time in times) + "}",
        CLOSER="nil" if closer is None else repr(float(closer)),
        FOLDER="nil" if folder is None else json.dumps(folder.as_posix(), ensure_ascii=False),
        TITLES=titles or "nil",
    )
    try:
        reasons = ZOOM_REASONS if action.startswith("zoom") else TITLE_REASONS if titles else REASONS
        with one_at_a_time:
            before = forget_if_changed()
            project = run_script(
                TEMPLATE.read_text(encoding="utf-8"), values, reasons=reasons, folder=folder, patience=patience
            )
            remember(key, action, before if repeats <= 5 else None)  # More could fill the list.
            return project
    except ValueError as error:
        when = f"{seconds:g} seconds" if times is None else "one or more of those times"
        if times and str(error) == REASONS[6]:  # Only refused if there is nothing left to cut.
            when = "each of those times"
        raise ValueError(str(error).format(when=when, track=track)) from error


def script_values(action: str, **given: str) -> dict[str, str]:
    """Every value edit.lua needs, in Lua. TITLES is last, because the text in it can be anything."""
    values = dict.fromkeys(("KEY", "CLIP", "UNTIL", "REMOVE", "TIMES", "CLOSER", "FOLDER", "TITLES"), "nil")
    return {"ACTION": f'"{action}"', "SECONDS": "0.0", "TRACK": "1", "CLOSE_GAP": "false", **values, **given}


def run_script(
    script: str, values: dict[str, str], finish_seconds: float | None = None, reasons: dict[int, str] = REASONS,
    folder: Path | None = None, patience: float = STEP_SECONDS, button: tuple[str, ...] = ("Timeline", "Razor"),
    most_presses: int | None = None,
) -> str:
    """Run a script in Resolve with these values filled in, and return the open project's name.

    With finish_seconds, wait that long for the end alone. Such a script may open
    another project, so it cannot always show that it started. With a folder, a script that is
    ready waits for answer_moves, not for the button to be pressed. patience is how many seconds its first step may take.
    The button is never pressed more than most_presses times, even if the script asks for it.
    """
    for name, value in values.items():
        script = script.replace(f"--[[{name}]]", value)
    with one_at_a_time:
        resolve = Resolve()
        SCRIPT.parent.mkdir(parents=True, exist_ok=True)
        SCRIPT.write_text(script, encoding="utf-8")
        try:
            # The script does not get going while the timeline is playing.
            resolve.press("Playback", "Stop")
            resolve.press("Workspace", "Scripts", SCRIPT.stem)
            if finish_seconds:
                status = wait_for(resolve, {DONE, *REASONS}, finish_seconds)
            elif not wait_for(resolve, {RUNNING}, 3):
                raise ValueError("The edit script did not start, so nothing was changed. Is a timeline open?")
        finally:
            # Clicking the menu item by hand should not repeat the last edit.
            SCRIPT.write_text(IDLE, encoding="utf-8")
        if not finish_seconds:
            status = wait_for(resolve, {READY, STEP, DONE, *REASONS}, patience)
        presses = 0
        while status in REQUESTS:  # Once for each cut, or each step to undo.
            if presses == most_presses:
                status = wait_for(resolve, {DONE, *REASONS}, STEP_SECONDS)
                break
            presses += 1
            if folder:
                answer_moves(folder)
            else:
                resolve.press(*button)
            status = wait_for(resolve, {*REQUESTS, DONE, *REASONS} - {status}, STEP_SECONDS)
        wait_until_finished(resolve, status)
        if status != DONE:
            raise ValueError(
                reasons.get(status, "Resolve did not confirm the edit. Check the timeline before trying again")
            )
        # Only a script that opens another project needs a new look. The edit is done, even if the window was just minimized.
        window = (Resolve() if finish_seconds else resolve).window
        return window.CurrentName.removeprefix("DaVinci Resolve - ")
