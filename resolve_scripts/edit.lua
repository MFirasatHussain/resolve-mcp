-- Makes one edit in the open timeline: ACTION is "cut", "delete", "trim start" or
-- "trim end". live.py fills in the values below and runs this from Workspace > Scripts.
-- For a cut or a trim it then presses Timeline > Razor when told to.
--
-- Menu scripts cannot send text back. So each step is shown as a very short
-- In/Out range, whose length in frames live.py reads above the timeline. The
-- numbers match those in live.py. The user's own range is put back at the end.
-- CLIP picks a clip by its place instead of a time: 1 is the first, -1 the last, or
-- "middle", "earlier middle" or "later middle". It is nil when SECONDS is used.
local ACTION, SECONDS, TRACK, CLOSE_GAP = --[[ACTION]], --[[SECONDS]], --[[TRACK]], --[[CLOSE_GAP]]
local CLIP = --[[CLIP]]
local RUNNING, READY, DONE, NO_CLIP, ALREADY_CUT, LOCKED, DROP_FRAME, FAILED, OVERLAP = 2, 3, 4, 5, 6, 7, 8, 9, 10
local TOO_FEW, TWO_MIDDLES = 11, 12
-- How much to trim off. With nil, SECONDS is where the clip should start or end.
local REMOVE = --[[REMOVE]]
local BAD_TRIM, UNEVEN = 13, 14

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

-- Lock all but this clip's track and its linked sound's, so the edit leaves the
-- others whole. Returns the kept tracks, or nil if the user had locked one of those.
local function lock_others(clip)
    local keep = {["video" .. TRACK] = {"video", TRACK}}
    for _, linked in ipairs(clip:GetLinkedItems() or {}) do
        local place = linked:GetTrackTypeAndIndex()
        keep[place[1] .. place[2]] = {place[1], place[2]}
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
local function gap_is_clean(clip, tracks, gone)
    for _, track in pairs(tracks) do
        for _, item in ipairs(timeline:GetItemListInTrack(track[1], track[2]) or {}) do
            local first, last = item:GetStart(), item:GetEnd()
            if gone[item:GetUniqueId()] then
                if first < clip:GetStart() or last > clip:GetEnd() then return false end
            elseif first < clip:GetEnd() and last > clip:GetStart() then
                return false
            end
        end
    end
    return true
end

local function delete_clip(clip, tracks)
    local items, gone = {clip}, {[clip:GetUniqueId()] = true}
    for _, linked in ipairs(clip:GetLinkedItems() or {}) do
        items[#items + 1] = linked
        gone[linked:GetUniqueId()] = true
    end
    if CLOSE_GAP and not gap_is_clean(clip, tracks, gone) then return OVERLAP end
    local length = CLOSE_GAP and clip:GetEnd() - clip:GetStart() or 0
    local expected = layout(tracks, gone, clip:GetEnd(), length)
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

local function edit()
    local first = timeline:GetStartTimecode()
    -- Drop-frame timecode skips numbers, so the sums below would be wrong.
    if first:find(";") then return DROP_FRAME end
    local fps = math.floor(tonumber(timeline:GetSettings().timelineFrameRate) + 0.5)
    local offset = math.floor(SECONDS * fps + 0.5)
    local cut = timeline:GetStartFrame() + offset

    if timeline:GetIsTrackLocked("video", TRACK) then return LOCKED end
    if CLIP then
        local clip, problem = clip_by_place()
        if not clip then return problem end
        local tracks = lock_others(clip)
        return tracks and delete_clip(clip, tracks) or LOCKED
    end
    if ACTION == "cut" and starts_at(cut) then return ALREADY_CUT end
    local clip
    for _, item in ipairs(timeline:GetItemListInTrack("video", TRACK) or {}) do
        if item:GetStart() <= cut and cut < item:GetEnd() then clip = item end
    end
    if not clip then return NO_CLIP end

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

    local tracks = lock_others(clip)
    if not tracks then return LOCKED end
    if ACTION == "delete" then return delete_clip(clip, tracks) end

    local h, m, s, f = first:match("(%d+):(%d+):(%d+):(%d+)")
    local frames = ((h * 60 + m) * 60 + s) * fps + f + offset
    local seconds = math.floor(frames / fps)
    local timecode = string.format("%02d:%02d:%02d:%02d", math.floor(seconds / 3600),
        math.floor(seconds / 60) % 60, seconds % 60, frames % fps)
    timeline:SetCurrentTimecode(timecode)
    if timeline:GetCurrentTimecode() ~= timecode then return FAILED end
    show(READY)
    for _ = 1, 60 do
        if ACTION == "cut" then
            if starts_at(cut) then return DONE end
        elseif cut_everywhere(cut, tracks) then
            local piece = starts_at(ACTION == "trim start" and first_frame or cut)
            -- The cut is already made, so any problem now must not read as "nothing was changed".
            return delete_clip(piece, tracks) == DONE and DONE or FAILED
        end
        -- Hold the playhead in place in case the user moves it.
        if timeline:GetCurrentTimecode() ~= timecode then timeline:SetCurrentTimecode(timecode) end
        bmd.wait(0.05)
    end
    return FAILED
end

show(RUNNING)
local ok, status = pcall(edit)
for _, track in ipairs(locked) do timeline:SetTrackLock(track[1], track[2], false) end
show(ok and status or FAILED)
timeline:ClearMarkInOut()
for kind, range in pairs(old_range) do
    if range["in"] and range["out"] then timeline:SetMarkInOut(range["in"], range["out"], kind) end
end
