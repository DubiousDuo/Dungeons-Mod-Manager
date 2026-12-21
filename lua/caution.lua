-- MissionCaution: installed by Dungeons Mod Manager. Puts "Proceed with caution" over the diamonds of the missions that
-- turned-on mods change, naming the mods. Nothing is blocked. The list is warnings.txt (beside enabled.txt), one mission
-- a line: "mission number|mod names". The manager writes it before the game starts.
-- Hooks and a new-object notice only: no key binds, no loops, no timers. What happens is written to log.txt.

local folder = (debug.getinfo(1, "S").source:sub(2):gsub("Scripts[/\\]+main%.lua$", ""))
local MARKER_NAME = "UMG_MissionMarker_C"
local MARKER = "/Game/UI/MissionSelectMap/Marker/UMG_MissionMarker." .. MARKER_NAME

local wanted, count = {}, 0
local file = io.open(folder .. "warnings.txt", "r")
if file then
    for line in file:lines() do
        local number, who = line:match("^(%d+)|([^\r\n]+)")
        if number then
            wanted[tonumber(number)] = who
            count = count + 1
        end
    end
    file:close()
end

local lines = 0
local function say(text)
    print("[MissionCaution] " .. text .. "\n")
    if lines > 200 then return end
    local log = io.open(folder .. "log.txt", lines == 0 and "w" or "a")
    if log then
        log:write(os.date("%H:%M:%S "), text, "\n")
        log:close()
    end
    lines = lines + 1
end

local labels = {}       -- marker's full name -> the text block we put on it

local function valid(object)
    return object and object.IsValid and object:IsValid()
end

-- the look of the text; each is tried on its own, so one that this game refuses does not stop the rest
local function dress(text)
    pcall(function() text:SetJustification(1) end)
    pcall(function() text:SetColorAndOpacity({ SpecifiedColor = { R = 1.0, G = 0.0, B = 0.0, A = 1.0 }, ColorUseRule = 0 }) end)
    pcall(function() text:SetShadowColorAndOpacity({ R = 0, G = 0, B = 0, A = 0 }) end)     -- the outline does its job
    pcall(function() text.Font.Size = 14 end)
    -- set on the font before the text is put on screen, so it is there when the text is first drawn
    local outlined, problem = pcall(function()
        text.Font.OutlineSettings.OutlineSize = 2
        local colour = text.Font.OutlineSettings.OutlineColor
        colour.R, colour.G, colour.B, colour.A = 0.0, 0.0, 0.0, 1.0
    end)
    if not outlined then say("could not outline the text: " .. tostring(problem)) end
end

local function label(marker)
    if not valid(marker) then return end
    local number = tonumber(tostring(marker.LevelName))
    if not number then return end
    local who = wanted[number]
    local key = marker:GetFullName()
    local text = labels[key]
    if text and not valid(text) then text = nil end
    if not who then
        if text then text:SetVisibility(1) end      -- collapsed: the marker now shows another mission
        return
    end
    if not text then
        local canvas = marker.WholeMarker
        if not valid(canvas) then return say("mission " .. number .. ": the diamond has no place for the warning") end
        text = StaticConstructObject(StaticFindObject("/Script/UMG.TextBlock"), canvas)
        dress(text)
        local slot = canvas:AddChildToCanvas(text)
        pcall(function() slot:SetAnchors({ Minimum = { X = 0.5, Y = 0 }, Maximum = { X = 0.5, Y = 0 } }) end)
        slot:SetAlignment({ X = 0.5, Y = 1 })
        slot:SetAutoSize(true)
        slot:SetPosition({ X = 0, Y = 0 })
        slot:SetZOrder(200)
        labels[key] = text
        say("mission " .. number .. ": warning put on its diamond (" .. who .. ")")
    end
    text:SetText(FText("Proceed with caution\n" .. who))
    text:SetVisibility(3)                           -- seen, but clicks go through to the diamond
end

local function guarded(marker)
    local fine, trouble = pcall(label, marker)
    if not fine then say("could not mark a diamond: " .. tostring(trouble)) end
end

local hooked = false
local function watch()
    if hooked then return end
    for _, name in ipairs({ "OnUpdateGraphics", "OnMissionStateUpdated" }) do
        local ok, problem = pcall(RegisterHook, MARKER .. ":" .. name, function(context) guarded(context:get()) end)
        if ok then hooked = true end
        say((ok and "watching " or "could not watch ") .. name .. (ok and "" or ": " .. tostring(problem)))
    end
end

if count == 0 then
    say("no warnings listed: doing nothing")
    return
end

NotifyOnNewObject("/Script/UMG.UserWidget", function(widget)
    if hooked then return end
    local ok, name = pcall(function() return widget:GetClass():GetFName():ToString() end)
    if ok and name == MARKER_NAME then watch() end
end)

-- the map may already be open, when the mods load late
pcall(function()
    local open = FindAllOf(MARKER_NAME)
    if open then
        watch()
        for _, marker in ipairs(open) do guarded(marker) end
    end
end)
say("ready: " .. count .. " missions to warn about")
