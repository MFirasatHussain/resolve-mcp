# Progress

Newest first. Each run adds: what changed, why it was chosen, how it was tested, what
is not proven, and anything to try by hand.

## 2026-12-31: Bug run stopped early, nothing changed

- **Why no new feature:** 5 features wait for review, so this run looked for a real bug in them instead.
- **Stopped by Firasat** before a bug was confirmed, so no code changed. They also asked for `auto/dev` to be pushed.
- **Tests:** every offline test passed. In the real Resolve, 13 checks passed, from `check_cut` to `check_undo_many`. Then
  `check_big_timeline` failed: undoing a trim took 38 seconds, and its limit is 35. Someone used the computer during that run, which
  may have slowed it, but that is not proven. `check_build` and `check_still_picture` did not run. Run these three first next time.
- **Suspected, from reading the code only:** edits and undo may fail or refuse when Resolve shows another page, such as Color or Cut,
  because no live check starts there. A title of several words at size 0.3 may also be too tall for a wide frame, because each word gets its own line.

## 2026-12-31: Fixed: deleting between two cuts made on the beat

- **Why no new feature:** 5 features wait for review, so this run looked for a real bug in them instead.
- **The bug:** the one suspected in the entry below. On a 29.97 timeline, cuts to the beat at 30, 60 and 120.5 seconds were made, but
  "delete everything from 60 to 120.5 seconds" was refused, as if there were no cuts. Cuts to the beat count real seconds,
  and a delete counted Resolve's timecode, which is 2 frames off after a minute and 4 after two.
- **Changed:** `delete_clip` with `until_seconds` looks for each cut by timecode first, and then by real seconds.
- **Tested in the real Resolve:** the new `check_delete_between_beats` was refused before the fix and passes after it. It covers
  both ends on the beat, both by timecode, one of each, closed and open gaps, and a refusal where there is no cut.
  Then every offline test and every check in `live_check.py` passed.
- **Not proven:** 23.976 and 59.94, which have the same drift, real songs, and spoken requests.
- **Known, not changed:** `cut_timeline` and `trim_clip` still count timecode, as Resolve shows it. So a cut "at 60 seconds"
  and a title "at 60 seconds" are 2 frames apart at 29.97.
- **Test runs:** someone was using the computer during part of this run. Two short live runs went ahead within a minute of
  their input, because the idle time was printed and not waited for. Only the test project was touched. The final full
  run waited for 10 minutes without input.

## 2026-12-31: Fixed: long words in big titles ran off the frame

- **Why no new feature:** 5 features wait for review, so this run looked for a real bug in them instead.
- **The bug:** with `add_titles` at size 0.3, which it suggests for words on the beat, a word such as UNSTOPPABLE ran past the
  sides of the frame, so its first and last letters could not be seen. Short words were fine.
- **Changed:** a title whose longest line does not fit is made smaller until it does. Every other title keeps the size asked for,
  so words in one request can now differ in size. The widths come from Windows' own Arial Bold.
- **Tested in the real Resolve:** the new `check_title_width` failed before the fix and passes after it. It exports frames,
  vertical and wide, and measures the empty space beside the letters. UNSTOPPABLE went from 0.3 to 0.173, with 4.5% free on each side.
  An exported frame was also looked at.
- **Not proven:** text that is too tall for the frame, letters that are not in Arial, such as emoji, and spoken requests.
- **Suspected, from reading the code only:** on a 29.97 or 23.976 timeline, `cut_timeline_to_beat` and `add_titles` count real
  seconds, but `delete_clip` with `until_seconds` counts timecode. More than about 17 seconds in, deleting between two cuts made on
  the beat could be refused, because it looks a frame beside them. The live checks run at 24. A good one for the next bug run.

## 2026-12-30: Fixed: undo in a big project

- **Why no new feature:** 5 features wait for review, so this run looked for a real bug in them instead.
- **The bug:** in a timeline with about 650 clips on 8 tracks, "undo that" took 56 seconds for one cut. For a trim it gave up
  partway, with the timeline left between the two states. It read every clip again and again for each step.
- **Changed:** undo now watches the track locks, which is quick, and reads the clips less often until they change. The server also
  waits up to 20 seconds for each step instead of 5, so it does not call an edit failed that is still going on.
- **Tested in the real Resolve:** the same timeline, before and after. A cut now undoes in 9 seconds and a trim in 12. A delete
  took 9, a zoom 4, 4 cuts at once 17 and 2 titles 17. The new `check_big_timeline` keeps a cut, a trim and titles under 35 seconds.
- **Also checked, and fine:** titles with a curly apostrophe, an accent, quotes and a backslash (`check_title_letters`).
- **Good to know:** if an edit really gets stuck, the message about it now comes up to 15 seconds later than before.
- **Not proven:** more than about 650 clips, a real project of Firasat's, and spoken requests.
- **Test runs:** a scratch script that called the edit tools outside `live_check.py` was blocked before it ran, rightly, and was
  deleted. All edits were made through `live_check.py`.

