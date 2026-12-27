# Roadmap

Autopilot takes the first unchecked item under Next. It may reorder, split or add items,
and gives the reason in PROGRESS.md. To steer it, edit this file on the `auto/dev` branch.

## Next

- [ ] Tests for the live-cut code using a fake Resolve window: each status code gives the right
      message, and the script is always reset afterwards. Why first: it is the riskiest code and has no tests.
- [ ] `preview_cuts`: render a small, rough MP4 of the clips cut to the song with ffmpeg, so cuts can
      be judged before importing anything. Fully testable without Resolve.
- [ ] Word-by-word titles on the beat in `make_timeline`.
- [ ] Punch-ins on chosen clips in `make_timeline`.
- [ ] 50% slow motion on chosen clips in `make_timeline`.
- [ ] Logo drops in `make_timeline`.

## Needs Firasat at the computer

These change a live timeline, so autopilot can write them with fakes but cannot prove they work.

- [ ] Delete a clip by voice.
- [ ] Trim a clip by voice.
- [ ] Live cuts on drop-frame timelines.

## Ideas

- Choose cuts by tempo and downbeats, not only by hit strength.
- Start clips somewhere other than their first frame.

## Done
