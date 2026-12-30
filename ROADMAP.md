# Roadmap

Autopilot takes the first unchecked item under Next. It may reorder, split or add items,
and gives the reason in PROGRESS.md. To steer it, edit this file on the `auto/dev` branch.

Firasat asked for real features, not test work. Every item here must be something he can
ask for by voice and see happen. Tests come with a feature, never as an item of their own.

## Next

Edits on the open timeline, by voice:

- [ ] 50% slow motion on a clip.
- [ ] Logo drop at a time.
- [ ] Live edits on drop-frame timelines.

## Ideas

- Undo in the window without Claude (`voice_app.py`), which now refuses the word. Code can do it without training.
- Punch in toward a side or a point, such as a face, not only the middle of the frame.
- Find where the song starts on the open timeline, so cutting to the beat need not ask.
- Say what is on the timeline: clips, times and tracks, so "the third clip" works.
- Move a clip, or swap two clips.
- Other fonts, fades and pops for `add_titles`.
- `preview_cuts`: a small, rough MP4 of the clips cut to the song.
- Color looks (LUTs) and more transitions in `build_edit`.
- Lighter copies of heavy 4K clips, made by `build_edit` itself. Ten of them at once crashed Resolve.
- Cut a person or object out of a picture without tracing it, for overlays and comic art.
- Choose cuts by tempo and downbeats, not only by hit strength.

## Done

- [x] Undo the last voice edit, whole, and the ones before it (`undo_edit`).
- [x] Titles at a time, or word by word on the beat (`add_titles`).
- [x] Punch in on a clip, and set it back (`zoom_clip`).
- [x] Cut the open timeline to the beat, all cuts in one go (`cut_timeline_to_beat`).
- [x] Comic-book art from a moment of a video, to flash over the shot (`make_comic_picture`).
- [x] Tilt, crop, fades, black and white, and film grain in `build_edit`.
- [x] Build a whole edit: tracks, slow motion, moving zooms, titles, video inside letters (`build_edit`).
- [x] Trim the start or end of a clip (`trim_clip`).
- [x] Delete the clip at a time, with a choice to close the gap or leave it (`delete_clip`).
- [x] Live test in the real Resolve (`live_check.py`), using a throwaway project.
- [x] Tests for the live-cut code using a fake Resolve window.
