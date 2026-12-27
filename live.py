"""Edit the timeline that is open in DaVinci Resolve, without the user clicking.

Free Resolve runs Lua scripts only from its own menu. So this writes the edit
into a script there and presses the menu item through Windows accessibility,
the same way a screen reader does. No MCP code in here.
"""

import ctypes
import re
import sys
import threading
import time
from ctypes import wintypes
from pathlib import Path

sys.coinit_flags = 0  # Lets any of the server's threads use accessibility.
import comtypes  # noqa: E402
import comtypes.client  # noqa: E402

TEMPLATE = Path(__file__).with_name("resolve_scripts") / "cut.lua"
SCRIPT = Path(
    r"C:\ProgramData\Blackmagic Design\DaVinci Resolve\Fusion\Scripts\Utility\resolve-mcp edit.lua"
)
IDLE = "-- resolve-mcp writes each edit here just before running it.\n"

# What the script can show. The numbers match those in cut.lua.
RUNNING, READY, DONE = 2, 3, 4
REASONS = {
    5: "Nothing was cut: video track {track} has no clip at {seconds} seconds",
    6: "Nothing was cut: video track {track} already has a cut at {seconds} seconds",
    7: "Nothing was cut: video track {track} is locked",
    8: "Nothing was cut: timelines with drop-frame timecode are not supported yet",
    9: "Resolve did not make the cut. Check the timeline before trying again",
}

comtypes.client.GetModule("UIAutomationCore.dll")
from comtypes.gen import UIAutomationClient as uia  # noqa: E402

user32 = ctypes.WinDLL("user32")
user32.GetForegroundWindow.restype = wintypes.HWND
one_at_a_time = threading.Lock()


class Resolve:
    """Resolve's main window, seen through Windows accessibility."""

    def __init__(self) -> None:
        self.api = comtypes.client.CreateObject(uia.CUIAutomation, interface=uia.IUIAutomation)
        wanted = self.where(uia.UIA_ClassNamePropertyId, "UiMainWindowImp")
        # During playback the window can be missing from the list for a moment.
        deadline = time.monotonic() + 3
        while True:
            windows = self.api.GetRootElement().FindAll(uia.TreeScope_Children, wanted)
            if windows.Length:
                break
            if time.monotonic() > deadline:
                raise ValueError("DaVinci Resolve has no project open. Open one, then try again")
            time.sleep(0.1)
        self.window = windows.GetElement(0)
        self.handle = self.window.CurrentNativeWindowHandle
        if user32.IsIconic(wintypes.HWND(self.handle)):
            raise ValueError("The Resolve window is minimized. Bring it back, then try again")
        if not self.window.CurrentIsEnabled:
            raise ValueError("Resolve is showing a dialog. Close it, then try again")

    def where(self, property_id: int, value):
        return self.api.CreatePropertyCondition(property_id, value)

    def status(self) -> int | None:
        """The number the script is showing: the In/Out length, in frames."""
        labels = self.window.FindAll(
            uia.TreeScope_Descendants, self.where(uia.UIA_ClassNamePropertyId, "UiTimeCodeLabel")
        )
        for index in range(labels.Length):
            label = labels.GetElement(index)
            if "widgetEditTimelinePlayer" in label.CurrentAutomationId:
                hours, minutes, seconds, frames = (int(part) for part in re.split("[:;]", label.CurrentName))
                return None if hours or minutes or seconds else frames
        return None

    def press(self, *path: str) -> None:
        """Press a menu item, such as press("Timeline", "Razor")."""
        previous = user32.GetForegroundWindow()
        item = self.window.FindFirst(
            uia.TreeScope_Children, self.where(uia.UIA_ControlTypePropertyId, uia.UIA_MenuBarControlTypeId)
        )
        opened = []
        try:
            for depth, name in enumerate(path):
                item = self.find_item(item, name)
                if depth < len(path) - 1:
                    menu = item.GetCurrentPattern(uia.UIA_ExpandCollapsePatternId).QueryInterface(
                        uia.IUIAutomationExpandCollapsePattern
                    )
                    menu.Expand()
                    opened.append(menu)
            item.GetCurrentPattern(uia.UIA_InvokePatternId).QueryInterface(uia.IUIAutomationInvokePattern).Invoke()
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


def cut(seconds: float, track: int = 1) -> str:
    """Cut the open timeline and return the name of its project."""
    if seconds <= 0:
        raise ValueError("The cut must be after the start of the timeline")
    if track < 1:
        raise ValueError("Video tracks are numbered from 1")
    with one_at_a_time:
        resolve = Resolve()
        script = TEMPLATE.read_text(encoding="utf-8")
        script = script.replace("--[[SECONDS]]", repr(float(seconds))).replace("--[[TRACK]]", str(int(track)))
        SCRIPT.parent.mkdir(parents=True, exist_ok=True)
        SCRIPT.write_text(script, encoding="utf-8")
        try:
            # The script does not get going while the timeline is playing.
            resolve.press("Playback", "Stop")
            resolve.press("Workspace", "Scripts", SCRIPT.stem)
            if not wait_for(resolve, {RUNNING}, 3):
                raise ValueError("The edit script did not start, so nothing was cut. Is a timeline open?")
        finally:
            # Clicking the menu item by hand should not repeat the last cut.
            SCRIPT.write_text(IDLE, encoding="utf-8")
        status = wait_for(resolve, {READY, *REASONS}, 3)
        if status == READY:
            resolve.press("Timeline", "Razor")
            status = wait_for(resolve, {DONE, *REASONS}, 5)
        if status != DONE:
            reason = REASONS.get(status, "Resolve did not confirm the cut. Check the timeline before trying again")
            raise ValueError(reason.format(seconds=f"{seconds:g}", track=track))
        return resolve.window.CurrentName.removeprefix("DaVinci Resolve - ")
