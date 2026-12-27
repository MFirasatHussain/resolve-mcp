# resolve-mcp

An MCP server for editing video by voice with Claude and free DaVinci Resolve on Windows.
README.md explains the tools and files.

## Goal

The user says what they want and the edit happens, with no clicks in Resolve.
Favor features that help short, music-driven vertical videos.

## Commands

The virtual environment is only in the main checkout, so use it from any worktree:

    D:/resolve-mcp/.venv/Scripts/python.exe test_server.py

It takes about 5 seconds. "Tool ... failed" lines are expected; "All checks passed" is the result.

## Code rules

- `server.py` holds only MCP wrappers. The work goes in modules with no MCP code.
- Never `print()` in the server: it talks to Claude over standard output.
- Raise `ValueError` with a plain-English message; `server.py` turns it into a `ToolError`.
- Subprocesses need `stdin=subprocess.DEVNULL`.
- Each tool's docstring is what Claude reads to choose it, so keep it accurate.
- Status numbers in `live.py` and `resolve_scripts/cut.lua` must match.
- Keep the code small. Update README.md and `test_server.py` with every tool change.

## Safety

- `cut_timeline` and `live.cut` edit the user's real open project. Never call them with a
  valid time unless the user is present and asked for it. Test them with fakes.
- Never commit media files or timelines.