## 2026-12-30: Undo by voice (`undo_edit`)

- **Changed:** new tool `undo_edit`. It takes back the last edit made with these tools on the open timeline, with everything
  that edit did, and then the one before it. Until now that took up to dozens of Ctrl+Z, counted by hand.
- **You can say:** "undo that", "take that back", and again for the edit before it.
- **Why:** first item under Next.
- **Tested in the real Resolve:** a cut, cuts to the beat, a delete, a trim, a zoom and titles, each taken back whole with
  clips, sound, zooms and tracks as before. Also several in a row, a new edit after an undo, 22 cuts at once, tracks the user had
  locked, a cut or an added track from before the edit staying, and a refusal after another change.
- **Refused on purpose:** undoing when anything else was done in Resolve since, because that would be lost too.
- **Fixed on the way:** the first version could have pressed Undo once too often. Resolve brings a deleted clip back in
  parts, picture first, which looked like two steps. It now waits until nothing changes, and for edits of up to 5 cuts or titles
  never presses more often than the steps that Edit > History shows for it. For more at once, only the waiting protects.
- **Good to know:** a refused edit can still lock and unlock tracks, which counts as a change, so the edit before it cannot
  be undone here then. Each edit now also opens the Edit > History menu for a moment, before and after.
- **Test runs:** the first `live_check.py` started while someone was using the computer, because the waiting script here
  gave up waiting and ran it anyway. It failed at the titles, which passed later with nobody there, so this was most
  likely interference. Only the test project was touched. Later runs started only after 10 minutes without input.
  One of them stopped when someone came back and minimized Resolve. The last one, with nobody there, passed every check.
- **Not proven:** spoken requests, big projects, and undoing after switching to another timeline and back. The window
  without Claude (`voice_app.py`) cannot undo yet.

## 2026-12-30: Titles by voice (`add_titles`)

- **Changed:** new tool `add_titles`. It puts one or more titles over the picture in the open timeline, at the top, center
  or bottom, in any size and color. Nothing else moves. They go on a free track above the picture, or on a new one.
- **You can say:** "add a title that says HELLO at 5 seconds for 3 seconds", or "put GO, NOW, FAST on the beat of" and the
  song's file, then yes to the suggestion.
- **Why:** first item under Next. Started on 2026-12-29, paused because Firasat needed the computer, and finished in this run.
- **Tested in the real Resolve:** one title longer than 5 seconds, several words including two under a second, text, size,
  height and color read back, a new track, undo, a marked range and locked tracks staying as they were, a title cut short
  at the end of the timeline, removing one, and refusals. Exported wide and tall frames were looked at.
- **Fixed on the way:** a long caption at the top ran off a wide frame. More lines now grow toward the middle.
- **Good to know:** undo takes two Ctrl+Z for each title, three for one shorter than a second, plus one for a new track.
- **Not proven:** a real song from `suggest_cuts` to titles in one go (the check uses known times), spoken requests,
  letters other than plain English ones, very long captions, and big projects. The small local model cannot use this tool.

## 2026-12-29: Punch in on a clip, and set it back

- **Changed:** new tool `zoom_clip`. It makes one clip in the open timeline closer or wider at once, around the middle of
  the frame, or sets it back to how it looked before the first zoom, even after several zooms.
- **You can say:** "punch in on the clip at 7 seconds", "punch in on the last clip, twice as close", "punch in from 5 to
  7 seconds", or "set that clip back".
- **Why:** first item under Next.
- **Tested in the real Resolve:** zooms by time and by place, zooming twice, other clips and tracks staying whole, undo,
  setting back, setting back both pieces after a cut, a clip already zoomed and moved by hand, and the refusals. Exported
  frames of a moved clip showed the picture growing 1.5 times around the middle.
- **Refused on purpose:** titles, a locked track, and a clip whose zoom or position already moves. Resolve accepts a new
  zoom there but does not show it. Scripts cannot see such moves, so the timeline is exported to a temporary folder and
  read before anything changes. The file is deleted right after.
- **Good to know:** how the clip looked before is kept in the project, with the clip's file in the media pool. If the zoom
  is changed by hand in Resolve after a punch in, "set back" refuses, because it no longer knows that look.
- **Resolve closed by itself once** while exploring: its window went away about a minute after it opened, just after a script
  had set the zoom of a clip with a moving zoom, and it ended without a trace in the Windows log. The same steps did not
  repeat it, and the tool now never sets such a clip. The cause is unknown.
