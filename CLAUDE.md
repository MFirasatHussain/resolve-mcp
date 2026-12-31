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
- Status numbers in `live.py` and the scripts in `resolve_scripts` must match, and stay below 24.
  None are free, so zooms, titles and undo reuse numbers of other edits, with their own words, such as `ZOOM_REASONS`.
- A new kind of live edit must show each of its undo steps in `state()` in `edit.lua`, or `undo_edit` cannot take it back.
- Keep the code small. Update README.md and `test_server.py` with every tool change.

## Testing in the real Resolve

    D:/resolve-mcp/.venv/Scripts/python.exe live_check.py

It opens Resolve if needed, makes a project named "resolve-mcp test ...", makes real edits on
generated clips and compares the timeline frame by frame. It takes about 9 minutes.
Add names, such as `check_undo`, to run only those checks. Exit code 3 means the user has a project open, so nothing was touched.

- Every live edit needs a `check_...` function in its CHECKS list, covering a good edit, its linked
  sound, other tracks staying whole, and refusals. A feature that has not passed there is unproven.
- Free Resolve quirks: menu scripts cannot write files. Timeline names cannot contain a colon.
  A new script file only shows in the menu after a restart, so reuse the existing one.
  A script started while another is still running is ignored. Resolve's API closes gaps on every
  unlocked track, so lock the others first. Each lock is an undo step (see Edit > History).
  Two live checks at once, such as from another worktree, edit each other's timeline. Run one at a time.
  Scripts cannot set keyframes or change titles that come from a file, but an imported FCPXML brings
  keyframes along, and Text+ titles can be inserted at the end and moved. The "fill" scaling does nothing
  on clips with a changed speed. Pan and Tilt count from the picture as it fits in the frame, not from the frame.
  Scripts cannot see keyframes: on a clip with a moving zoom, SetProperty says it worked but the picture stays
  the same. An exported .otio timeline does list them. Menu scripts cannot read files, only see that one exists.
  Inserting a title pushes clips along, and puts it in the marked In/Out range if there is one. A range marked past
  the end gives it that exact length, also over 5 seconds, which trimming cannot. A locked track can stop the insert.
  Text+ centers all its lines on one point, so more lines grow both ways. `bmd.createdir` does not exist.
  `fusion:SetData` and `GetData` keep values between scripts until Resolve closes, and are no undo step. Edit > History can be
  read: its 20 latest steps, newest first, with undone ones still in it. Undoing an inserted title
  brings back the range that was marked then. Whatever renames the timeline, as `layout()` does, adds a step.
  Do not edit `edit.lua` while `live_check.py` runs: it is read for every edit.
  Each call that reads something from a clip takes about 0.1 ms, so do not read every clip in a loop: 650 clips take half a second.
  In a project that already has a timeline, scripts could not set another frame rate, but an imported FCPXML brings its own.
  At 29.97, timecode and real seconds drift apart by a frame every 33 seconds. Beats and titles use real seconds, other edits timecode.
  Generated video needs `-pix_fmt yuv420p`, or Resolve imports only its sound.

## Safety

- Live edits change whatever project is open. Outside a request from the user, make them only
  through `live_check.py`, which refuses any project not named "resolve-mcp test ...".
  Never weaken that check, and never open, close, change or delete the user's projects.
- Never commit media files or timelines.
