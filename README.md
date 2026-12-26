# resolve-mcp

A small MCP server for editing video by voice with Claude and DaVinci Resolve.

## Tools

| Tool | What it does |
| --- | --- |
| `find_beats` | Lists the musical hits in an audio file |
| `suggest_cuts` | Suggests cut points that land on those hits |

Both only read the audio file. Nothing changes in Resolve yet.

## Files

- `server.py`: the MCP server. Each decorated function is one tool.
- `beats.py`: the audio analysis, with no MCP code in it.
- `test_server.py`: starts the server and calls the tools.

## Setup

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python test_server.py
```

## Next

1. Write approved cuts to a timeline file that the free version of Resolve can import.
2. Word-by-word titles on the beat.
3. Punch-ins, 50% slow motion and logo drops.
