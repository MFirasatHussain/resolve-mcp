# resolve-mcp

A small MCP server for editing video by voice with Claude and DaVinci Resolve.

## Tools

| Tool | What it does |
| --- | --- |
| `find_beats` | Lists the musical hits in an audio file |
| `suggest_cuts` | Suggests cut points that land on those hits, for the whole song or a section |
| `make_timeline` | Writes the approved cuts to a timeline file for Resolve |
| `cut_timeline` | Cuts the timeline that is open in Resolve, with no clicks |

The first two only read the audio file. `make_timeline` saves an `.fcpxml` file in
`timelines/`. Import it in Resolve with File > Import > Timeline.

## How live cuts work

Free Resolve runs Lua scripts only from its own menu. For each cut, the server:

1. writes the cut into the script `resolve-mcp edit`
2. presses Workspace > Scripts > resolve-mcp edit, through Windows accessibility
3. waits while the script finds the clip, moves the playhead and locks the other tracks
4. presses Timeline > Razor, so Resolve itself makes the cut
5. waits for the script to confirm the cut and unlock the tracks

Resolve must be open with a timeline, not minimized, and with no dialog showing.
It comes to the front for a moment. This works on Windows with Resolve's English
menus, and not yet with drop-frame timecode.

## Files

- `server.py`: the MCP server. Each decorated function is one tool.
- `beats.py`: the audio analysis, with no MCP code in it.
- `timeline.py`: writes the timeline file, with no MCP code in it.
- `live.py` and `resolve_scripts/cut.lua`: make live cuts, with no MCP code in them.
- `test_server.py`: starts the server and calls the tools. Runs `test_live.py` first.
- `test_live.py`: checks the live-cut code against a fake Resolve, never the real one.
- `live_check.py`: makes real edits in the real Resolve, in a throwaway project.

## Setup

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python test_server.py
```

## Next

See `ROADMAP.md`.
