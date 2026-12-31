# resolve-mcp

Edit video in free DaVinci Resolve by voice, on Windows. Use it as an MCP server with Claude, or as a small app
that runs only on your computer.

## Tools

| Tool | What it does |
| --- | --- |
| `find_beats` | Lists the musical hits in an audio file |
| `suggest_cuts` | Suggests cut points that land on those hits, for the whole song or a section |
| `make_timeline` | Writes the approved cuts to a timeline file for Resolve |
| `build_edit` | Builds a whole edit in Resolve as a new timeline, with no clicks |
| `make_comic_picture` | Turns a moment of a video, or a traced part of it, into comic-book art to flash over the shot |
| `cut_timeline` | Cuts the timeline that is open in Resolve, with no clicks |
| `cut_timeline_to_beat` | Cuts the open timeline at many musical hits in one go |
| `delete_clip` | Deletes a clip from the open timeline, by time or by place, and closes the gap or leaves it |
| `trim_clip` | Takes time off the start or end of a clip in the open timeline, and closes the gap or leaves it |
| `zoom_clip` | Punches in on a clip in the open timeline, or sets it back to how it looked |
| `add_titles` | Puts words over the picture in the open timeline, at a time or word by word on the beat |
| `undo_edit` | Takes back the last of these edits to the open timeline, whole, and then the one before it |

The first two only read the audio file. `make_timeline` saves an `.fcpxml` file in
`timelines/`. Import it in Resolve with File > Import > Timeline.

Say, for example, "cut at 10 seconds", "delete the clip at 7 seconds", "remove the
clip at 7 seconds but leave the gap", "delete the middle clip", "take 2 seconds off the end of the clip at 7 seconds",
or "make the first clip end at 5 seconds". A trim can only make a clip shorter.

Say "punch in on the clip at 7 seconds", "punch in on the last clip, twice as close" or "punch in from 5 to 7
seconds", and "set that clip back" to undo the zoom later. The zoom is instant and stays for the whole clip. The
middle of the frame stays in the middle. How the clip looked before is kept in the project, with the clip's file
in the media pool.

Say "add a title that says HELLO at 5 seconds for 3 seconds", or "put GO, NOW, FAST on the beat of" and the song's
file. Titles go at the top, center or bottom, in any size and color, in Arial Bold. They are normal Text+ titles, so you
can change them in Resolve. A word too long for the frame is made smaller, so that it fits. Nothing else moves: they go on a free track above the picture, or on a new one.

To cut to the music, say "cut this timeline to the beat of" and the song's file, and how many cuts you want. It
suggests cuts first and makes them after your yes. If the song does not start together with the timeline, say
where it starts. The cuts fall on the nearest frame to each hit, and the music itself stays whole. To take out
everything between two of those cuts, name their times, such as "delete everything from 30 to 60 seconds".

Say "undo that" to take back the last edit, and again for the one before it. It takes back everything the edit did, so
12 cuts to the beat go at once. It only knows edits made since the server started, and if anything else was done in
Resolve since then, it changes nothing and says so, because that would be lost too.

A place is the first, second, last or middle clip, or a clip's number on the track. With
an even number of clips, two share the middle, so nothing changes and it asks which one.

## Building a whole edit

`build_edit` takes a list of clips and titles and makes a new timeline from them, in the open project or a new one:

- any part of each clip, on any track, with black where nothing is placed
- slow motion, zooms and positions, and zooms or pans that move while the clip plays
- pictures tilted, cropped to a piece, or flashed over a shot for a few frames. An image with a clear
  background covers only its own shape
- fades in and out, black and white, and film grain
- titles as normal Text+ titles, in any installed font
- video that shows only inside letters or a logo
- a song underneath

It never changes a timeline that already exists. `build.py` writes the edit as an `.fcpxml` file in `timelines/`,
and a script in Resolve imports it, adds the titles and compares every clip's place with the request. A new project
saves and closes the one that is open. Positions are pixels on screen, so Resolve's Inspector shows other numbers
for clips of another shape than the frame. Color looks other than black and white, transitions other than fades,
and sound effects are not covered yet.

`make_comic_picture` makes art for those flashes. The picture keeps the video's shape, so with the same zoom and
position it covers its shot exactly. People and things have to be traced by hand (or by Claude) as outlines.

Many 4K phone clips in one edit can crash Resolve on a laptop. Use lighter copies of the parts you need.

## How live edits work

Free Resolve runs Lua scripts only from its own menu. For each edit, the server:

1. writes the edit into the script `resolve-mcp edit`
2. presses Workspace > Scripts > resolve-mcp edit, through Windows accessibility
3. waits while the script finds the clip and locks the other tracks
4. for a cut, presses Timeline > Razor, once for each cut when cutting to the beat. For a delete, the script removes the clip itself.
   A trim does both: it cuts at the new edge, then removes the piece
   A zoom presses nothing: the script exports the timeline to a temporary folder, the server checks there that the
   clip has no moving zoom, which would hide a new one, and the script then sets the zoom
   Titles press nothing either: the script makes each one after the end of the timeline and moves it to its place