- **Test runs:** someone was using the computer early in this run, so live tests waited for 10 minutes without input.
- **Not proven:** spoken requests, big projects, moves set by hand in Resolve's Inspector (only those from `build_edit`),
  and "from 5 to 7 seconds" as one request, which is two cuts and a zoom. The small local model cannot use this tool.

## 2026-12-29: Cut the open timeline to the beat

- **Changed:** new tool `cut_timeline_to_beat`. It makes all the approved cuts from `suggest_cuts` in the open timeline
  in one go, with the clips' sound, and leaves music and overlays whole. The song may start later than the timeline.
- **You can say:** "cut this timeline to the beat of" and the song's file, "with 8 cuts", then yes to the suggestion.
- **Why:** first item under Next.
- **Tested in the real Resolve:** a made-up song with 5 known hits, from `suggest_cuts` to the cuts, each within a frame.
  Also undo, times in any order, cuts that already exist, and refusals that change nothing. Separately, 12 cuts took
  7 seconds and all fell on the right frame, at 24 and at 29.97 frames per second.
- **Refused on purpose:** a time with no clip, and clips whose sound is on different tracks when a cut would hit both.
- **Good to know:** it counts real seconds, as music does. `cut_timeline` counts timecode, which at 29.97 is about 2 frames
  off after a minute. Status numbers 21 and 22 are now used, so only 23 is free below the limit of 24.
- **Test runs:** the first live run stopped because Resolve was closed seconds after it opened, most likely by someone at
  the computer. The rest waited for 10 minutes without input. A later run failed in the still-picture check, when
  Resolve redrew its window while `live_check.py` read it. That helper now skips parts that went away.
- **Not proven:** real songs, spoken requests, and more than 12 cuts at once. The small local model cannot use this tool.

## 2026-12-27: Comic-book art (`make_comic_picture`)

- **Changed:** a new tool turns a moment of a video, or a traced part of it, into comic art with ink lines and printed dots.
- **Why:** Firasat has no comic art for the reel remake, so it is made from their own clips.
- **Tested in the real Resolve:** the whole reel was built with one `build_edit` call (43 clips, 2 titles, 463 frames) and
  rendered. Frames from every shot were looked at, and the art covers its shot. Firasat has not reviewed it yet.
- **Good to know:** the first render crashed Resolve, with its hardware video decoder failing on ten 4K phone clips.
  DNxHR copies of only the needed parts, at a steady 30 fps, fixed that and an "edit not as expected" refusal.
  FFmpeg takes the first frame at or after a time, so ask for a time just before the frame you want.
- **Also:** `build_edit` now saves the project after each build. Checked by the project file's time in the real Resolve.
- **Not proven:** anything that finds a person by itself. Outlines were traced by eye, and moved to follow the camera.

## 2026-12-27: Tilt, crop, fades, black and white, grain

- **Changed:** clips in `build_edit` take `rotate`, `crop`, `fade_in`, `fade_out`, `black_and_white` and `grain`. Titles fade too.
- **Why:** Firasat wants to remake a reel where comic art flashes over film shots, and these were the missing pieces.
- **Tested in the real Resolve:** `check_build` reads the settings back, except the fades. Rendered frames were also looked
  at: fades, slow motion, tall and very wide pictures, a clear background, wide and vertical frames.
- **Good to know:** a crop in the timeline file goes wrong when the picture's shape differs from the frame, so the script sets it.
- **Not proven:** the reel itself. Pictures need a clear background already, since nothing here cuts a person out of a photo.
  Its black and white has more contrast than ours.

## 2026-12-27: Build a whole edit (`build_edit`)

- **Changed:** one tool call builds a finished edit as a new timeline: several tracks, any part of a clip, slow motion,
  moving zooms, Text+ titles, and video that shows only inside letters or a logo. iPhone clips are now read at their
  whole frame rate (60, not 59.94), also in `make_timeline`.
- **Why:** Firasat asked whether the tools could remake an edit of theirs, made by hand. They could not.
- **Tested:** that 414-frame edit was rebuilt with one call and compared with a render of a copy of it. Every frame
  matched, with an average difference below 0.5 of 255. `check_build` covers it in the real Resolve with generated clips.
- **Not proven:** other fonts, frame rates other than 30, and images of other shapes. A missing font is not noticed.
  The cuts were copied from his edit, so this shows that the tool can build it, not that Claude would choose them.

## 2026-12-27: Delete everything between two cuts

- **Changed:** `delete_clip` takes `until_seconds`, to delete all clips between two cuts as one edit. "Cut at 5 and 10
  and delete the middle one" uses it, so a cut that was already inside no longer leaves a piece behind. A cut that
  already exists no longer stops the rest of the request.
- **Tested in the real Resolve:** closed and open gaps, undo, refusals, and the spoken request through the small model.
- **Refused on purpose:** closing the gap when the stretch has an empty space in it. Resolve would leave that behind.

