-- Makes one edit in the open timeline: ACTION is "cut", "cuts", "delete", "trim start",
-- "trim end", "zoom", "zoom back", "titles" or "undo". live.py fills in the values below and runs this from Workspace > Scripts.
-- For a cut or a trim it then presses Timeline > Razor when told to, and for an undo Edit > Undo.
--
-- Menu scripts cannot send text back. So each step is shown as a very short
-- In/Out range, whose length in frames live.py reads above the timeline. The
-- numbers match those in live.py. The user's own range is put back at the end.
-- CLIP picks a clip by its place instead of a time: 1 is the first, -1 the last, or
-- "middle", "earlier middle" or "later middle". It is nil when SECONDS is used.
local ACTION, SECONDS, TRACK, CLOSE_GAP = --[[ACTION]], --[[SECONDS]], --[[TRACK]], --[[CLOSE_GAP]]
local CLIP = --[[CLIP]]
-- With UNTIL, a delete takes every clip from SECONDS to here. Both must be at a cut.
local UNTIL = --[[UNTIL]]
local RUNNING, READY, DONE, NO_CLIP, ALREADY_CUT, LOCKED, DROP_FRAME, FAILED, OVERLAP = 2, 3, 4, 5, 6, 7, 8, 9, 10
local TOO_FEW, TWO_MIDDLES = 11, 12
local NOT_AT_CUTS, REVERSED, HOLE_INSIDE = 15, 16, 17
-- How much to trim off. With nil, SECONDS is where the clip should start or end.
local REMOVE = --[[REMOVE]]
local BAD_TRIM, UNEVEN = 13, 14
-- For "cuts": every time to cut at, in order. The script asks for Razor once per cut, showing
-- READY and READY_AGAIN in turn, so live.py can tell a new request from the last one.
local TIMES = --[[TIMES]]
local READY_AGAIN, SHARED_TRACK = 21, 22
-- For "zoom": how many times closer. The numbers are nearly used up, so a zoom shares these
-- with edits that never happen together with one. live.py has other words for them then.
local CLOSER = --[[CLOSER]]
-- An empty folder where this script and live.py leave files for each other during a zoom.
local FOLDER = --[[FOLDER]]
-- For "titles": {text, first second, end second, size} for each, plus the height and color they share.
local TITLES = --[[TITLES]]
local PAST_END, TOO_SHORT = 5, 13
-- What this edit's timeline is remembered under, until Resolve closes. For "undo", the key of the edit to take back.
local KEY = --[[KEY]]
local OTHER_TIMELINE, FORGOTTEN, CHANGED = 5, 6, 11
-- An undo can also bring back the range that was marked during the edit, such as READY. So it needs numbers
-- that no edit shows before one of its steps. Otherwise live.py could press Undo once too often.
local STEP, STEP_AGAIN = 23, 1
local NOT_ZOOMED, TOO_FAR, NO_SOURCE, MOVING, UNKNOWN = 6, 13, 14, 15, 16

local project = resolve:GetProjectManager():GetCurrentProject()
local timeline = project and project:GetCurrentTimeline()
if not timeline then return end
resolve:OpenPage("edit")

local old_range = timeline:GetMarkInOut() or {}
local locked = {}

local function show(status)
    timeline:SetMarkInOut(0, status - 1)
    bmd.wait(0.3)
end

-- The clip that starts at this frame. Looks on this video track unless told otherwise.
local function starts_at(frame, kind, index)
    for _, clip in ipairs(timeline:GetItemListInTrack(kind or "video", index or TRACK) or {}) do
        if clip:GetStart() == frame then return clip end
    end
    return nil
end

