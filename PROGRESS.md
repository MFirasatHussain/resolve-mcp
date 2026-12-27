# Progress

Newest first. Each run adds: what changed, why it was chosen, how it was tested, what
is not proven, and anything to try by hand.

## 2026-12-27: Edit with a small local model

- **Changed:** new `local_edit.py`. Qwen 3.5 4B, in Ollama, picks the tools and the MCP server makes the edits.
- **Why:** Firasat asked for it, to work without Claude. The 35B model is too big to run beside Resolve here.
- **Tested in the real Resolve:** `live_check.py --local`. Four plain requests made six correct edits, in 2 to 5
  seconds each. "delete the last clip" and "undo that" changed nothing.
- **Tool choice alone:** 22 of 23 trial requests were right. The miss was "undo that", which became
  "delete the clip at 0". `local_edit.py` now stops undo and edits without a time before they reach Resolve.
- **Memory:** 4.6 of 6 GB on the graphics card and 1.7 GB of RAM left, with an 18-second test timeline.
- **Not proven:** a big project open at the same time, spoken input, and requests that need a look at the timeline.

## 2026-12-27: Delete a clip by voice

- **Changed:** new tool `delete_clip`. It removes the clip at a time, with its sound, from the open timeline.
  It closes the gap, or leaves it if asked. `cut.lua` became `edit.lua` and now does both edits.
- **You can say:** "delete the clip at 7 seconds", or "remove the clip at 7 seconds but leave the gap".
- **Why:** first item under Next.
- **Tested in the real Resolve:** both kinds of delete, an overlay and music on other tracks staying whole,
  undo, a locked track and an empty spot being refused. Exported frames showed black in an open gap and
  the next clip in a closed one.
- **Refused on purpose:** closing the gap when the clip's sound runs past its picture. Resolve would
  cut frames off the neighboring clips. Leaving the gap still works.
- **Also fixed:** every live edit is about 2 seconds faster, because finding Resolve's window was slow.
  Edits asked for one right after another now wait for each other. Resolve ignores a script started too early.
- **Good to know:** closing a gap moves later clips but not the music, so later cuts may leave the beat.
  Undo takes one Ctrl+Z, plus two for each other track, for cuts too. The `cut_timeline` description
  used to say just Ctrl+Z.
- **Not proven:** deleting titles, clips with transitions, or subtitles; running while Windows is locked.
  Drop-frame timelines are still refused.

## 2026-12-27: Live tests in the real Resolve, and a new direction

- **Changed:** added `live_check.py`. It cuts a real timeline in the real Resolve, in a throwaway project.
- **Why:** Firasat wants real features proven in Resolve, even when he is away. The roadmap now puts
  voice edits on the open timeline first.
- **Tested:** passed starting from a closed Resolve. The cut was on the exact frame in picture and sound,
  and two bad requests were refused. With a pretend user project open, it stopped and pressed nothing.
- **Not proven:** running while Windows is locked.

## 2026-12-27: Tests for live cuts

- **Changed:** added `test_live.py`, which `test_server.py` now runs first. It runs `live.cut` against a
  fake Resolve, a fake clock and a temporary script file. No tool changed.
- **Why:** first item under Next. Live cuts are the riskiest code and only had a test for a bad time.
- **Covers:** a good cut, the message for every status code, no Razor press after a refusal, Resolve
  going silent, a missing menu item, the script being reset every time, reading the number above
  the timeline, and the numbers in `live.py` matching those in `cut.lua`.
- **Tested:** all checks pass. Broke `live.py` or `cut.lua` in 12 ways in a scratch copy, and each
  break was caught. The real script file in Resolve's folder was not touched.
- **Not proven:** the real menu presses (`Resolve.press`) and the Lua logic in `cut.lua` are still
  untested. A fake cannot show that a real cut works. No bugs were found in `live.py`.
- **Try by hand:** nothing new. To run it: `D:/resolve-mcp/.venv/Scripts/python.exe test_server.py`.

## 2026-12-27: Setup

Added the ground rules, roadmap and this log. No features yet.