## 2026-12-27: "The middle one", sums, and questions

- **Changed:** `delete_clip` also takes a place: first, last, middle or a number. Code does the sums. When a request
  is unclear, it asks about that part and a short answer finishes it. The local model was trained again (LoRA, rank 16).
- **Why:** on video, "delete the one that's in the middle" deleted the first clip. Firasat asked for this.
- **Tool choice, through the app's code:** 205 of 205 old requests and 97 of 97 new ones, plus 16 of 16 questions
  with answers. Claude wrote the practice and the tests, and the practice covers wording the old tests had missed.
  The new set was locked first and scored 95 before a fix to how replies are read. Expect less in real use.
- **Speech:** 24 of 24 phrases spoken by two computer voices.
- **Tested in the real Resolve:** `live_check.py`, and `live_check.py --local` with the sentence from the video.
- **Not proven:** a real voice with the new phrases, and big projects.
- **Good to know:** needs the new model, `voice-davinci-gemma-v2` in Ollama. The published one does not know places.

## 2026-12-27: Trim a clip by voice

- **Changed:** new tool `trim_clip`. It takes time off the start or end of a clip, with its sound, in the open
  timeline. It closes the gap, or leaves it if asked.
- **You can say:** "take 2 seconds off the end of the clip at 7 seconds", "trim the first second of the clip at 13
  seconds but leave the gap", or "make the first clip end at 5 seconds".
- **Why:** first item under Next.
- **Tested in the real Resolve:** both edges, an amount and an exact time, closed and open gaps, sound staying with
  its picture, an overlay and music on other tracks staying whole, and undo. Exported frames showed the clip
  starting 2 seconds in after a 2-second trim.
- **Refused on purpose:** trims that would take the whole clip or nothing, a locked track, and a clip whose sound
  starts or ends at a different time than its picture on that edge. Making a clip longer is not supported.
- **Good to know:** undo takes two Ctrl+Z, plus two for each other track. The window that works without Claude
  (`voice_app.py`) cannot trim yet, because its small model needs new training for each tool.
- **Found on the way:** an exploring script here most likely shared the test project with a check from another
  worktree: a timeline appeared that it had not made, and its second trim landed there. That trim was in the test
  project only, but it may have made the other check fail. Edits wait for each other only within one server.
- **For merging:** `feature/clip-positions` has uncommitted work in the same files. Status numbers 11 and 12 are
  used there, so trims use 13 and 14. Both add a value to `live.edit`, so expect small conflicts.
- **Not proven:** clips with transitions, titles, speed changes, and running while Windows is locked.

## 2026-12-27: A window for editing by voice

- **Changed:** new `voice_app.py`: press, speak, press again. sounddevice records, Whisper `base.en` writes the text,
  FunctionGemma picks the edits and the MCP server makes them. Results now read as plain words.
- **Why:** Firasat asked for a standalone app that listens, without Windows voice typing.
- **Tested:** 20 of 20 requests spoken by two computer voices were heard and understood, about 0.6 seconds each.
  Silence and noise were refused. The microphone records.
- **Tested in the real Resolve:** "Cut at 5 and 12 seconds, then delete the clip at 8 seconds", as computer speech
  through the window, made three correct edits on a real clip in 6.1 seconds.
- **Look:** dark window with a round microphone button and a live waveform of the voice, drawn like an audio clip.
- **Not proven:** a real voice, a noisy room, and starting Ollama when it is closed (only with a fake).

## 2026-12-27: A smaller local model, trained on our edits

- **Changed:** `local_edit.py` now uses FunctionGemma 270M, trained here on cut and delete requests, instead of
  Qwen 3.5 4B. New `spoken_times.py` turns "a minute and a half" into "90 seconds" before the model sees it.
- **Why:** Firasat asked for it. It is more careful and leaves more graphics memory for Resolve.
- **Tool choice alone:** 196 of 205 requests right, with 4 wrong edits. The 4B had 192, with 13. Claude wrote both
  the practice and the tests, and only FunctionGemma got tidied times, so real use may differ.
- **Speed and memory:** about 0.1 seconds to decide and 0.6 GB of graphics memory. The 4B took 0.8 and 3.7 GB.
- **Tested in the real Resolve:** `live_check.py --local`: six correct edits from four requests, and no change for
  "delete the last clip" and "undo that".
- **Still wrong:** "should I cut at 6 or 7" makes both cuts, "one second after 9" cuts at 18, "two seconds after 10"
  cuts at 10, and "no ripple" closes the gap. "Cut every 5 seconds", "ripple delete" and "lift the clip" do nothing.
- **Not proven:** spoken input and big projects.
- **Good to know:** each new tool needs new training. The model, its practice data and its tests are only on the
  laptop, in `C:/Users/mfira/gemma-training`, not in Git.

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
