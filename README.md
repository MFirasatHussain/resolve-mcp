# resolve-mcp

A small MCP server for editing video by voice with Claude and DaVinci Resolve.

## Tools

| Tool | What it does |
| --- | --- |
| `find_beats` | Lists the musical hits in an audio file |
| `suggest_cuts` | Suggests cut points that land on those hits, for the whole song or a section |
| `make_timeline` | Writes the approved cuts to a timeline file for Resolve |
| `cut_timeline` | Cuts the timeline that is open in Resolve, with no clicks |
| `delete_clip` | Deletes the clip at a time from the open timeline, and closes the gap or leaves it |

The first two only read the audio file. `make_timeline` saves an `.fcpxml` file in
`timelines/`. Import it in Resolve with File > Import > Timeline.

Say, for example, "cut at 10 seconds", "delete the clip at 7 seconds", or "remove the
clip at 7 seconds but leave the gap".

## How live edits work

Free Resolve runs Lua scripts only from its own menu. For each edit, the server:

1. writes the edit into the script `resolve-mcp edit`
2. presses Workspace > Scripts > resolve-mcp edit, through Windows accessibility
3. waits while the script finds the clip and locks the other tracks
4. for a cut, presses Timeline > Razor. For a delete, the script removes the clip itself
5. waits for the script to compare the result, unlock the tracks and end

Closing a gap moves later clips on that clip's track and its sound's track. Music and
overlays on other tracks stay where they are. If the clip's sound runs past its picture,
closing the gap is refused, because Resolve would cut into the neighboring clips.

To undo an edit in Resolve, press Ctrl+Z once, plus twice for each other track, because
locking and unlocking those are steps too. A delete that leaves the gap needs only one.

Resolve must be open with a timeline, not minimized, and with no dialog showing.
It comes to the front for a moment. This works on Windows with Resolve's English
menus, and not yet with drop-frame timecode.

## Files

- `server.py`: the MCP server. Each decorated function is one tool.
- `beats.py`: the audio analysis, with no MCP code in it.
- `timeline.py`: writes the timeline file, with no MCP code in it.
- `live.py` and `resolve_scripts/edit.lua`: make live edits, with no MCP code in them.
- `test_server.py`: starts the server and calls the tools. Runs `test_live.py` first.
- `test_live.py`: checks the live-edit code against a fake Resolve, never the real one.
- `live_check.py`: makes real edits in the real Resolve, in a throwaway project.

## Setup

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python test_server.py
```

## Next

See `ROADMAP.md`.