-- The clip that CLIP names, or nil and the reason there is none.
local function clip_by_place()
    local clips = timeline:GetItemListInTrack("video", TRACK) or {}
    table.sort(clips, function(a, b) return a:GetStart() < b:GetStart() end)
    local place = CLIP
    if type(CLIP) == "string" then
        if #clips < 2 then return nil, TOO_FEW end
        if CLIP == "middle" and #clips % 2 == 0 then return nil, TWO_MIDDLES end
        place = CLIP == "later middle" and math.floor(#clips / 2) + 1 or math.ceil(#clips / 2)
    elseif CLIP < 0 then
        place = #clips + 1 + CLIP
    end
    return clips[place], TOO_FEW
end

-- The frame of the cut at this time. Resolve shows timecode, which at 29.97 frames per second runs behind
-- the real seconds that cuts to the beat and titles are made at. So if timecode finds no cut, try those.
local function cut_at(seconds, fps)
    local zero, rate = timeline:GetStartFrame(), tonumber(timeline:GetSettings().timelineFrameRate)
    local shown, real = zero + math.floor(seconds * fps + 0.5), zero + math.floor(seconds * rate + 0.5)
    local found = shown
    for _, clip in ipairs(timeline:GetItemListInTrack("video", TRACK) or {}) do
        local first, last = clip:GetStart(), clip:GetEnd()
        if first == shown or last == shown then return shown end
        if first == real or last == real then found = real end
    end
    return found
end

-- Every clip from one cut to another, or nil if there is no cut at one of them.
local function clips_between(first, last)
    local found, starts, ends = {}, false, false
    for _, clip in ipairs(timeline:GetItemListInTrack("video", TRACK) or {}) do
        if clip:GetStart() >= first and clip:GetEnd() <= last then
            found[#found + 1] = clip
            starts, ends = starts or clip:GetStart() == first, ends or clip:GetEnd() == last
        end
    end
    return starts and ends and found or nil
end

-- Lock all but these clips' track and their linked sound's, so the edit leaves the
-- others whole. Returns the kept tracks, or nil if the user had locked one of those.
local function lock_others(clips)
    local keep = {["video" .. TRACK] = {"video", TRACK}}
    for _, clip in ipairs(clips) do
        for _, linked in ipairs(clip:GetLinkedItems() or {}) do
            local place = linked:GetTrackTypeAndIndex()
            keep[place[1] .. place[2]] = {place[1], place[2]}
        end
    end
    for _, track in pairs(keep) do
        if timeline:GetIsTrackLocked(track[1], track[2]) then return nil end
    end
    -- Leaving a gap moves nothing. Each lock is a step in the undo history, so skip them.
    if ACTION == "delete" and not CLOSE_GAP then return keep end
    for _, kind in ipairs({"video", "audio", "subtitle"}) do
        for index = 1, timeline:GetTrackCount(kind) do
            if not keep[kind .. index] and not timeline:GetIsTrackLocked(kind, index) then
                locked[#locked + 1] = {kind, index}
                timeline:SetTrackLock(kind, index, true)
            end
        end
    end
    return keep
end

-- Where every clip on these tracks is. With a clip to delete, where they should
-- be once it is gone.
local function layout(tracks, gone, from, length)
    local places = {}
    for name, track in pairs(tracks) do
        for _, item in ipairs(timeline:GetItemListInTrack(track[1], track[2]) or {}) do
            if not (gone and gone[item:GetUniqueId()]) then
                local shift = gone and item:GetStart() >= from and length or 0
                places[#places + 1] = name .. " " .. (item:GetStart() - shift) .. " " .. (item:GetEnd() - shift)
            end
        end
    end
    table.sort(places)
    return table.concat(places, ",")
end

-- Closing a gap takes out everything between the first and last frame removed. So
-- sound that runs past its picture would take part of the next clips with it.
local function gap_is_clean(from, to, tracks, gone)
    for _, track in pairs(tracks) do
        for _, item in ipairs(timeline:GetItemListInTrack(track[1], track[2]) or {}) do
            local first, last = item:GetStart(), item:GetEnd()
            if gone[item:GetUniqueId()] then
                if first < from or last > to then return false end
            elseif first < to and last > from then
                return false
            end
        end
    end
    return true
end

local function delete_clips(clips, tracks)
    local items, gone, from, to = {}, {}, math.huge, 0
    local function add(item)
        if not gone[item:GetUniqueId()] then items[#items + 1] = item end
        gone[item:GetUniqueId()] = true
    end
    for _, clip in ipairs(clips) do
        from, to = math.min(from, clip:GetStart()), math.max(to, clip:GetEnd())
        add(clip)
        for _, linked in ipairs(clip:GetLinkedItems() or {}) do add(linked) end
    end
    if CLOSE_GAP and not gap_is_clean(from, to, tracks, gone) then return OVERLAP end
    local expected = layout(tracks, gone, to, CLOSE_GAP and to - from or 0)
    timeline:DeleteClips(items, CLOSE_GAP)
    for _ = 1, 40 do
        if layout(tracks) == expected then return DONE end
        bmd.wait(0.05)
    end
    return FAILED
end

-- Whether the clip's sound starts, or ends, together with its picture. If not, one
-- cut through both would not take the same piece off each.
local function edges_match(clip)
    for _, linked in ipairs(clip:GetLinkedItems() or {}) do
        if ACTION == "trim start" and linked:GetStart() ~= clip:GetStart() then return false end
        if ACTION == "trim end" and linked:GetEnd() ~= clip:GetEnd() then return false end
    end
    return true
end

local function cut_everywhere(frame, tracks)
    for _, track in pairs(tracks) do
        if not starts_at(frame, track[1], track[2]) then return false end
    end
    return true
end

-- Put the playhead this many frames into the timeline. Returns its timecode, or nil.
local function move_playhead(offset, fps)
    local h, m, s, f = timeline:GetStartTimecode():match("(%d+):(%d+):(%d+):(%d+)")
    local frames = ((h * 60 + m) * 60 + s) * fps + f + offset
    local seconds = math.floor(frames / fps)
    local timecode = string.format("%02d:%02d:%02d:%02d", math.floor(seconds / 3600),
        math.floor(seconds / 60) % 60, seconds % 60, frames % fps)
    timeline:SetCurrentTimecode(timecode)
    return timeline:GetCurrentTimecode() == timecode and timecode or nil
end

-- Razor cuts every unlocked track. That is wrong for a track that is unlocked only for
-- the sound of another clip, but has something playing at this cut.
local function only_cuts(clip, cut, tracks)
    local own = {["video" .. TRACK] = true}
    for _, linked in ipairs(clip:GetLinkedItems() or {}) do
        local place = linked:GetTrackTypeAndIndex()
        own[place[1] .. place[2]] = true
    end
    for name, track in pairs(tracks) do
        if not own[name] then
            for _, item in ipairs(timeline:GetItemListInTrack(track[1], track[2]) or {}) do
                if item:GetStart() < cut and cut < item:GetEnd() then return false end
            end
        end
    end
    return true
end

-- Cut at every one of TIMES. Checks them all before the first cut.
local function cut_all(fps)
    -- Music plays in real seconds, and 29.97 frames per second is not quite 30.
    local rate, zero = tonumber(timeline:GetSettings().timelineFrameRate), timeline:GetStartFrame()
    local cuts, clips, seen = {}, {}, {}
    for _, time in ipairs(TIMES) do
        local frame = zero + math.floor(time * rate + 0.5)
        local clip
        for _, item in ipairs(timeline:GetItemListInTrack("video", TRACK) or {}) do
            if item:GetStart() <= frame and frame < item:GetEnd() then clip = item end
        end
        if not clip then return NO_CLIP end
        if clip:GetStart() ~= frame and not seen[frame] then
            seen[frame] = true
            cuts[#cuts + 1], clips[#clips + 1] = frame, clip
        end
    end
    if #cuts == 0 then return ALREADY_CUT end
    local tracks = lock_others(clips)
    if not tracks then return LOCKED end
    for index, frame in ipairs(cuts) do
        if not only_cuts(clips[index], frame, tracks) then return SHARED_TRACK end
    end
    for index, frame in ipairs(cuts) do
        local timecode = move_playhead(frame - zero, fps)
        if not timecode then return FAILED end
        show(index % 2 == 1 and READY or READY_AGAIN)
        for _ = 1, 60 do
            if starts_at(frame) then break end
            if timeline:GetCurrentTimecode() ~= timecode then timeline:SetCurrentTimecode(timecode) end
            bmd.wait(0.05)
        end
        if not starts_at(frame) then return FAILED end
    end
    return DONE
end

local LOOK = {"ZoomX", "ZoomY", "Pan", "Tilt"}

local function look_of(clip)
    local values = {}
    for index, name in ipairs(LOOK) do values[index] = clip:GetProperty(name) end
    return values
end

local function words(look)
    return string.format("%.4f %.4f %.2f %.2f", unpack(look))
end

-- Whether the clip's zoom or position moves while it plays. Resolve would then accept a new zoom
-- without showing it. Scripts cannot see that, but an exported timeline holds it. This one cannot
-- read files either, so live.py reads it and answers with a file named "go", "stop" or "unknown".
local function check_moves(clip)
    local clips, place = timeline:GetItemListInTrack("video", TRACK), 0
    table.sort(clips, function(a, b) return a:GetStart() < b:GetStart() end)
    for index, item in ipairs(clips) do
        if item:GetUniqueId() == clip:GetUniqueId() then place = index end
    end
    local file = string.format("%s/%d %d %d.otio", FOLDER, TRACK, place, #clips)
    if not timeline:Export(file, resolve.EXPORT_OTIO, resolve.EXPORT_NONE) then return UNKNOWN end
    show(READY)
    for _ = 1, 80 do
        if bmd.fileexists(FOLDER .. "/go") then return nil end
        if bmd.fileexists(FOLDER .. "/stop") then return MOVING end
        if bmd.fileexists(FOLDER .. "/unknown") then break end
        bmd.wait(0.05)
    end
    return UNKNOWN
end

-- Zoom a clip in or out from how it looks now, or put back how it looked before the first zoom.
-- That first look is kept with the clip's file in the media pool, where it is saved with the
-- project. It is kept under the clip's own id, and under how the clip looks now, because when
-- a zoomed clip is cut, the second piece gets a new id.
local function zoom(clip)
    local source, now = clip:GetMediaPoolItem(), look_of(clip)
    if not source then return NO_SOURCE end
    local own, shared = "resolve-mcp zoom " .. clip:GetUniqueId(), "resolve-mcp zoom " .. words(now)
    local before = tostring(source:GetThirdPartyMetadata(own) or "")
    -- If the look was changed by hand since, the clip's own note no longer counts.
    if before:sub(1, #words(now) + 1) == words(now) .. " " then
        before = before:sub(#words(now) + 2)
    else
        before = tostring(source:GetThirdPartyMetadata(shared) or "")
    end
    local wanted = {}
    if CLOSER then
        if before == "" then before = words(now) end
        -- The position grows too, so what is in the middle of the frame stays there.
        for index, value in ipairs(now) do wanted[index] = value * CLOSER end
        if math.max(math.abs(wanted[1]), math.abs(wanted[2])) > 100 then return TOO_FAR end
    else
        if before == "" or before == words(now) then return NOT_ZOOMED end
        for value in before:gmatch("%S+") do wanted[#wanted + 1] = tonumber(value) end
    end
    local problem = check_moves(clip)
    if problem then return problem end
    for index, name in ipairs(LOOK) do
        -- Zoom X takes Y along. Each setting is an undo step, so set only what is still different.
        if math.abs(clip:GetProperty(name) - wanted[index]) > 0.00005 then clip:SetProperty(name, wanted[index]) end
    end
    local after = look_of(clip)
    for index, value in ipairs(wanted) do
        if math.abs(after[index] - value) > (index < 3 and 0.001 or 0.1) then return FAILED end
    end
    if CLOSER then
        source:SetThirdPartyMetadata(own, words(after) .. " " .. before)
        source:SetThirdPartyMetadata("resolve-mcp zoom " .. words(after), before)
    end
    return DONE
end

-- Where every clip on every track is, apart from these new ones.
local function whole_layout(new)
    local tracks, ours = {}, {}
    for _, kind in ipairs({"video", "audio", "subtitle"}) do
        for index = 1, timeline:GetTrackCount(kind) do tracks[kind .. index] = {kind, index} end
    end
    for _, title in ipairs(new) do ours[title:GetUniqueId()] = true end
    return layout(tracks, ours, math.huge, 0)
end

-- The lowest video track that is free at these times, with nothing above it then. It may be one more than there are.
local function track_on_top(spots)
    local count, top = timeline:GetTrackCount("video"), 1
    for index = 1, count do
        for _, item in ipairs(timeline:GetItemListInTrack("video", index) or {}) do
            for _, spot in ipairs(spots) do
                if item:GetStart() < spot[2] and item:GetEnd() > spot[1] then top = index + 1 end
            end
        end
    end
    while top <= count and (timeline:GetIsTrackLocked("video", top) or not timeline:GetIsTrackEnabled("video", top)) do
        top = top + 1
    end
    return top
end

-- Resolve can only insert a title at the playhead, where it pushes other clips along. So each one
-- is made after the end of everything, and then moved to its place. A marked range gives it its
-- length, because it cannot be stretched past 5 seconds afterwards. Below a second, live.py would
-- read that range as a status, so a short title is trimmed instead.
local function make_title(title, spot, track, fps, made)
    local after, length = timeline:GetEndFrame() - timeline:GetStartFrame() + fps, spot[2] - spot[1]
    timeline:ClearMarkInOut()  -- Or Resolve would put it in the range that is marked now.
    if not move_playhead(after, fps) then return false end
    if length >= fps then timeline:SetMarkInOut(after, after + length - 1) end
    local item = timeline:InsertFusionTitleIntoTimeline("Text+")
    if not item then return false end
    made[#made + 1] = item
    if item:GetDuration() > length then item:SetRightOffset(item:GetRightOffset() + item:GetDuration() - length) end
    local tool = item:GetFusionCompByIndex(1):FindTool("Template")
    tool.StyledText, tool.Font, tool.Style, tool.Size = title[1], "Arial", "Bold", title[4]
    -- Text+ centers all lines on one point. So at the top, further lines must push it down, and at the bottom up.
    local settings, _, breaks = timeline:GetSettings(), title[1]:gsub("\n", "")
    local line = 0.8 * title[4] * settings.timelineResolutionWidth / settings.timelineResolutionHeight
    local inward = TITLES.height > 0.5 and -1 or TITLES.height < 0.5 and 1 or 0
    tool.Center = {0.5, TITLES.height + inward * breaks * line / 2}
    tool.Red1, tool.Green1, tool.Blue1 = unpack(TITLES.color)
    timeline:MoveItems({item}, {trackIndex = track, startFrame = spot[1]})
    local place = item:GetTrackTypeAndIndex()
    return place[2] == track and item:GetStart() == spot[1] and item:GetEnd() == spot[2]
end

local function add_titles(fps)
    -- Titles go with music, which plays in real seconds, and 29.97 frames per second is not quite 30.
    local rate, zero = tonumber(timeline:GetSettings().timelineFrameRate), timeline:GetStartFrame()
    local last, spots = timeline:GetEndFrame(), {}
    for index, title in ipairs(TITLES) do
        local from = zero + math.floor(title[2] * rate + 0.5)
        local to = math.min(zero + math.floor(title[3] * rate + 0.5), last)
        if from >= last then return PAST_END end
        if to <= from then return TOO_SHORT end
        spots[index] = {from, to}
    end
    local track, before, made = track_on_top(spots), whole_layout({}), {}
    if track > timeline:GetTrackCount("video") and not timeline:AddTrack("video") then return FAILED end
    -- A locked track can keep Resolve from inserting a title at all. Nothing on it moves.
    local user_locked = {}
    for index = 1, timeline:GetTrackCount("video") do
        if timeline:GetIsTrackLocked("video", index) then
            user_locked[#user_locked + 1] = index
            timeline:SetTrackLock("video", index, false)
        end
    end
    local ok, fine = pcall(function()
        for index, title in ipairs(TITLES) do
            if not make_title(title, spots[index], track, fps, made) then return false end
        end
        return whole_layout(made) == before
    end)
    if not (ok and fine) then
        if #made > 0 then timeline:DeleteClips(made, false) end
    end
    for _, index in ipairs(user_locked) do timeline:SetTrackLock("video", index, true) end
    if not (ok and fine) then return FAILED end
    move_playhead(spots[1][1] - zero, fps)  -- So the user sees the first one.
    -- The name tells live.py the track. Scripts cannot write other files.
    timeline:Export(FOLDER .. "/" .. track .. ".otio", resolve.EXPORT_OTIO, resolve.EXPORT_NONE)
    return DONE
end

-- Every track, and whether it is locked. Quick, also in a big project.
local function locks()
    local parts = {}
    for _, kind in ipairs({"video", "audio", "subtitle"}) do
        for index = 1, timeline:GetTrackCount(kind) do
            parts[#parts + 1] = kind .. index .. (timeline:GetIsTrackLocked(kind, index) and " locked" or "")
        end
    end
    return table.concat(parts, "\n")
end

-- Everything else on the timeline that an edit here can change. Takes half a second for 650 clips.
local function clips_state()
    local parts = {}
    for _, kind in ipairs({"video", "audio", "subtitle"}) do
        for index = 1, timeline:GetTrackCount(kind) do
            parts[#parts + 1] = kind .. index
            for _, item in ipairs(timeline:GetItemListInTrack(kind, index) or {}) do
                local place = {item:GetName(), item:GetStart(), item:GetEnd(), item:GetLeftOffset()}
                if kind == "video" then
                    for _, name in ipairs(LOOK) do place[#place + 1] = string.format("%.4f", item:GetProperty(name) or 0) end
                end
                parts[#parts + 1] = table.concat(place, " ")
            end
        end
    end
    return table.concat(parts, "\n")
end

local function state()
    return {locks = locks(), clips = clips_state()}
end

local function same_state(a, b)
    return a.locks == b.locks and a.clips == b.clips
end

-- Wait until the undo that live.py was asked for has changed the timeline, and has finished doing so.
-- Returns how the timeline is then, or nil if nothing changed. Most steps only lock or unlock a track,
-- so the clips, which are slow to read in a big project, are read less often until they change.
local function after_undo(now, wanted, status)
    local seen, steady_since = now.clips, nil
    local started, polls = bmd.gettime(), 0
    while bmd.gettime() - started < 10 do
        if not steady_since then timeline:SetMarkInOut(0, status - 1) end  -- Again, in case the last undo changed it.
        bmd.wait(0.05)
        polls = polls + 1
        if not steady_since and locks() ~= now.locks then
            bmd.wait(0.1)
            local latest = {locks = locks(), clips = now.clips}
            if latest.locks == wanted.locks then latest.clips = clips_state() end  -- Maybe the last step, so look.
            return latest
        end
        if steady_since or polls % 4 == 0 then
            local read_at, clips = bmd.gettime(), clips_state()
            if clips == wanted.clips and locks() == wanted.locks then return {locks = wanted.locks, clips = clips} end
            -- One step can show in parts: a deleted clip's picture comes back before its sound.
            if clips ~= seen then
                seen, steady_since = clips, bmd.gettime()
            elseif steady_since and read_at - steady_since >= 0.3 then
                return {locks = locks(), clips = clips}
            end
        end
    end
    return nil
end

-- Take back one whole edit. That can be many steps, such as a lock for each other track, so live.py
-- presses Undo once for each STEP or STEP_AGAIN until the timeline is as it was. Each step of an
-- edit shows in state(), and only the last one brings back all of it.
local function undo()
    local note = fusion:GetData(KEY)
    if not note then return FORGOTTEN end
    if note.timeline ~= timeline:GetUniqueId() then return OTHER_TIMELINE end
    local now = state()
    if not same_state(now, note.after) then return CHANGED end
    for step = 1, note.most_steps do
        now = after_undo(now, note.before, step % 2 == 1 and STEP or STEP_AGAIN)
        if not now then return FAILED end
        if same_state(now, note.before) then
            bmd.wait(0.2)  -- So the undo cannot change the range after DONE is shown.
            return DONE
        end
    end
    return FAILED
end

local function edit()
    local first = timeline:GetStartTimecode()
    -- Drop-frame timecode skips numbers, so the sums below would be wrong.
    if first:find(";") then return DROP_FRAME end
    local fps = math.floor(tonumber(timeline:GetSettings().timelineFrameRate) + 0.5)
    local offset = math.floor(SECONDS * fps + 0.5)
    local cut = timeline:GetStartFrame() + offset

    if TITLES then return add_titles(fps) end
    if timeline:GetIsTrackLocked("video", TRACK) then return LOCKED end
    if TIMES then return cut_all(fps) end
    if CLIP then
        local clip, problem = clip_by_place()
        if not clip then return problem end
        if ACTION == "zoom" or ACTION == "zoom back" then return zoom(clip) end
        local tracks = lock_others({clip})
        return tracks and delete_clips({clip}, tracks) or LOCKED
    end
    if UNTIL then
        local last = cut_at(UNTIL, fps)
        cut = cut_at(SECONDS, fps)
        if last <= cut then return REVERSED end
        local clips = clips_between(cut, last)
        if not clips then return NOT_AT_CUTS end
        -- Resolve closes up by the length of the clips, so an empty space would stay behind.
        local filled = 0
        for _, clip in ipairs(clips) do filled = filled + clip:GetEnd() - clip:GetStart() end
        if CLOSE_GAP and filled < last - cut then return HOLE_INSIDE end
        local tracks = lock_others(clips)
        return tracks and delete_clips(clips, tracks) or LOCKED
    end
    if ACTION == "cut" and starts_at(cut) then return ALREADY_CUT end
    local clip
    for _, item in ipairs(timeline:GetItemListInTrack("video", TRACK) or {}) do
        if item:GetStart() <= cut and cut < item:GetEnd() then clip = item end
    end
    if not clip then return NO_CLIP end
    if ACTION == "zoom" or ACTION == "zoom back" then return zoom(clip) end

    local first_frame = clip:GetStart()
    if ACTION ~= "cut" and ACTION ~= "delete" then
        if REMOVE then
            local length = math.floor(REMOVE * fps + 0.5)
            cut = ACTION == "trim start" and first_frame + length or clip:GetEnd() - length
            offset = cut - timeline:GetStartFrame()
        end
        if cut <= first_frame or cut >= clip:GetEnd() then return BAD_TRIM end
        if not edges_match(clip) then return UNEVEN end
        for _, linked in ipairs(clip:GetLinkedItems() or {}) do
            if cut <= linked:GetStart() or cut >= linked:GetEnd() then return UNEVEN end
        end
    end

    local tracks = lock_others({clip})
    if not tracks then return LOCKED end
    if ACTION == "delete" then return delete_clips({clip}, tracks) end

    local timecode = move_playhead(offset, fps)
    if not timecode then return FAILED end
    show(READY)
    for _ = 1, 60 do
        if ACTION == "cut" then
            if starts_at(cut) then return DONE end
        elseif cut_everywhere(cut, tracks) then
            local piece = starts_at(ACTION == "trim start" and first_frame or cut)
            -- The cut is already made, so any problem now must not read as "nothing was changed".
            return delete_clips({piece}, tracks) == DONE and DONE or FAILED
        end
        -- Hold the playhead in place in case the user moves it.
        if timeline:GetCurrentTimecode() ~= timecode then timeline:SetCurrentTimecode(timecode) end
        bmd.wait(0.05)
    end
    return FAILED
end

show(RUNNING)
local known, before = pcall(state)  -- If it cannot be read, the edit still goes on, and just cannot be undone here.
local tracks = 0
for _, kind in ipairs({"video", "audio", "subtitle"}) do tracks = tracks + timeline:GetTrackCount(kind) end
local ok, status = pcall(ACTION == "undo" and undo or edit)
for _, track in ipairs(locked) do timeline:SetTrackLock(track[1], track[2], false) end
local read, after = pcall(state)
if ok and status == DONE and known and read and ACTION ~= "undo" then
    -- At most a lock and an unlock for each track, four settings or three steps for each cut or title, and a new track.
    local most_steps = 2 * tracks + 4 * math.max(1, #(TIMES or TITLES or {})) + 1
    fusion:SetData(KEY, {timeline = timeline:GetUniqueId(), before = before, after = after, most_steps = most_steps})
end
show(ok and status or FAILED)
timeline:ClearMarkInOut()
for kind, range in pairs(old_range) do
    if range["in"] and range["out"] then timeline:SetMarkInOut(range["in"], range["out"], kind) end
end
