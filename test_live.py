"""Check the live-cut code against a fake Resolve. Never touches the real one.

test_server.py runs this. To run only these: .venv\\Scripts\\python test_live.py
"""

import json
import re
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import live

MENU_SCRIPT = ("Workspace", "Scripts", live.SCRIPT.stem)
RAZOR = ("Timeline", "Razor")
STOP = ("Playback", "Stop")
UNDO = ("Edit", "Undo")


class FakeClock:
    """Stands in for the time module, so running out of time takes no time."""

    def __init__(self) -> None:
        self.now = 0.0

    def monotonic(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


class FakeResolve:
    """Shows the next numbers each time a menu item is pressed."""

    def __init__(self, after_script: list, after_razor: list, fail_on: tuple | None = None) -> None:
        self.replies = {STOP: [None], MENU_SCRIPT: after_script, RAZOR: after_razor}
        self.fail_on = fail_on
        self.showing = [None]
        self.pressed = []
        self.script_when_run = None
        self.steps = ["Rename Clip"]
        self.window = SimpleNamespace(CurrentName="DaVinci Resolve - My Project")

    def press(self, *path: str) -> None:
        self.pressed.append(path)
        if path == MENU_SCRIPT:
            self.script_when_run = live.SCRIPT.read_text(encoding="utf-8")
        if path == self.fail_on:
            raise ValueError("Resolve's menu has no such item")
        self.showing = list(self.replies[path])

    def history(self) -> list[str]:
        return list(self.steps)

    def status(self) -> int | None:
        return self.showing.pop(0) if len(self.showing) > 1 else self.showing[0]


def run_edit(fake: FakeResolve, edit) -> tuple[str | None, str | None]:
    """Run a live edit on the fake. Returns the project name and the error, one of them None."""
    with tempfile.TemporaryDirectory() as folder:
        script = Path(folder) / "Utility" / live.SCRIPT.name
        with (
            patch.object(live, "SCRIPT", script),
            patch.object(live, "Resolve", lambda: fake),
            patch.object(live, "time", FakeClock()),
        ):
            try:
                result = edit(), None
            except ValueError as error:
                result = None, str(error)
            assert script.read_text(encoding="utf-8") == live.IDLE, "the script was not reset"
            assert not live.one_at_a_time._is_owned(), "the next cut would wait forever"
            return result


def run_cut(fake: FakeResolve) -> tuple[str | None, str | None]:
    return run_edit(fake, lambda: live.cut(2.5, 3))


def check_good_cut() -> None:
    # None and 90 are what the label shows before the script starts.
    fake = FakeResolve([None, 90, live.RUNNING, live.RUNNING, live.READY], [live.READY, live.DONE])
    assert run_cut(fake) == ("My Project", None)
    assert fake.pressed == [STOP, MENU_SCRIPT, RAZOR], fake.pressed
    assert 'CLOSE_GAP = "cut", 2.5, 3, false\n' in fake.script_when_run


def check_delete() -> None:
    for close_gap, word in [(True, "true"), (False, "false")]:
        fake = FakeResolve([None, live.RUNNING, live.DONE], [])
        assert run_edit(fake, lambda: live.delete(0, 2, close_gap)) == ("My Project", None)
        assert fake.pressed == [STOP, MENU_SCRIPT], "a delete must not press Razor"
        assert f'CLOSE_GAP = "delete", 0.0, 2, {word}\n' in fake.script_when_run
    for clip, written in [(3, "3"), (-1, "-1"), ("later middle", '"later middle"'), (None, "nil")]:
        fake = FakeResolve([None, live.RUNNING, live.DONE], [])
        run_edit(fake, lambda: live.delete(0 if clip is None else None, clip=clip))
        assert f"local CLIP = {written}\n" in fake.script_when_run
    fake = FakeResolve([None, live.RUNNING, live.DONE], [])
    run_edit(fake, lambda: live.delete(5, until=10))
    assert "local UNTIL = 10.0\n" in fake.script_when_run
    for more in ({"seconds": 5, "until": 5}, {"clip": 1, "until": 5}, {}, {"seconds": 1, "clip": 1}, {"clip": 0}, {"clip": "os.exit()"}, {"clip": True}):
        with patch.object(live, "Resolve", side_effect=AssertionError("reached Resolve")):
            try:
                live.delete(**more)
            except ValueError:
                pass
            else:
                raise AssertionError(f"Expected a refusal: {more}")
    for seconds, track, reason in [(-1, 1, "inside the timeline"), (1, 0, "numbered from 1")]:
        with patch.object(live, "Resolve", side_effect=AssertionError("reached Resolve")):
            try:
                live.delete(seconds, track)
            except ValueError as error:
                assert reason in str(error), error
            else:
                raise AssertionError(f"Expected a refusal: {reason}")


def check_trim() -> None:
    for edge, remove, close_gap, values in [
        ("start", 1.5, True, '"trim start", 7.0, 2, true'), ("end", None, False, '"trim end", 7.0, 2, false'),
    ]:
        fake = FakeResolve([None, live.RUNNING, live.READY], [live.READY, live.DONE])
        assert run_edit(fake, lambda: live.trim(7, edge, remove, 2, close_gap)) == ("My Project", None)
        assert fake.pressed == [STOP, MENU_SCRIPT, RAZOR], fake.pressed
        assert f"CLOSE_GAP = {values}\n" in fake.script_when_run
        assert f"REMOVE = {'nil' if remove is None else remove}\n" in fake.script_when_run
    for arguments, reason in [
        ((-1, "end"), "inside the timeline"), ((1, "middle"), '"start" or "end"'),
        ((1, "end", 0), "above 0"), ((1, "end", 1, 0), "numbered from 1"),
    ]:
        with patch.object(live, "Resolve", side_effect=AssertionError("reached Resolve")):
            try:
                live.trim(*arguments)
            except ValueError as error:
                assert reason in str(error), error
            else:
                raise AssertionError(f"Expected a refusal: {reason}")


def check_cut_many() -> None:
    fake = FakeResolve([None, live.RUNNING, live.READY], [])
    answers = iter([[live.READY, live.READY_AGAIN], [live.READY_AGAIN, live.READY], [live.READY, live.DONE]])
    press = fake.press

    def press_and_answer(*path: str) -> None:
        if path == RAZOR:
            fake.replies[RAZOR] = next(answers)
        press(*path)

    fake.press = press_and_answer
    assert run_edit(fake, lambda: live.cut_many([4, 1.5, 2])) == ("My Project", None)
    assert fake.pressed == [STOP, MENU_SCRIPT, RAZOR, RAZOR, RAZOR], fake.pressed
    assert "local TIMES = {1.5, 2.0, 4.0}\n" in fake.script_when_run
    for status, expected in [(5, "no clip at one or more of those"), (6, "a cut at each of those"), (22, "one at a time")]:
        fake = FakeResolve([live.RUNNING, status], [])
        assert expected in run_edit(fake, lambda: live.cut_many([1, 2]))[1]
    for times in ([], [0, 1], [float("nan")], [float("inf")], [1] * 61):
        with patch.object(live, "Resolve", side_effect=AssertionError("reached Resolve")):
            try:
                live.cut_many(times)
            except ValueError:
                pass
            else:
                raise AssertionError(f"Expected a refusal: {times}")


def check_zoom() -> None:
    for closer, clip, action, number in [(1.5, None, "zoom", "1.5"), (None, -1, "zoom back", "nil")]:
        fake = FakeResolve([None, live.RUNNING, live.READY, live.DONE], [])
        assert run_edit(fake, lambda: live.zoom(closer, 7 if clip is None else None, 2, clip)) == ("My Project", None)
        assert fake.pressed == [STOP, MENU_SCRIPT], "a zoom must not press Razor"
        assert f'"{action}", {7.0 if clip is None else 0.0}, 2, false\n' in fake.script_when_run
        assert f"local CLOSER = {number}\n" in fake.script_when_run
    # These numbers mean something else for the other edits.
    for status, expected in {6: "nothing to set back", 13: "closer than", 14: "a title", 15: "moves while", 16: "could not check", 7: "is locked"}.items():
        fake = FakeResolve([live.RUNNING, status], [])
        assert expected in run_edit(fake, lambda: live.zoom(2, 1))[1]
    nan = float("nan")
    for arguments in [(0, 1), (-1, 1), (11, 1), (nan, 1), (2,), (2, -1), (2, nan), (2, 1, 0), (2, 1, 1, 1), (2, None, 1, 0)]:
        with patch.object(live, "Resolve", side_effect=AssertionError("reached Resolve")):
            try:
                live.zoom(*arguments)
            except ValueError:
                pass
            else:
                raise AssertionError(f"Expected a refusal: {arguments}")


def check_titles() -> None:
    fake = FakeResolve([None, live.RUNNING, live.DONE], [])
    press = fake.press

    def press_and_name_track(*path: str) -> None:
        press(*path)
        if path == MENU_SCRIPT:
            folder = re.search(r'local FOLDER = "(.+)"', fake.script_when_run)[1]
            (Path(folder) / "3.otio").touch()

    fake.press = press_and_name_track
    # Out of order, with quotes, a placeholder of the script and a brace in the text.
    words = [('"{hi}" --[[CLIP]]', 4, 1.5), ("ONE", 1, None), ("a rather long line of words", 2, None), ("LAST", 6, None)]
    assert run_edit(fake, lambda: live.titles(words, "bottom", 0.1, "#FF0080")) == (("My Project", 3), None)
    assert fake.pressed == [STOP, MENU_SCRIPT], "titles must not press Razor"
    assert (
        'local TITLES = {height = 0.2, color = {1.0000, 0.0000, 0.5020}, {"ONE", 1.0, 2.0, 0.1}, '
        '{"a rather long line\\nof words", 2.0, 4.0, 0.1}, {"\\"{hi}\\" --[[CLIP]]", 4.0, 5.5, 0.1}, {"LAST", 6.0, 8.0, 0.1}}\n'
    ) in fake.script_when_run, fake.script_when_run
    # Only what would run off the frame gets smaller, and one long line is enough for that.
    assert live.fit("GO", 0.3) == live.fit("GO\nNOW", 0.3) == 0.3
    assert 0.1 < live.fit("UNSTOPPABLE", 0.3) == live.fit("GO\nUNSTOPPABLE", 0.3) < 0.2
    for status, expected in {5: "ends before", 13: "less than one frame", 9: "taken out again", 8: "drop-frame"}.items():
        fake = FakeResolve([live.RUNNING, status], [])
        assert expected in run_edit(fake, lambda: live.titles([("A", 1, 1)]))[1]
    good, nan = [("A", 1, 1)], float("nan")
    for arguments, reason in [
        (([],), "between 1 and 40"), ((good * 41,), "between 1 and 40"), ((good, "left"), '"top"'), ((good, "top", 0), "size"),
        ((good, "top", nan), "size"), ((good, "top", 0.1, "red"), "color"), (([(" ", 1, 1)],), "some text"),
        (([("A", -1, 1)],), "0 seconds or later"), (([("A", 1, 0)],), "stay for a while"), (([("A", nan, 1)],), "stay for a while"),
        (([("A", 1, 2), ("B", 2, 1)],), "still be there"), (([("A", 1, None), ("B", 1, 1)],), "stay for a while"),
    ]:
        with patch.object(live, "Resolve", side_effect=AssertionError("reached Resolve")):
            try:
                live.titles(*arguments)
            except ValueError as error:
                assert reason in str(error), error
            else:
                raise AssertionError(f"Expected a refusal: {arguments}")


def check_undo() -> None:
    """Which edit is taken back, and when none may be."""
    live.done_edits.clear()
    with patch.object(live, "Resolve", side_effect=AssertionError("reached Resolve")):
        try:
            live.undo()
        except ValueError as error:
            assert "no edit to undo" in str(error), error
        else:
            raise AssertionError("Expected a refusal")

    def do(edit, step: str) -> str:
        fake = FakeResolve([live.RUNNING, live.DONE], [])
        fake.steps = steps
        fake.press = lambda *path, press=fake.press: (press(*path), path == MENU_SCRIPT and steps.insert(0, step))
        assert run_edit(fake, edit)[1] is None
        return re.search(r'local KEY = ("resolve_mcp_\w+")\n', fake.script_when_run)[1]

    def take_back(numbers: list) -> tuple:
        fake = FakeResolve([None, live.RUNNING, numbers[0]], [])
        fake.steps = steps
        answers = iter(zip(numbers, numbers[1:]))
        press = fake.press

        def press_and_answer(*path: str) -> None:
            if path == UNDO:
                fake.replies[UNDO] = list(next(answers))
            press(*path)

        fake.press = press_and_answer
        return *run_edit(fake, live.undo), fake

    steps = ["Rename Clip", "Add Video Track", "Add Audio Track", "Append clip", "Rename Clip"]
    first, second = do(lambda: live.cut(2), "Cut"), do(lambda: live.delete(3), "Delete")
    assert first != second
    live.done_edits[-1] = (*live.done_edits[-1][:3], 3)
    done, error, fake = take_back([live.STEP, live.STEP_AGAIN, live.STEP, live.DONE])
    assert (done, error) == (("My Project", "delete"), None)
    assert fake.pressed == [STOP, MENU_SCRIPT, UNDO, UNDO, UNDO], fake.pressed
    assert f"local KEY = {second}\n" in fake.script_when_run and 'local ACTION, SECONDS, TRACK, CLOSE_GAP = "undo"' in fake.script_when_run

    # A step by hand since then: nothing is started, also if the edit before it is asked for.
    steps.insert(0, "Update Effect Param")
    with patch.object(live, "Resolve", lambda: fake):
        fake.pressed.clear()
        try:
            live.undo()
        except ValueError as error:
            assert "changed in another way" in str(error), error
        else:
            raise AssertionError("Expected a refusal")
        assert not fake.pressed
    steps.pop(0)
    # The script asks for more than the one step this cut added, so the user's own step before it would go.
    first_edit = live.done_edits[-1]
    done, error, fake = take_back([live.STEP, live.STEP_AGAIN, 9])
    assert error and fake.pressed.count(UNDO) == 1, (error, fake.pressed)
    assert live.done_edits == [first_edit]
    for status, expected in {5: "another timeline", 6: "no longer remembers", 9: "did not take the edit back", 11: "changed in another way"}.items():
        assert expected in take_back([status])[1]
    done, error, fake = take_back([live.STEP, live.DONE])
    assert done == ("My Project", "cut") and f"local KEY = {first}\n" in fake.script_when_run
    assert not live.done_edits

    # A change by hand between two edits: only the later one can be undone.
    do(lambda: live.cut(2), "Cut")
    steps.insert(0, "Rename Clip")
    do(lambda: live.zoom(2, 1), "Zoom")
    assert [action for _, action, *_ in live.done_edits] == ["zoom"]
    # A refused edit is not one to undo.
    fake = FakeResolve([live.RUNNING, 5], [])
    fake.steps = steps
    assert run_cut(fake)[1]
    assert [action for _, action, *_ in live.done_edits] == ["zoom"]
    for before, after, steps in [
        (list("BACDE"), list("XBACDE"), 1), (list("BACDE"), list("BXBACDE"), 2), (["A"] * 20, ["A"] * 20, None),
        (list("ABCDE") * 4, list("ABCDE") * 4, None),
        (["A"] + ["B"] * 19, ["A"] * 20, None),  # One cut, then 22 at once. It is not 19.
        ([str(i) for i in range(20)], ["x"] * 3 + [str(i) for i in range(17)], 3), (["A"] * 20, ["x"] * 20, None),
    ]:
        assert live.steps_between(before, after) == steps, (before, after)
    live.done_edits.clear()


def check_moving_clips_are_found() -> None:
    """Every answer to the zoom script, from exported timelines."""
    def clip(**keys: dict) -> dict:
        parameters = [{"Parameter ID": name, "Key Frames": found} for name, found in keys.items()]
        return {"OTIO_SCHEMA": "Clip.2", "effects": [{"metadata": {"Resolve_OTIO": {"Parameters": parameters}}}, {"metadata": {}}]}

    gap, plain = {"OTIO_SCHEMA": "Gap.1"}, {"OTIO_SCHEMA": "Clip.2", "effects": None}
    moving = {"0": {"Value": 1}}
    track = [gap, plain, {"OTIO_SCHEMA": "Transition.1"}, clip(transformationZoomX=moving), clip(transformationZoomX={}),
             clip(dynamicZoomScale=moving), clip(transformationPan=moving)]
    sound = {"kind": "Audio", "children": [plain]}
    timeline = json.dumps({"tracks": {"children": [{"kind": "Video", "children": [plain]}, sound, {"kind": "Video", "children": track}]}})
    for name, text, answer in [
        ("2 1 5", timeline, "go"), ("2 2 5", timeline, "stop"), ("2 3 5", timeline, "go"), ("2 4 5", timeline, "go"),
        ("2 5 5", timeline, "stop"), ("1 1 1", timeline, "go"), ("2 1 4", timeline, "unknown"),
        ("3 1 1", timeline, "unknown"), ("1 1 1", "not a timeline", "unknown"), (None, "", "unknown"),
    ]:
        with tempfile.TemporaryDirectory() as folder:
            if name:
                (Path(folder) / f"{name}.otio").write_text(text, encoding="utf-8")
            live.answer_moves(Path(folder))
            answers = [file.name for file in Path(folder).iterdir() if file.suffix != ".otio"]
            assert answers == [answer], (name, answers)


def check_waits_for_the_script_to_end() -> None:
    """Resolve ignores a script started while the last one is still running."""
    for number in (live.DONE, 5):
        fake = FakeResolve([live.RUNNING, number, number, number, None], [])
        run_edit(fake, lambda: live.delete(1))
        assert fake.showing == [None], "returned while the script was still running"


def check_waits_for_a_big_project() -> None:
    """Reading hundreds of clips takes the script seconds. That is no reason to give up on it."""
    slow = [live.RUNNING] * 500  # Ten seconds of looks.
    fake = FakeResolve([*slow, live.READY], [live.READY, *[None] * 500, live.DONE])
    assert run_cut(fake) == ("My Project", None)


def check_refusals() -> None:
    words = {
        5: "video track 3 has no clip at 2.5 seconds",
        6: "video track 3 already has a cut at 2.5 seconds",
        7: "is locked",
        8: "drop-frame",
        9: "did not make the edit",
        10: "if the gap is left open",
        11: "video track 3 has too few clips",
        12: "the earlier or the later one",
        15: "a cut at both of its ends",
        16: "shorter than one frame",
        17: "an empty space in that stretch",
        13: "all of the clip on video track 3",
        14: "sound does not start or end together",
        18: "already has a timeline with that name",
        19: "a project with that name already exists",
        20: "could not import the edit",
        22: "one at a time",
    }
    assert words.keys() == live.REASONS.keys(), "a status code has no test"
    for status, expected in words.items():
        fake = FakeResolve([live.RUNNING, status], [])
        project, error = run_cut(fake)
        assert project is None and expected in error, (status, error)
        assert fake.pressed == [STOP, MENU_SCRIPT], "pressed Razor after the script refused"

    # The script can also fail after Razor was pressed.
    fake = FakeResolve([live.RUNNING, live.READY], [live.READY, 9])
    assert "did not make the edit" in run_cut(fake)[1]


def check_silence() -> None:
    """The script stops answering, or a menu item is missing."""
    for fake, expected, pressed in [
        (FakeResolve([None], []), "did not start", [STOP, MENU_SCRIPT]),
        (FakeResolve([live.RUNNING], []), "did not confirm", [STOP, MENU_SCRIPT]),
        (FakeResolve([live.RUNNING, live.READY], [live.READY]), "did not confirm", [STOP, MENU_SCRIPT, RAZOR]),
        (FakeResolve([], [], fail_on=MENU_SCRIPT), "no such item", [STOP, MENU_SCRIPT]),
        (FakeResolve([live.RUNNING, live.READY], [], fail_on=RAZOR), "no such item", [STOP, MENU_SCRIPT, RAZOR]),
    ]:
        project, error = run_cut(fake)
        assert project is None and expected in error, (expected, error)
        assert fake.pressed == pressed, (expected, fake.pressed)


def check_reading_the_label() -> None:
    """Resolve.status picks the right label and reads only very short ranges."""
    def shown(*labels: tuple[str, str]) -> int | None:
        found = [SimpleNamespace(CurrentAutomationId=place, CurrentName=text) for place, text in labels]
        resolve = object.__new__(live.Resolve)  # Skips looking for the real window.
        resolve.api = SimpleNamespace(CreatePropertyCondition=lambda *_: None)
        resolve.window = SimpleNamespace(
            FindAll=lambda *_: SimpleNamespace(Length=len(found), GetElement=found.__getitem__)
        )
        return resolve.status()

    player = "x.widgetEditTimelinePlayer.y"
    assert shown((player, "00:00:00:04")) == 4
    assert shown((player, "00:00:00;04")) == 4
    assert shown((player, "00:00:01:04")) is None
    assert shown(("other", "00:00:00:03"), (player, "00:00:00:05")) == 5
    assert shown(("other", "00:00:00:03")) is None
    assert shown() is None


def check_numbers_match_lua() -> None:
    lua = live.TEMPLATE.read_text(encoding="utf-8")
    codes = {}
    for names, numbers in re.findall(r"local ([A-Z_]+(?:, [A-Z_]+)+) = (\d[\d, ]*)\n", lua):
        codes.update(zip(names.split(", "), map(int, numbers.split(", ")), strict=True))
    assert codes == {
        "RUNNING": live.RUNNING, "READY": live.READY, "DONE": live.DONE,
        "NO_CLIP": 5, "ALREADY_CUT": 6, "LOCKED": 7, "DROP_FRAME": 8, "FAILED": 9, "OVERLAP": 10,
        "TOO_FEW": 11, "TWO_MIDDLES": 12, "NOT_AT_CUTS": 15, "REVERSED": 16, "HOLE_INSIDE": 17, "BAD_TRIM": 13, "UNEVEN": 14,
        "READY_AGAIN": live.READY_AGAIN, "SHARED_TRACK": 22,
        "NOT_ZOOMED": 6, "TOO_FAR": 13, "NO_SOURCE": 14, "MOVING": 15, "UNKNOWN": 16,
        "PAST_END": 5, "TOO_SHORT": 13, "OTHER_TIMELINE": 5, "FORGOTTEN": 6, "CHANGED": 11,
        "STEP": live.STEP, "STEP_AGAIN": live.STEP_AGAIN,
    }, codes


def check_all() -> None:
    check_good_cut()
    check_delete()
    check_trim()
    check_cut_many()
    check_zoom()
    check_titles()
    check_undo()
    check_moving_clips_are_found()
    check_waits_for_the_script_to_end()
    check_waits_for_a_big_project()
    check_refusals()
    check_silence()
    check_reading_the_label()
    check_numbers_match_lua()


if __name__ == "__main__":
    check_all()
    print("Live-cut checks passed")