5. waits for the script to compare the result, unlock the tracks and end

Closing a gap moves later clips on that clip's track and its sound's track. Music and
overlays on other tracks stay where they are. If the clip's sound runs past its picture,
closing the gap is refused, because Resolve would cut into the neighboring clips. A trim is
refused if the clip's sound does not start or end together with its picture at that edge.

`undo_edit` presses Edit > Undo until the timeline is as it was before the edit. The script keeps how the timeline looked
before and after each edit, until Resolve closes, and the server compares Edit > History to see that nothing came after it.

To undo an edit in Resolve by hand, press Ctrl+Z once, plus twice for each other track, because
locking and unlocking those are steps too. A delete that leaves the gap needs only one.
A zoom needs one, or up to three if the clip had been moved off-center. A trim needs one more than a cut. Cutting to the beat needs one for each new cut, plus the same two for each other track.
Titles need two each, or three for one shorter than a second, plus one if they needed a new track.

Resolve must be open with a timeline, not minimized, and with no dialog showing.
It comes to the front for a moment. This works on Windows with Resolve's English
menus, and not yet with drop-frame timecode.

## Without Claude

`voice_app.py` is a small window for editing by voice. Press the button, say an edit, and press again.
Speech, model and edits all stay on this computer:

```powershell
.venv\Scripts\pythonw voice_app.py
```

Whisper `base.en` turns speech into text. Download it once with
`.venv\Scripts\python -c "from faster_whisper import download_model; download_model('base.en')"`.
For another size, download that and set `VOICE_DAVINCI_WHISPER`.

`local_edit.py` does the same with typed requests, and the window uses it too:

```powershell
.venv\Scripts\python local_edit.py "cut at 2, 4 and 6 seconds"
```

With no request it asks for one after another. Both need [Ollama](https://ollama.com) with
[our model](https://huggingface.co/FirWeights/voice-davinci-functiongemma-270m): Google's FunctionGemma 270M,
trained on cut and delete requests and on asking when something is unclear. Get it once, about 300 MB:

```powershell
.venv\Scripts\hf download FirWeights/voice-davinci-functiongemma-270m Modelfile voice-davinci-functiongemma-270m-Q8_0.gguf --local-dir model
ollama create voice-davinci-gemma -f model/Modelfile
```

To use another model, set `RESOLVE_LOCAL_MODEL`. The model only picks from `cut_timeline` and `delete_clip`, and a new
tool needs new training. Code does the sums ("two seconds after 10", "every 5 seconds until 20"). It refuses
undo, repeated edits, more than 10 at once, and any time or place that was not in the request.

When a request is unclear it asks about that part, such as "Which clip is the blurry one?". Answer with just
"the second one" and it finishes the edit, or say "never mind". It cannot see the picture, and it remembers
only the question it just asked. "Cut at 5 and 10 and delete the middle one" removes everything between the two cuts.

## Files

- `server.py`: the MCP server. Each decorated function is one tool.
- `beats.py`: the audio analysis, with no MCP code in it.
- `timeline.py`: writes the timeline file, with no MCP code in it.
- `build.py` and `resolve_scripts/build.lua`: build a whole edit in Resolve, with no MCP code in them.
- `comic.py`: draws the comic-book pictures, with no MCP code in it.
- `live.py` and `resolve_scripts/edit.lua`: make live edits, with no MCP code in them.
- `local_edit.py`: lets a local model use the server's live edits.
- `voice_app.py`: the window that listens and passes what it hears to `local_edit.py`.
- `voice_look.py`: draws the window's button and waveform. `voice_app.ico` is its icon.
- `local_prompt.txt`: the exact prompt the local model was trained on. Do not edit it without training again.
- `spoken_times.py`: turns spoken times into seconds for the local model.
- `test_server.py`: starts the server and calls the tools. Runs the other tests below first.
- `test_build.py`: checks the files and refusals of `build.py`, without Resolve.
- `test_comic.py`: checks the pictures and refusals of `comic.py`.
- `test_live.py`: checks the live-edit code against a fake Resolve, never the real one.
- `test_local_edit.py`: checks `local_edit.py` with the model's replies made up.
- `test_voice_app.py`: checks `voice_app.py` without a microphone, Whisper or a window.
- `live_check.py`: makes real edits in the real Resolve, in a throwaway project.

## Setup

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python test_server.py
```

To use it with Claude Code, put this folder's path in `.mcp.json`. It points to `D:\resolve-mcp` now.

## Next

See `ROADMAP.md`.
