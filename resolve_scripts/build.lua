-- Imports a timeline file that build.py wrote, as a new timeline. Then it adds the titles
-- and sets the blend modes, which such a file cannot hold in a way scripts can use. It never changes a timeline that already exists.
-- build.py fills in the values below. Status numbers are shown as in edit.lua, on
-- whichever timeline is open, and match those in live.py.
local NAME, FILE, NEW_PROJECT = --[[NAME]], --[[FILE]], --[[NEW_PROJECT]]
local FPS, WIDTH, HEIGHT = --[[FPS]], --[[WIDTH]], --[[HEIGHT]]
-- Each clip and title: track, first frame, end frame, blend. A title goes on with its text, font, style, size, x and y.
local ITEMS = --[[ITEMS]]
local RUNNING, DONE, FAILED = 2, 4, 9
local NAME_TAKEN, PROJECT_TAKEN, NOT_IMPORTED = 18, 19, 20

local manager = resolve:GetProjectManager()
local project = manager:GetCurrentProject()
local timeline = project and project:GetCurrentTimeline()

local function show(status, seconds)
    if not timeline then return end
    timeline:SetMarkInOut(0, status - 1)
    bmd.wait(seconds or 0.3)
end

local function build()
    if NEW_PROJECT then
        for _, name in ipairs(manager:GetProjectListInCurrentFolder()) do
            if name == NEW_PROJECT then return PROJECT_TAKEN end
        end
        -- Opening another project closes this one, so keep the user's latest work first.
        manager:SaveProject()
        local made = manager:CreateProject(NEW_PROJECT)
        if not made then return FAILED end
        project, timeline = made, nil
        project:SetSetting("timelineResolutionWidth", tostring(WIDTH))
        project:SetSetting("timelineResolutionHeight", tostring(HEIGHT))
        project:SetSetting("timelineFrameRate", tostring(FPS))
    end
    for index = 1, project:GetTimelineCount() do
        if project:GetTimelineByIndex(index):GetName() == NAME then return NAME_TAKEN end
    end
    local new = project:GetMediaPool():ImportTimelineFromFile(FILE, {timelineName = NAME, importSourceClips = true})
    if not new then return NOT_IMPORTED end
    return DONE, new
end

local old_range = timeline and timeline:GetMarkInOut() or {}
show(RUNNING)
local ok, status, new = pcall(build)
-- In a new project the old timeline is closed, so there is nothing to put back.
if timeline then
    if not new then show(ok and status or FAILED) end
    timeline:ClearMarkInOut()
    for kind, range in pairs(old_range) do
        if range["in"] and range["out"] then timeline:SetMarkInOut(range["in"], range["out"], kind) end
    end
end
if not new then return end

project:SetCurrentTimeline(new)
resolve:OpenPage("edit")
timeline = new

local function timecode(frames)
    local seconds = math.floor(frames / FPS)
    return string.format("%02d:%02d:%02d:%02d", math.floor(seconds / 3600), math.floor(seconds / 60) % 60,
        seconds % 60, frames % FPS)
end

-- Resolve can only insert a title at the playhead, where it pushes other clips along.
-- So each one is made after the end of everything, and then moved to its place.
local function add_title(item)
    local track, first, last, _, text, font, style, size, x, y = unpack(item)
    while new:GetTrackCount("video") < track do new:AddTrack("video") end
    new:SetCurrentTimecode(timecode(new:GetEndFrame() + FPS))
    local title = new:InsertFusionTitleIntoTimeline("Text+")
    if not title then return false end
    title:SetRightOffset(title:GetRightOffset() + title:GetDuration() - (last - first))
    local tool = title:GetFusionCompByIndex(1):FindTool("Template")
    tool.StyledText, tool.Font, tool.Style, tool.Size = text, font, style, size
    if x ~= 0 then title:SetProperty("Pan", x) end
    if y ~= 0 then title:SetProperty("Tilt", y) end
    return new:MoveItems({title}, {trackIndex = track, startFrame = new:GetStartFrame() + first})
end

local function finish()
    for _, item in ipairs(ITEMS) do
        if item[5] and not add_title(item) then return FAILED end
    end
    new:SetCurrentTimecode(new:GetStartTimecode())
    local zero, found, wanted = new:GetStartFrame(), {}, 0
    for track = 1, new:GetTrackCount("video") do
        for _, clip in ipairs(new:GetItemListInTrack("video", track) or {}) do
            found[track .. " " .. (clip:GetStart() - zero) .. " " .. (clip:GetEnd() - zero)] = clip
            wanted = wanted + 1
        end
    end
    if wanted ~= #ITEMS then return FAILED end
    local modes = {shape = resolve.COMPOSITE_ALPHA, inside = resolve.COMPOSITE_FOREGROUND}
    for _, item in ipairs(ITEMS) do
        local clip = found[item[1] .. " " .. item[2] .. " " .. item[3]]
        if not clip then return FAILED end
        local mode = modes[item[4]]
        if mode and not clip:SetProperty("CompositeMode", mode) then return FAILED end
    end
    return DONE
end

local fine, result = pcall(finish)
show(fine and result or FAILED, 1.5)
new:ClearMarkInOut()
