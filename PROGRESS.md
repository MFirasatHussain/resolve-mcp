# Progress

Newest first. Each run adds: what changed, why it was chosen, how it was tested, what
is not proven, and anything to try by hand.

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
