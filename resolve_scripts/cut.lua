-- Makes one cut in the open timeline. live.py fills in SECONDS and TRACK, runs
-- this from Workspace > Scripts, then presses Timeline > Razor when told to.
--
-- Menu scripts cannot send text back. So each step is shown as a very short
-- In/Out range, whose length in frames live.py reads above the timeline. The
-- numbers match STATUS in live.py. The user's own range is put back at the end.
local SECONDS, TRACK = --[[SECONDS]], --[[TRACK]]
local RUNNING, READY, DONE, NO_CLIP, ALREADY_CUT, LOCKED, DROP_FRAME, FAILED = 2, 3, 4, 5, 6, 7, 8, 9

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

local function starts_at(frame)
    for _, clip in ipairs(timeline:GetItemListInTrack("video", TRACK) or {}) do
        if clip:GetStart() == frame then return true end
    end
    return false
end

local function make_cut()
    local first = timeline:GetStartTimecode()
    -- Drop-frame timecode skips numbers, so the sums below would be wrong.
    if first:find(";") then return DROP_FRAME end
    local fps = math.floor(tonumber(timeline:GetSettings().timelineFrameRate) + 0.5)
    local offset = math.floor(SECONDS * fps + 0.5)
    local cut = timeline:GetStartFrame() + offset

    if timeline:GetIsTrackLocked("video", TRACK) then return LOCKED end
    if starts_at(cut) then return ALREADY_CUT end
    local clip
    for _, item in ipairs(timeline:GetItemListInTrack("video", TRACK) or {}) do
        if item:GetStart() < cut and cut < item:GetEnd() then clip = item end
    end
    if not clip then return NO_CLIP end

    -- Razor cuts every unlocked track, so lock all but this clip and its own sound.
    local keep = {["video" .. TRACK] = true}
    for _, linked in ipairs(clip:GetLinkedItems() or {}) do
        local place = linked:GetTrackTypeAndIndex()
        keep[place[1] .. place[2]] = true
    end
    for _, kind in ipairs({"video", "audio", "subtitle"}) do
        for index = 1, timeline:GetTrackCount(kind) do
            if not keep[kind .. index] and not timeline:GetIsTrackLocked(kind, index) then
                locked[#locked + 1] = {kind, index}
                timeline:SetTrackLock(kind, index, true)
            end
        end
    end

    local h, m, s, f = first:match("(%d+):(%d+):(%d+):(%d+)")
    local frames = ((h * 60 + m) * 60 + s) * fps + f + offset
    local seconds = math.floor(frames / fps)
    local timecode = string.format("%02d:%02d:%02d:%02d", math.floor(seconds / 3600),
        math.floor(seconds / 60) % 60, seconds % 60, frames % fps)
    timeline:SetCurrentTimecode(timecode)
    if timeline:GetCurrentTimecode() ~= timecode then return FAILED end
    show(READY)
    for _ = 1, 60 do
        if starts_at(cut) then return DONE end
        -- Hold the playhead in place in case the user moves it.
        if timeline:GetCurrentTimecode() ~= timecode then timeline:SetCurrentTimecode(timecode) end
        bmd.wait(0.05)
    end
    return FAILED
end

show(RUNNING)
local ok, status = pcall(make_cut)
for _, track in ipairs(locked) do timeline:SetTrackLock(track[1], track[2], false) end
show(ok and status or FAILED)
timeline:ClearMarkInOut()
for kind, range in pairs(old_range) do
    if range["in"] and range["out"] then timeline:SetMarkInOut(range["in"], range["out"], kind) end
end
