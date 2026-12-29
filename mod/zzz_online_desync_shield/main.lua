-- Online Desync Shield v2.2
-- Companion patch mod + Co-op Checkpoint Save & Restore for Repentance+ online co-op (Isaac-Online-Modded).
-- Folder prefix "zzz_" ensures it loads after !!mod config menu, EID, russkiy_perevod, and stats-plus.
-- Must be installed and enabled on ALL players' clients.

local Shield = RegisterMod("Online Desync Shield", 1)
local game = Game()

local okJson, json = pcall(require, "json")
if not okJson then
    json = nil
end

local LOG_PREFIX = "[DesyncShield] "
local STATUS = {
    statsTearCap = "N/A",
    statsSpawn = "N/A",
    mcm = "N/A",
    eid = "N/A",
    rng = "OK",
    ckpt = json and "OK" or "NO_JSON",
}

local function log(msg)
    Isaac.DebugString(LOG_PREFIX .. tostring(msg))
end

local function isMultiplayerRun()
    local ok, num = pcall(function()
        return Game():GetNumPlayers()
    end)
    return ok and num and num > 1
end

-- Toast / banner state (purely read-only rendering, zero gameplay state mutation)
local toastText = nil
local toastUntilFrame = -1
local toastR, toastG, toastB = 1.0, 0.45, 0.35
local lastHoldRToastFrame = -999
local lastMcmToastFrame = -999
local lastEidToastFrame = -999

local function showToast(msg, durationFrames, r, g, b)
    local ok, f = pcall(function()
        return Game():GetFrameCount()
    end)
    if not ok then
        return
    end
    toastText = msg
    toastUntilFrame = f + (durationFrames or 75) -- ~2.5s at 30 logic frames/sec
    toastR = r or 1.0
    toastG = g or 0.45
    toastB = b or 0.35
end

local function showRateLimitedToast(msg, lastFrame, cooldownFrames, r, g, b)
    local ok, f = pcall(function()
        return Game():GetFrameCount()
    end)
    if not ok then
        return lastFrame
    end
    if f - lastFrame >= (cooldownFrames or 60) then
        showToast(msg, 75, r, g, b)
        return f
    end
    return lastFrame
end

local function safeEnum(tbl, key)
    if not tbl then
        return nil
    end
    local ok, val = pcall(function()
        return tbl[key]
    end)
    if ok then
        return val
    end
    return nil
end

-- ============================================================================
-- Patch 1A: Neutralize Stats+ computeTearCap (AddCollectible(1) save mutation)
-- Source: stats-plus/lua_modules/@isaac-stats-plus/essentials-addon/dist/
--         providers/tearCapProvider/createTearCapProvider.lua (lines 67-92)
-- ============================================================================
local TEAR_CAP_ITEMS = {
    { key = "COLLECTIBLE_CAPRICORN", bonus = 0.5 },
    { key = "COLLECTIBLE_MOMS_PERFUME", bonus = 0.5 },
    { key = "COLLECTIBLE_PISCES", bonus = 0.5 },
    { key = "COLLECTIBLE_CRICKETS_BODY", bonus = 0.5 },
    { key = "COLLECTIBLE_GUILLOTINE", bonus = 0.5 },
}

local function computeReadOnlyTearCap(player)
    if player == nil then
        return "UNKNOWN"
    end

    local rockBottom = safeEnum(CollectibleType, "COLLECTIBLE_ROCK_BOTTOM")
    if rockBottom and player:HasCollectible(rockBottom) then
        return "UNKNOWN"
    end

    local capTears = 5.0

    for _, entry in ipairs(TEAR_CAP_ITEMS) do
        local id = safeEnum(CollectibleType, entry.key)
        if id then
            local ok, count = pcall(function()
                return player:GetCollectibleNum(id)
            end)
            if ok and count and count > 0 then
                capTears = capTears + entry.bonus * count
            end
        end
    end

    local cancerId = safeEnum(TrinketType, "TRINKET_CANCER")
    if cancerId then
        local ok, mult = pcall(function()
            return player:GetTrinketMultiplier(cancerId)
        end)
        if ok and mult and mult > 0 then
            capTears = capTears + 1.0 * mult
        end
    end

    local capDelay = math.max(0.0, (30.0 / capTears) - 1.0)
    if player.MaxFireDelay <= capDelay + 0.001 then
        return "MAX"
    end
    return capDelay
end

local function patchComputableDefinitionTable(modDef, sourceTag)
    local cls = modDef and modDef.ComputableDefinition
    local proto = cls and cls.prototype
    if not (proto and type(proto.compute) == "function") then
        return false
    end
    if proto.__desyncShieldPatched then
        STATUS.statsTearCap = "OK"
        return true
    end

    local origCompute = proto.compute
    proto.compute = function(self, resolvedComputables, args)
        if self and self.name == "computeTearCap" then
            local player = args and args[1]
            local ok, result = pcall(computeReadOnlyTearCap, player)
            if ok then
                return result
            end
            return "UNKNOWN"
        end
        return origCompute(self, resolvedComputables, args)
    end
    proto.__desyncShieldPatched = true
    STATUS.statsTearCap = "OK"
    log("Patched Stats+ ComputableDefinition.prototype.compute via " .. tostring(sourceTag) .. " (computeTearCap -> read-only)")
    return true
end

local function patchStatsPlusTearCap()
    if STATUS.statsTearCap == "OK" then
        return
    end
    if package and package.loaded then
        local modDef = package.loaded["entities.extension.provider.computable.ComputableDefinition"]
        if modDef and patchComputableDefinitionTable(modDef, "package.loaded") then
            return
        end
        STATUS.statsTearCap = "MISS"
        return
    end
    STATUS.statsTearCap = "WAIT"
end

-- ============================================================================
-- Patch 1B: Neutralize Stats+ GameService.onPostGameStarted
--           (removes Isaac.Spawn(6, 11, 0) Donation Machine probe)
-- Source: stats-plus/services/GameService.lua (lines 46-57)
-- ============================================================================
local function patchGameServiceTable(gsMod, containerMod, sourceTag)
    local GameService = gsMod and gsMod.GameService
    if not (GameService and GameService.prototype) then
        return false
    end
    if not GameService.prototype.__desyncShieldPatched then
        GameService.prototype.onPostGameStarted = function(self)
            self.achievementsEnabled = true
        end
        GameService.prototype.__desyncShieldPatched = true
        log("Patched Stats+ GameService.prototype via " .. tostring(sourceTag) .. " (removed Donation Machine spawn)")
    end

    local container = containerMod and containerMod.APPLICATION_CONTAINER
    if container and type(container.resolve) == "function" then
        local ok, gs = pcall(function()
            return container:resolve(GameService)
        end)
        if ok and gs then
            if gs.modCallbackService and gs.onPostGameStartedListener then
                pcall(function()
                    gs.modCallbackService:removeCallback(ModCallbacks.MC_POST_GAME_STARTED, gs.onPostGameStartedListener)
                end)
            end
            gs.onPostGameStarted = function(self)
                self.achievementsEnabled = true
            end
            gs.onPostGameStartedListener = function()
                gs.achievementsEnabled = true
            end
            gs.achievementsEnabled = true
            log("Patched Stats+ GameService singleton via " .. tostring(sourceTag))
        end
    end

    STATUS.statsSpawn = "OK"
    return true
end

local function patchStatsPlusGameService()
    if STATUS.statsSpawn == "OK" then
        return
    end
    if package and package.loaded then
        local gsMod = package.loaded["services.GameService"]
        local containerMod = package.loaded["app.APPLICATION_CONTAINER"]
        if gsMod and patchGameServiceTable(gsMod, containerMod, "package.loaded") then
            return
        end
        STATUS.statsSpawn = "MISS"
        return
    end
    STATUS.statsSpawn = "WAIT"
end

-- ============================================================================
-- Patch 1C: Intercept global require() (works WITHOUT --luadebug!)
-- Since "Online Desync Shield" loads before "Stats+", wrapping require()
-- catches ComputableDefinition and GameService the instant Stats+ loads them.
-- ============================================================================
local function installRequireHook()
    if _G.__desyncShieldRequirePatched then
        return
    end
    if type(_G.require) ~= "function" then
        log("WARNING: global require() not found; Stats+ require hook unavailable")
        return
    end
    local origRequire = _G.require
    _G.require = function(modname, ...)
        local r1, r2 = origRequire(modname, ...)
        if type(modname) == "string" and type(r1) == "table" then
            if r1.ComputableDefinition or modname:sub(-20) == "ComputableDefinition" then
                pcall(patchComputableDefinitionTable, r1, "require")
            end
            if r1.GameService or modname:sub(-11) == "GameService" then
                pcall(patchGameServiceTable, r1, nil, "require")
            end
        end
        return r1, r2
    end
    _G.__desyncShieldRequirePatched = true
    log("Installed global require() hook for Stats+ (no --luadebug needed)")
end

-- ============================================================================
-- Patch 2: Lock Mod Config Menu during multiplayer runs
-- Source: !!mod config menu/scripts/modconfig.lua (lines 1598-1615, 2911, 2959-2970)
-- Opening MCM locally sets player.Velocity = vecZero and ControlsEnabled = false.
-- ============================================================================
local function patchModConfigMenu()
    if not ModConfigMenu then
        STATUS.mcm = "MISS"
        return
    end

    if type(ModConfigMenu.OpenConfigMenu) == "function" and not ModConfigMenu.__desyncShieldOpenPatched then
        local origOpen = ModConfigMenu.OpenConfigMenu
        ModConfigMenu.OpenConfigMenu = function(...)
            if isMultiplayerRun() then
                ModConfigMenu.IsVisible = false
                lastMcmToastFrame = showRateLimitedToast("MCM blocked in Co-op (prevents desync)", lastMcmToastFrame, 60)
                return
            end
            return origOpen(...)
        end
        ModConfigMenu.__desyncShieldOpenPatched = true
    end

    if type(ModConfigMenu.ToggleConfigMenu) == "function" and not ModConfigMenu.__desyncShieldTogglePatched then
        local origToggle = ModConfigMenu.ToggleConfigMenu
        ModConfigMenu.ToggleConfigMenu = function(...)
            if isMultiplayerRun() then
                ModConfigMenu.IsVisible = false
                lastMcmToastFrame = showRateLimitedToast("MCM blocked in Co-op (prevents desync)", lastMcmToastFrame, 60)
                return
            end
            return origToggle(...)
        end
        ModConfigMenu.__desyncShieldTogglePatched = true
    end

    if type(ModConfigMenu.InputAction) == "function" and not ModConfigMenu.__desyncShieldInputPatched then
        local origInput = ModConfigMenu.InputAction
        local wrappedInput = function(...)
            if isMultiplayerRun() then
                return nil
            end
            return origInput(...)
        end
        if ModConfigMenu.Mod then
            pcall(function()
                ModConfigMenu.Mod:RemoveCallback(ModCallbacks.MC_INPUT_ACTION, origInput)
                ModConfigMenu.Mod:AddCallback(ModCallbacks.MC_INPUT_ACTION, wrappedInput)
            end)
        end
        ModConfigMenu.InputAction = wrappedInput
        ModConfigMenu.__desyncShieldInputPatched = true
    end

    if type(ModConfigMenu.PostRender) == "function" and not ModConfigMenu.__desyncShieldRenderPatched then
        local origRender = ModConfigMenu.PostRender
        local wrappedRender = function(...)
            if isMultiplayerRun() and ModConfigMenu.IsVisible then
                ModConfigMenu.IsVisible = false
                lastMcmToastFrame = showRateLimitedToast("MCM blocked in Co-op (prevents desync)", lastMcmToastFrame, 60)
            end
            return origRender(...)
        end
        if ModConfigMenu.Mod then
            pcall(function()
                ModConfigMenu.Mod:RemoveCallback(ModCallbacks.MC_POST_RENDER, origRender)
                ModConfigMenu.Mod:AddCallback(ModCallbacks.MC_POST_RENDER, wrappedRender)
            end)
        end
        ModConfigMenu.PostRender = wrappedRender
        ModConfigMenu.__desyncShieldRenderPatched = true
    end

    STATUS.mcm = "LOCK"
    log("Patched ModConfigMenu (locked during multiplayer runs)")
end

-- ============================================================================
-- Patch 3: Guard External Item Descriptions (EID) Bag of Crafting search
-- Source: external item descriptions/features/eid_bagofcrafting_search.lua (line 94)
-- ============================================================================
local function patchEID()
    if not EID then
        STATUS.eid = "MISS"
        return
    end

    if type(EID.BoCSBlockInputAction) == "function" and not EID.__desyncShieldBlockPatched then
        local origBlock = EID.BoCSBlockInputAction
        EID.BoCSBlockInputAction = function(...)
            if isMultiplayerRun() then
                return nil
            end
            return origBlock(...)
        end
        EID.__desyncShieldBlockPatched = true
    end

    if type(EID.BoCSSetSearchInputEnabled) == "function" and not EID.__desyncShieldSearchPatched then
        local origSetSearch = EID.BoCSSetSearchInputEnabled
        EID.BoCSSetSearchInputEnabled = function(self, newState, force)
            if isMultiplayerRun() and newState then
                lastEidToastFrame = showRateLimitedToast("EID BoC Search blocked in Co-op", lastEidToastFrame, 60)
                return origSetSearch(self, false, true)
            end
            return origSetSearch(self, newState, force)
        end
        EID.__desyncShieldSearchPatched = true
    end

    STATUS.eid = "OK"
    log("Patched EID (BoC search input guarded in multiplayer)")
end

-- ============================================================================
-- Patch 4: Deterministic math.random / math.randomseed during active runs
-- Covers external item descriptions/features/eid_bagofcrafting.lua (line 684)
-- and any other mod calling Lua math.random() instead of Isaac RNG().
-- ============================================================================
local origMathRandom = math.random
local origMathRandomSeed = math.randomseed
local detRng = RNG()
local detRngSeededForRun = nil

local function getCurrentStartSeed()
    local ok, seed = pcall(function()
        return Game():GetSeeds():GetStartSeed()
    end)
    if ok and seed and seed ~= 0 then
        return seed
    end
    return nil
end

local function ensureDetRngSeeded()
    local seed = getCurrentStartSeed()
    if not seed then
        return false
    end
    if detRngSeededForRun ~= seed then
        detRng:SetSeed(seed, 35)
        detRngSeededForRun = seed
    end
    return true
end

math.random = function(m, n)
    if not ensureDetRngSeeded() then
        if m == nil then
            return origMathRandom()
        elseif n == nil then
            return origMathRandom(m)
        else
            return origMathRandom(m, n)
        end
    end

    if m == nil then
        return detRng:RandomFloat()
    elseif n == nil then
        local upper = math.floor(m)
        if upper < 1 then
            return origMathRandom(m)
        end
        return detRng:RandomInt(upper) + 1
    else
        local low = math.floor(m)
        local high = math.floor(n)
        if high < low then
            return origMathRandom(m, n)
        end
        return low + detRng:RandomInt(high - low + 1)
    end
end

math.randomseed = function(x)
    if ensureDetRngSeeded() then
        local seed = math.floor(math.abs(tonumber(x) or 1)) % 4294967295
        if seed == 0 then
            seed = 1
        end
        detRng:SetSeed(seed, 35)
        return
    end
    return origMathRandomSeed(x)
end

-- ============================================================================
-- Patch 5: Block accidental Hold R (ACTION_RESTART) during multiplayer runs
-- ============================================================================
local function onInputAction(_, _, inputHook, buttonAction)
    if not isMultiplayerRun() then
        return nil
    end

    if buttonAction == ButtonAction.ACTION_RESTART then
        if inputHook == InputHook.IS_ACTION_PRESSED or inputHook == InputHook.IS_ACTION_TRIGGERED then
            if Input.IsActionTriggered(ButtonAction.ACTION_RESTART, 0) or Input.IsActionPressed(ButtonAction.ACTION_RESTART, 0) then
                lastHoldRToastFrame = showRateLimitedToast("Hold R blocked in Co-op - restart via Lobby", lastHoldRToastFrame, 90)
            end
            return false
        elseif inputHook == InputHook.GET_ACTION_VALUE then
            return 0
        end
    end

    return nil
end

Shield:AddCallback(ModCallbacks.MC_INPUT_ACTION, onInputAction)

-- ============================================================================
-- Patch 6: Deterministic Co-op Checkpoint Save & Synchronous Restore
-- Saves exact build, actives/charges, held & smelted trinkets, cards/pills,
-- hearts, resources, and current floor on both PCs automatically after leaving
-- the starting room of Floor 1. Stand BOTH players in the top-left corner of
-- Floor 1 Start Room for 2 seconds in a new lobby to restore identically.
-- ============================================================================
local CHECKPOINT_VERSION = 1
local TRINKET_GOLDEN_FLAG = 32768 -- 0x8000
local PILL_GIANT_FLAG = 2048 -- 0x800
local PILL_COLOR_COUNT = 13 -- standard pill colors 1..13 (excludes PILL_GOLD = 14)
local RESTORE_ZONE = { minX = 60, maxX = 195, minY = 145, maxY = 245 }
local RESTORE_HOLD_TICKS = 60 -- 2.0s at 30 logic ticks/sec
local AUTO_SAVE_COOLDOWN = 300 -- 10s throttle on room transitions

local TRACKED_GAME_FLAGS = {
    5,  -- STATE_DEVILROOM_SPAWNED
    6,  -- STATE_DEVILROOM_VISITED
    7,  -- STATE_BOOK_REVELATIONS_USED
    8,  -- STATE_BOOK_PICKED_UP
    25, -- STATE_URIEL_SPAWNED
    26, -- STATE_GABRIEL_SPAWNED
    27, -- STATE_FALLEN_SPAWNED
    29, -- STATE_KRAMPUS_SPAWNED
    30, -- STATE_DONATION_SLOT_BLOWN
    31, -- STATE_SHOPKEEPER_KILLED
    33, -- STATE_BOSSRUSH_DONE
}
do
    local extraFlags = {
        { "STATE_PLANETARIUM_VISITED", 42 },
        { "STATE_BACKWARDS_PATH_INIT", 48 },
        { "STATE_BACKWARDS_PATH", 49 },
    }
    for _, spec in ipairs(extraFlags) do
        local fid = safeEnum(GameStateFlag, spec[1]) or spec[2]
        if type(fid) == "number" then
            table.insert(TRACKED_GAME_FLAGS, fid)
        end
    end
end

-- Major bosses whose completion marks are tracked and replayed automatically on restore
local MARK_DEFS = {
    { key = "bossRush",  name = "Boss Rush",   stage = 6,  stageType = 0, roomIdx = -5, maxTicks = 600 },
    { key = "momsHeart", name = "Mom's Heart", stage = 8,  stageType = 0 },
    { key = "hush",      name = "Hush",        stage = 9,  stageType = 0 },
    { key = "mother",    name = "Mother",      stage = 8,  stageType = 4, maxTicks = 300 },
    { key = "isaac",     name = "Isaac",       stage = 10, stageType = 1 },
    { key = "satan",     name = "Satan",       stage = 10, stageType = 0 },
    { key = "blueBaby",  name = "???",         stage = 11, stageType = 1 },
    { key = "lamb",      name = "The Lamb",    stage = 11, stageType = 0 },
}

local function formatMarksSummary(killedMarks)
    if type(killedMarks) ~= "table" then
        return "none"
    end
    local parts = {}
    for _, def in ipairs(MARK_DEFS) do
        if killedMarks[def.key] then
            table.insert(parts, def.name)
        end
    end
    if #parts == 0 then
        return "none"
    end
    return table.concat(parts, ", ")
end

local cachedMaxCollectibleId = nil
local cachedMaxTrinketId = nil

local function getMaxCollectibleId()
    if cachedMaxCollectibleId then
        return cachedMaxCollectibleId
    end
    local ok, size = pcall(function()
        return Isaac.GetItemConfig():GetCollectibles().Size - 1
    end)
    if ok and size and size > 100 then
        cachedMaxCollectibleId = size
    else
        cachedMaxCollectibleId = 732
    end
    return cachedMaxCollectibleId
end

local function getMaxTrinketId()
    if cachedMaxTrinketId then
        return cachedMaxTrinketId
    end
    local ok, size = pcall(function()
        return Isaac.GetItemConfig():GetTrinkets().Size - 1
    end)
    if ok and size and size > 50 then
        cachedMaxTrinketId = size
    else
        cachedMaxTrinketId = 189
    end
    return cachedMaxTrinketId
end

local STAGE_NAMES = {
    [1] = { [0] = "Basement I", [1] = "Cellar I", [2] = "Burning Basement I", [4] = "Downpour I", [5] = "Dross I" },
    [2] = { [0] = "Basement II", [1] = "Cellar II", [2] = "Burning Basement II", [4] = "Downpour II", [5] = "Dross II" },
    [3] = { [0] = "Caves I", [1] = "Catacombs I", [2] = "Flooded Caves I", [4] = "Mines I", [5] = "Ashpit I" },
    [4] = { [0] = "Caves II", [1] = "Catacombs II", [2] = "Flooded Caves II", [4] = "Mines II", [5] = "Ashpit II" },
    [5] = { [0] = "Depths I", [1] = "Necropolis I", [2] = "Dank Depths I", [4] = "Mausoleum I", [5] = "Gehenna I" },
    [6] = { [0] = "Depths II", [1] = "Necropolis II", [2] = "Dank Depths II", [4] = "Mausoleum II", [5] = "Gehenna II" },
    [7] = { [0] = "Womb I", [1] = "Utero I", [2] = "Scarred Womb I", [4] = "Corpse I", [5] = "Corpse I" },
    [8] = { [0] = "Womb II", [1] = "Utero II", [2] = "Scarred Womb II", [4] = "Corpse II", [5] = "Corpse II" },
    [9] = { [0] = "Blue Womb", [1] = "Blue Womb", [2] = "Blue Womb", [4] = "Blue Womb", [5] = "Blue Womb" },
    [10] = { [0] = "Sheol", [1] = "Cathedral" },
    [11] = { [0] = "Dark Room", [1] = "Chest" },
    [12] = { [0] = "The Void" },
    [13] = { [0] = "Home" },
}

local function getStageName(stage, stageType)
    local row = STAGE_NAMES[stage]
    if row then
        return row[stageType] or row[0] or ("Stage " .. tostring(stage) .. "." .. tostring(stageType))
    end
    return "Stage " .. tostring(stage) .. "." .. tostring(stageType)
end

-- Simple deterministic FNV-style 16-bit hash for visual checkpoint confirmation
local function hashStep(h, v)
    local num = math.floor(tonumber(v) or 0)
    return ((h * 33) + num + 17) % 65536
end

local function computeCheckpointHash(cp)
    local h = 5381
    h = hashStep(h, cp.stage)
    h = hashStep(h, cp.stageType)
    h = hashStep(h, cp.numPlayers)
    for _, p in ipairs(cp.players) do
        h = hashStep(h, p.playerType)
        h = hashStep(h, p.maxHearts)
        h = hashStep(h, p.hearts)
        h = hashStep(h, p.soulHearts)
        h = hashStep(h, p.coins)
        h = hashStep(h, p.bombs)
        h = hashStep(h, p.keys)
        for _, a in ipairs(p.actives) do
            h = hashStep(h, a.slot)
            h = hashStep(h, a.id)
            h = hashStep(h, a.charge)
        end
        for _, item in ipairs(p.passives) do
            h = hashStep(h, item.id)
            h = hashStep(h, item.n)
        end
        for _, t in ipairs(p.trinkets) do
            h = hashStep(h, t)
        end
        for _, st in ipairs(p.smelted) do
            h = hashStep(h, st)
        end
        if (p.soulCharge or 0) > 0 then h = hashStep(h, p.soulCharge) end
        if (p.bloodCharge or 0) > 0 then h = hashStep(h, p.bloodCharge) end
        if type(p.wisps) == "table" and #p.wisps > 0 then h = hashStep(h, #p.wisps) end
        if type(p.itemWisps) == "table" and #p.itemWisps > 0 then h = hashStep(h, #p.itemWisps) end
        if type(p.bloodClots) == "table" and #p.bloodClots > 0 then h = hashStep(h, #p.bloodClots) end
        if type(p.abyssLocusts) == "table" and #p.abyssLocusts > 0 then h = hashStep(h, #p.abyssLocusts) end
        if (p.largerPills or 0) > 0 then h = hashStep(h, p.largerPills) end
        if (p.smallerPills or 0) > 0 then h = hashStep(h, p.smallerPills) end
        if (p.prettyFlies or 0) > 0 then h = hashStep(h, p.prettyFlies) end
        if (p.blueFlies or 0) > 0 then h = hashStep(h, p.blueFlies) end
        if (p.blueSpiders or 0) > 0 then h = hashStep(h, p.blueSpiders) end
        if type(p.touchedTransform) == "table" and #p.touchedTransform > 0 then h = hashStep(h, #p.touchedTransform) end
        if type(p.voidActives) == "table" and #p.voidActives > 0 then h = hashStep(h, #p.voidActives) end
        if type(p.cleanStats) == "table" then
            h = hashStep(h, math.floor((p.cleanStats.damage or 0) * 100))
            h = hashStep(h, math.floor((p.cleanStats.tears or 0) * 100))
        end
        if type(p.bagOfCrafting) == "table" and #p.bagOfCrafting > 0 then
            h = hashStep(h, #p.bagOfCrafting)
        end
        if type(p.twin) == "table" then
            h = hashStep(h, p.twin.playerType or 0)
            h = hashStep(h, #(p.twin.passives or {}))
        end
    end
    if type(cp.runState) == "table" then
        h = hashStep(h, cp.runState.devilDeals or 0)
        if cp.runState.megaSatanDoorOpen then
            h = hashStep(h, 777)
        end
        if (cp.runState.treasureRoomsSkipped or 0) > 0 then
            h = hashStep(h, cp.runState.treasureRoomsSkipped)
        end
        if cp.runState.ascent == true then
            h = hashStep(h, 888)
        end
        if type(cp.runState.flags) == "table" then
            for _, f in ipairs(cp.runState.flags) do
                if f.id == 5 or f.id == 6 then
                    h = hashStep(h, f.v and 1 or 0)
                end
            end
        end
    end
    if type(cp.killedMarks) == "table" then
        local markCount = 0
        for _, def in ipairs(MARK_DEFS) do
            if cp.killedMarks[def.key] then
                markCount = markCount + 1
            end
        end
        h = hashStep(h, markCount)
    end
    return string.format("%04X", h)
end

-- Per-run checkpoint state
local loadedCheckpoint = nil
local lastSavedHash = nil
local hasLeftStartRoom = false
local restoreCompletedThisRun = false
local restoreHoldTicks = 0
local pendingStageWarp = nil
local pendingPostWarpRunState = nil
local pendingFinalBuildApply = nil
local pendingLevelSaveFrame = nil
local lastRoomWasCleared = true
local lastAutoSaveFrame = -9999
local restoredPillMap = nil
local runKilledMarks = {}
local runMegaSatanOpened = false
local markReplayState = nil
local lastSavedFloorKey = nil
local lastSavedCpFlat = nil
local prevFloorSnapshot = nil
local runTreasureRoomsSkipped = 0
local currentFloorStage = 0
local currentFloorHadTreasure = false
local currentFloorVisitedTreasure = false
local lastPreBossSaveKey = nil

local function floorHasTreasureRoom(level)
    local okR, rooms = pcall(function() return level:GetRooms() end)
    if not okR or not rooms then
        return false
    end
    local trType = safeEnum(RoomType, "ROOM_TREASURE") or 4
    for i = 0, rooms.Size - 1 do
        local desc = rooms:Get(i)
        if desc and desc.Data and desc.Data.Type == trType then
            return true
        end
    end
    return false
end

local function isFinalBossRoom(level, room)
    local stage = level:GetStage()
    local roomIdx = level:GetCurrentRoomIndex()
    local rType = room:GetType()
    local bossType = safeEnum(RoomType, "ROOM_BOSS") or 5
    local bossRushType = safeEnum(RoomType, "ROOM_BOSSRUSH") or 17
    if rType == bossRushType then
        return true
    end
    if rType == bossType and stage >= LevelStage.STAGE4_2 then
        return true
    end
    if roomIdx == -7 then -- Mega Satan
        return true
    end
    if stage == 13 then -- Home (Dogma / Beast)
        return true
    end
    return false
end

local function computeLiveSyncHash()
    local g = Game()
    local level = g:GetLevel()
    local room = g:GetRoom()
    local stage = level:GetStage()
    local stageType = level:GetStageType()
    local roomIdx = level:GetCurrentRoomIndex()
    local okDeco, decoSeed = pcall(function() return room:GetDecorationSeed() end)
    local numPlayers = g:GetNumPlayers()
    local h = 5381
    h = hashStep(h, stage)
    h = hashStep(h, stageType)
    h = hashStep(h, roomIdx)
    h = hashStep(h, (okDeco and decoSeed) or 0)
    h = hashStep(h, numPlayers)
    for i = 0, numPlayers - 1 do
        local p = Isaac.GetPlayer(i)
        if p then
            local pos = p.Position
            h = hashStep(h, p:GetPlayerType() or 0)
            h = hashStep(h, math.floor((pos and pos.X or 0) / 10))
            h = hashStep(h, math.floor((pos and pos.Y or 0) / 10))
            h = hashStep(h, p:GetHearts() or 0)
            h = hashStep(h, p:GetSoulHearts() or 0)
            h = hashStep(h, p:GetCollectibleCount() or 0)
        end
    end
    return string.format("%04X", h), stage, stageType, roomIdx, (okDeco and decoSeed) or 0, numPlayers
end

local function logLiveSyncHash(trigger)
    local ok, sh, stage, stageType, roomIdx, decoSeed, numPlayers = pcall(computeLiveSyncHash)
    if ok and sh then
        log(string.format(
            "[SYNC:%s] trigger=%s stage=%d.%d room=%d seed=%s players=%d",
            tostring(sh), tostring(trigger), stage, stageType, roomIdx, tostring(decoSeed), numPlayers
        ))
    end
end

local function getOtherTwinPlayer(p)
    if not p then
        return nil
    end
    local okTw, tw = pcall(function()
        if type(p.GetOtherTwin) == "function" then
            return p:GetOtherTwin()
        end
        return nil
    end)
    if okTw and tw then
        return tw
    end
    local okFl, fl = pcall(function()
        if type(p.GetFlippedForm) == "function" then
            return p:GetFlippedForm()
        end
        return nil
    end)
    if okFl and fl then
        return fl
    end
    return nil
end

-- Transformation item tags (Syringe, Mom, Guppy, Fly, Bob, Mushroom, Baby, Angel, Devil, Poop, Book, Spider)
local TRANSFORMATION_TAGS_MASK = (1 << 1) | (1 << 2) | (1 << 5) | (1 << 6) | (1 << 7) | (1 << 8)
    | (1 << 9) | (1 << 10) | (1 << 11) | (1 << 12) | (1 << 13) | (1 << 14)

-- Destructive / run-resetting actives excluded from Void replay
local VOID_ACTIVE_BLACKLIST = {
    [127] = true, -- Forget Me Now
    [283] = true, -- D100
    [284] = true, -- D4
    [422] = true, -- Glowing Hour Glass
    [475] = true, -- Plan C
    [477] = true, -- Void
    [482] = true, -- Clicker
    [483] = true, -- Mama Mega
    [536] = true, -- Sacrificial Altar
    [622] = true, -- Genesis
    [628] = true, -- Death Certificate
    [636] = true, -- R Key
}

local playerRunExtras = {}
local restoredStatDeltas = {}
local lastCleanFloorStats = {}
local lastRoomActivePedestals = {}
local isRestoringBuild = false

local function getPlayerIndexByEntity(player)
    if not player then
        return nil
    end
    local targetHash = GetPtrHash(player)
    local numPlayers = Game():GetNumPlayers()
    for i = 0, numPlayers - 1 do
        local p = Isaac.GetPlayer(i)
        if p and GetPtrHash(p) == targetHash then
            return i
        end
    end
    return nil
end

local function ensurePlayerExtras(idx1)
    local ex = playerRunExtras[idx1]
    if not ex then
        ex = {
            largerPills = 0,
            smallerPills = 0,
            prettyFlyPills = 0,
            touchedTransformItems = {},
            voidActives = {},
        }
        playerRunExtras[idx1] = ex
    end
    return ex
end

local function isTransformCollectible(itemConfig, id)
    if not itemConfig or not id or id <= 0 then
        return false
    end
    local cfg = itemConfig:GetCollectible(id)
    return (cfg and cfg.HasTags and cfg:HasTags(TRANSFORMATION_TAGS_MASK)) and true or false
end

-- Track permanent pills (One Makes You Larger / Smaller / Pretty Fly)
local function onUsePill(_, pillEffect, player, _)
    if not isMultiplayerRun() or isRestoringBuild or markReplayState or not player then
        return
    end
    local idx = getPlayerIndexByEntity(player)
    if idx == nil then
        return
    end
    local ex = ensurePlayerExtras(idx + 1)
    if pillEffect == 32 then
        ex.largerPills = ex.largerPills + 1
    elseif pillEffect == 33 then
        ex.smallerPills = ex.smallerPills + 1
    elseif pillEffect == 10 then
        ex.prettyFlyPills = math.min(3, ex.prettyFlyPills + 1)
    end
end

Shield:AddCallback(ModCallbacks.MC_USE_PILL, onUsePill)

-- Track transformation-tagged actives touched during the run (e.g., Bookworm / Guppy actives)
local function onPostPEffectUpdate(_, player)
    if not isMultiplayerRun() or isRestoringBuild or markReplayState or not player then
        return
    end
    local idx = getPlayerIndexByEntity(player)
    if idx == nil then
        return
    end
    local itemConfig = Isaac.GetItemConfig()
    local ex = nil
    for slot = 0, 2 do
        local okA, aid = pcall(function() return player:GetActiveItem(slot) end)
        if okA and aid and aid > 0 and isTransformCollectible(itemConfig, aid) then
            ex = ex or ensurePlayerExtras(idx + 1)
            ex.touchedTransformItems[aid] = true
        end
    end
end

Shield:AddCallback(ModCallbacks.MC_POST_PEFFECT_UPDATE, onPostPEffectUpdate)

-- Track non-blacklisted actives absorbed by Void (477)
local function onUseVoid(_, _, _, player)
    if not isMultiplayerRun() or isRestoringBuild or markReplayState or not player then
        return
    end
    local idx = getPlayerIndexByEntity(player)
    if idx == nil then
        return
    end
    local stillPresent = {}
    for _, e in ipairs(Isaac.GetRoomEntities()) do
        if e.Type == 5 and e.Variant == 100 and e.SubType > 0 then
            stillPresent[e.InitSeed] = true
        end
    end
    local ex = ensurePlayerExtras(idx + 1)
    for seed, actId in pairs(lastRoomActivePedestals) do
        if not stillPresent[seed] then
            if actId and actId > 0 and not VOID_ACTIVE_BLACKLIST[actId] and #ex.voidActives < 32 then
                table.insert(ex.voidActives, actId)
                log("Tracked Void absorbed active #" .. tostring(actId) .. " for P" .. tostring(idx + 1))
            end
            lastRoomActivePedestals[seed] = nil
        end
    end
end

Shield:AddCallback(ModCallbacks.MC_USE_ITEM, onUseVoid, 477)

-- Apply restored clean-floor stat deltas (pills, Void, Black Rune, Candy Heart, Soul Locket, Eden base)
local function onEvaluateCache(_, player, cacheFlag)
    if not isMultiplayerRun() or not player then
        return
    end
    local idx = getPlayerIndexByEntity(player)
    if idx == nil then
        return
    end
    local d = restoredStatDeltas[idx + 1]
    if not d then
        return
    end
    if cacheFlag == CacheFlag.CACHE_DAMAGE and d.damage and d.damage ~= 0 then
        player.Damage = math.max(0.5, player.Damage + d.damage)
    elseif cacheFlag == CacheFlag.CACHE_FIREDELAY and d.tears and d.tears ~= 0 then
        local curT = 30.0 / (player.MaxFireDelay + 1.0)
        local newT = math.max(0.2, curT + d.tears)
        player.MaxFireDelay = math.max(0.5, (30.0 / newT) - 1.0)
    elseif cacheFlag == CacheFlag.CACHE_SHOTSPEED and d.shotSpeed and d.shotSpeed ~= 0 then
        player.ShotSpeed = math.max(0.1, player.ShotSpeed + d.shotSpeed)
    elseif cacheFlag == CacheFlag.CACHE_RANGE and d.range and d.range ~= 0 then
        player.TearRange = math.max(80.0, player.TearRange + d.range)
    elseif cacheFlag == CacheFlag.CACHE_SPEED and d.speed and d.speed ~= 0 then
        player.MoveSpeed = math.max(0.1, math.min(2.0, player.MoveSpeed + d.speed))
    elseif cacheFlag == CacheFlag.CACHE_LUCK and d.luck and d.luck ~= 0 then
        player.Luck = player.Luck + d.luck
    end
end

Shield:AddCallback(ModCallbacks.MC_EVALUATE_CACHE, onEvaluateCache)

-- Preserve restored pill pool effects across the rest of the run
local function onGetPillEffect(_, _, pillColor)
    if restoredPillMap and pillColor then
        local baseColor = pillColor % PILL_GIANT_FLAG
        if baseColor >= 1 and baseColor <= PILL_COLOR_COUNT then
            local mapped = restoredPillMap[baseColor]
            if mapped ~= nil then
                return mapped
            end
        end
    end
    return nil
end

Shield:AddCallback(ModCallbacks.MC_GET_PILL_EFFECT, onGetPillEffect)

local function loadCheckpoint()
    if not json then
        return nil
    end
    local okHas, has = pcall(function()
        return Shield:HasData()
    end)
    if not okHas or not has then
        return nil
    end
    local okRaw, raw = pcall(function()
        return Shield:LoadData()
    end)
    if not okRaw or type(raw) ~= "string" or raw == "" then
        return nil
    end
    local okDec, data = pcall(json.decode, raw)
    if not okDec or type(data) ~= "table" then
        return nil
    end
    if data.version ~= CHECKPOINT_VERSION or type(data.players) ~= "table" or #data.players == 0 then
        return nil
    end
    if not data.hash then
        data.hash = computeCheckpointHash(data)
    end
    if not data.stageName then
        data.stageName = getStageName(data.stage or 1, data.stageType or 0)
    end
    return data
end

local function detectMegaSatanOpened()
    local g = Game()
    local level = g:GetLevel()
    if level:GetStage() == LevelStage.STAGE6 and level:GetCurrentRoomIndex() == level:GetStartingRoomIndex() then
        local room = g:GetRoom()
        local doorSlot = safeEnum(DoorSlot, "UP0") or 1
        local okD, door = pcall(function() return room:GetDoor(doorSlot) end)
        if okD and door then
            local okOpen, isOpen = pcall(function() return door:IsOpen() end)
            if okOpen and isOpen then
                runMegaSatanOpened = true
            end
        end
    end
    local hasKP1, hasKP2 = false, false
    local numPlayers = g:GetNumPlayers()
    for i = 0, numPlayers - 1 do
        local p = Isaac.GetPlayer(i)
        if p then
            if p:HasCollectible(238) then hasKP1 = true end
            if p:HasCollectible(239) then hasKP2 = true end
        end
    end
    if hasKP1 and hasKP2 then
        runMegaSatanOpened = true
    end
end

local function tryOpenMegaSatanDoor()
    local g = Game()
    local level = g:GetLevel()
    if level:GetStage() ~= LevelStage.STAGE6 or level:GetCurrentRoomIndex() ~= level:GetStartingRoomIndex() then
        return false
    end
    local room = g:GetRoom()
    local doorSlot = safeEnum(DoorSlot, "UP0") or 1
    local okD, door = pcall(function() return room:GetDoor(doorSlot) end)
    if not (okD and door) then
        return false
    end
    local okOpen, isOpen = pcall(function() return door:IsOpen() end)
    if okOpen and isOpen then
        return true
    end
    local p0 = Isaac.GetPlayer(0)
    pcall(function()
        door:TryUnlock(p0, true)
        door:Open()
    end)
    local okAfter, isOpenAfter = pcall(function() return door:IsOpen() end)
    if not (okAfter and isOpenAfter) and p0 then
        pcall(function()
            if not p0:HasCollectible(238) then p0:AddCollectible(238, 0, false) end
            if not p0:HasCollectible(239) then p0:AddCollectible(239, 0, false) end
            door:TryUnlock(p0, true)
            door:Open()
        end)
        log("Granted Key Pieces 1+2 fallback to unlock Mega Satan door on Stage 11")
    else
        log("Re-opened Mega Satan golden door on Stage 11 starting room")
    end
    return true
end

local function findBossRoomGridIndex()
    local okR, rooms = pcall(function() return Game():GetLevel():GetRooms() end)
    if not okR or not rooms then
        return nil
    end
    local bossType = safeEnum(RoomType, "ROOM_BOSS") or 5
    for i = 0, rooms.Size - 1 do
        local desc = rooms:Get(i)
        if desc and desc.Data and desc.Data.Type == bossType then
            return desc.SafeGridIndex
        end
    end
    return nil
end

local function captureCheckpoint(captureCleanStats)
    detectMegaSatanOpened()
    local g = Game()
    local level = g:GetLevel()
    local itemConfig = Isaac.GetItemConfig()
    local numPlayers = g:GetNumPlayers()
    local maxColl = getMaxCollectibleId()
    local maxTrink = getMaxTrinketId()

    local stage = level:GetStage()
    local stageType = level:GetStageType()
    local itemPool = g:GetItemPool()

    local flags = {}
    for _, flagId in ipairs(TRACKED_GAME_FLAGS) do
        local okF, fVal = pcall(function()
            return g:GetStateFlag(flagId)
        end)
        table.insert(flags, { id = flagId, v = (okF and fVal) and true or false })
    end

    local okDeals, devilDeals = pcall(function() return g:GetDevilRoomDeals() end)
    local okLastDevil, lastDevilStage = pcall(function() return g:GetLastDevilRoomStage() end)
    local okLastDmg, lastDamageStage = pcall(function() return g:GetLastLevelWithDamage() end)
    local okLastNoHalf, lastNoHalfHpStage = pcall(function() return g:GetLastLevelWithoutHalfHp() end)
    local okAngel, angelChance = pcall(function() return level:GetAngelRoomChance() end)

    local pills = {}
    for c = 1, PILL_COLOR_COUNT do
        local okEff, eff = pcall(function()
            return itemPool:GetPillEffect(c)
        end)
        local okId, isId = pcall(function()
            return itemPool:IsPillIdentified(c)
        end)
        table.insert(pills, {
            e = (okEff and type(eff) == "number") and eff or -1,
            i = (okId and isId) and true or false,
        })
    end

    local killedCopy = {}
    for _, def in ipairs(MARK_DEFS) do
        if runKilledMarks[def.key] then
            killedCopy[def.key] = true
        end
    end

    local okPlanet, planetVisited = pcall(function() return g:GetStateFlag(safeEnum(GameStateFlag, "STATE_PLANETARIUM_VISITED") or 42) end)
    local okBwInit, bwInit = pcall(function() return g:GetStateFlag(safeEnum(GameStateFlag, "STATE_BACKWARDS_PATH_INIT") or 48) end)
    local okBw, bwPath = pcall(function() return g:GetStateFlag(safeEnum(GameStateFlag, "STATE_BACKWARDS_PATH") or 49) end)
    local isAscent = ((okBw and bwPath) or (okBwInit and bwInit and stage <= 6) or stage == 13) and true or false

    local cp = {
        version = CHECKPOINT_VERSION,
        stage = stage,
        stageType = stageType,
        stageName = getStageName(stage, stageType),
        greed = g:IsGreedMode(),
        numPlayers = numPlayers,
        killedMarks = killedCopy,
        runState = {
            devilDeals = (okDeals and devilDeals) or 0,
            lastDevilStage = (okLastDevil and lastDevilStage) or 0,
            lastDamageStage = (okLastDmg and lastDamageStage) or 0,
            lastNoHalfHpStage = (okLastNoHalf and lastNoHalfHpStage) or 0,
            angelChance = (okAngel and type(angelChance) == "number") and angelChance or 0,
            megaSatanDoorOpen = runMegaSatanOpened and true or false,
            treasureRoomsSkipped = runTreasureRoomsSkipped,
            planetariumVisited = (okPlanet and planetVisited) and true or false,
            ascent = isAscent,
            flags = flags,
        },
        pills = pills,
        players = {},
    }

    -- Bucket special familiars (wisps, item wisps, blood clots, abyss locusts) by owning player
    local famByPlayer = {}
    local famType = safeEnum(EntityType, "ENTITY_FAMILIAR") or 3
    local okFams, allFams = pcall(function() return Isaac.FindByType(famType, -1, -1, false, false) end)
    if okFams and allFams then
        for _, ent in ipairs(allFams) do
            local fam = ent:ToFamiliar()
            if fam and fam.Player then
                local v = fam.Variant
                if v == 206 or v == 237 or v == 238 or v == 231 or v == 33 or v == 43 or v == 73 then
                    local ph = GetPtrHash(fam.Player)
                    if not famByPlayer[ph] then
                        famByPlayer[ph] = {
                            wisps = {}, itemWisps = {}, bloodClots = {}, abyssLocusts = {},
                            orbitalFlies = 0, blueFlies = 0, blueSpiders = 0,
                        }
                    end
                    local b = famByPlayer[ph]
                    if v == 206 and #b.wisps < 64 then
                        table.insert(b.wisps, fam.SubType or 0)
                    elseif v == 237 and #b.itemWisps < 64 then
                        table.insert(b.itemWisps, fam.SubType or 0)
                    elseif v == 238 and #b.bloodClots < 32 then
                        table.insert(b.bloodClots, fam.SubType or 0)
                    elseif v == 231 and #b.abyssLocusts < 64 then
                        table.insert(b.abyssLocusts, fam.SubType or 0)
                    elseif v == 33 then
                        b.orbitalFlies = b.orbitalFlies + 1
                    elseif v == 43 and b.blueFlies < 64 then
                        b.blueFlies = b.blueFlies + 1
                    elseif v == 73 and b.blueSpiders < 64 then
                        b.blueSpiders = b.blueSpiders + 1
                    end
                end
            end
        end
    end

    local function captureSinglePlayer(p, exKey, isTwin)
        local actives = {}
        for slot = 0, 2 do
            local okId, aid = pcall(function()
                return p:GetActiveItem(slot)
            end)
            if okId and aid and aid > 0 then
                local okCh, ch = pcall(function()
                    return p:GetActiveCharge(slot)
                end)
                local okBat, bat = pcall(function()
                    return p:GetBatteryCharge(slot)
                end)
                table.insert(actives, {
                    slot = slot,
                    id = aid,
                    charge = (okCh and ch) or 0,
                    battery = (okBat and bat) or 0,
                })
            end
        end

        local passives = {}
        for id = 1, maxColl do
            local cfg = itemConfig:GetCollectible(id)
            if cfg and cfg.Type ~= ItemType.ITEM_ACTIVE then
                local cnt = p:GetCollectibleNum(id, true)
                if cnt and cnt > 0 then
                    table.insert(passives, { id = id, n = cnt })
                end
            end
        end

        local held0 = p:GetTrinket(0) or 0
        local held1 = p:GetTrinket(1) or 0
        local held0Base = held0 % TRINKET_GOLDEN_FLAG
        local held1Base = held1 % TRINKET_GOLDEN_FLAG

        local smelted = {}
        for tid = 1, maxTrink do
            if tid ~= held0Base and tid ~= held1Base then
                local okHas, hasT = pcall(function()
                    return p:HasTrinket(tid)
                end)
                if okHas and hasT then
                    local okGold, hasGold = pcall(function()
                        return p:HasTrinket(tid + TRINKET_GOLDEN_FLAG)
                    end)
                    if okGold and hasGold then
                        table.insert(smelted, tid + TRINKET_GOLDEN_FLAG)
                    else
                        table.insert(smelted, tid)
                    end
                end
            end
        end

        local okSC, soulCharge = pcall(function() return p:GetSoulCharge() end)
        local okBC, bloodCharge = pcall(function() return p:GetBloodCharge() end)
        local bucket = famByPlayer[GetPtrHash(p)]
        local wisps = (bucket and bucket.wisps) or {}
        local itemWisps = (bucket and bucket.itemWisps) or {}
        local bloodClots = (bucket and bucket.bloodClots) or {}
        local abyssLocusts = (bucket and bucket.abyssLocusts) or {}
        if #wisps > 1 then table.sort(wisps) end
        if #itemWisps > 1 then table.sort(itemWisps) end
        if #bloodClots > 1 then table.sort(bloodClots) end
        if #abyssLocusts > 1 then table.sort(abyssLocusts) end

        local ex = ensurePlayerExtras(exKey)
        local orbitalFlies = (bucket and bucket.orbitalFlies) or 0
        local blueFlies = (bucket and bucket.blueFlies) or 0
        local blueSpiders = (bucket and bucket.blueSpiders) or 0
        local haloCnt = p:GetCollectibleNum(10, true) or 0
        local prettyFlies = math.min(3, math.max(ex.prettyFlyPills or 0, math.max(0, orbitalFlies - haloCnt * 2)))

        local touchedTransform = {}
        for tid, flag in pairs(ex.touchedTransformItems) do
            if flag then
                table.insert(touchedTransform, tid)
            end
        end
        if #touchedTransform > 1 then table.sort(touchedTransform) end

        local voidCopy = {}
        for _, vid in ipairs(ex.voidActives) do
            table.insert(voidCopy, vid)
        end

        -- Tainted Cain Bag of Crafting contents (up to 8 pickup IDs)
        local bagOfCrafting = nil
        local okBag, rawBag = pcall(function()
            if type(p.GetBagOfCraftingContent) == "function" then
                return p:GetBagOfCraftingContent()
            end
            return nil
        end)
        if okBag and type(rawBag) == "table" then
            local cleanedBag = {}
            for _, pid in ipairs(rawBag) do
                if type(pid) == "number" and pid > 0 and #cleanedBag < 8 then
                    table.insert(cleanedBag, math.floor(pid))
                end
            end
            if #cleanedBag > 0 then
                bagOfCrafting = cleanedBag
            end
        end

        if captureCleanStats and not isTwin then
            lastCleanFloorStats[exKey] = {
                damage = p.Damage or 0,
                tears = 30.0 / ((p.MaxFireDelay or 10) + 1.0),
                speed = p.MoveSpeed or 1.0,
                range = p.TearRange or 260.0,
                shotSpeed = p.ShotSpeed or 1.0,
                luck = p.Luck or 0,
            }
        end

        return {
            playerType = p:GetPlayerType(),
            actives = actives,
            passives = passives,
            trinkets = { held0, held1 },
            smelted = smelted,
            cards = { p:GetCard(0) or 0, p:GetCard(1) or 0 },
            pills = { p:GetPill(0) or 0, p:GetPill(1) or 0 },
            maxHearts = p:GetMaxHearts() or 0,
            hearts = p:GetHearts() or 0,
            boneHearts = p:GetBoneHearts() or 0,
            soulHearts = p:GetSoulHearts() or 0,
            blackMask = p:GetBlackHearts() or 0,
            eternalHearts = p:GetEternalHearts() or 0,
            rottenHearts = p:GetRottenHearts() or 0,
            brokenHearts = p:GetBrokenHearts() or 0,
            coins = p:GetNumCoins() or 0,
            bombs = p:GetNumBombs() or 0,
            keys = p:GetNumKeys() or 0,
            goldenBomb = p:HasGoldenBomb() and true or false,
            goldenKey = p:HasGoldenKey() and true or false,
            soulCharge = (okSC and type(soulCharge) == "number") and soulCharge or 0,
            bloodCharge = (okBC and type(bloodCharge) == "number") and bloodCharge or 0,
            wisps = wisps,
            itemWisps = itemWisps,
            bloodClots = bloodClots,
            abyssLocusts = abyssLocusts,
            largerPills = ex.largerPills or 0,
            smallerPills = ex.smallerPills or 0,
            prettyFlies = prettyFlies,
            blueFlies = blueFlies,
            blueSpiders = blueSpiders,
            touchedTransform = touchedTransform,
            voidActives = voidCopy,
            bagOfCrafting = bagOfCrafting,
            cleanStats = (not isTwin) and lastCleanFloorStats[exKey] or nil,
        }
    end

    local seenPlayerPtrs = {}
    for i = 0, numPlayers - 1 do
        local p = Isaac.GetPlayer(i)
        if p then
            seenPlayerPtrs[GetPtrHash(p)] = true
        end
    end

    for i = 0, numPlayers - 1 do
        local p = Isaac.GetPlayer(i)
        if p then
            local pData = captureSinglePlayer(p, i + 1, false)
            local tw = getOtherTwinPlayer(p)
            if tw then
                local twHash = GetPtrHash(tw)
                if not seenPlayerPtrs[twHash] then
                    seenPlayerPtrs[twHash] = true
                    pData.twin = captureSinglePlayer(tw, tostring(i + 1) .. "_twin", true)
                end
            end
            table.insert(cp.players, pData)
        end
    end

    cp.hash = computeCheckpointHash(cp)
    return cp
end

local function saveCheckpointNow(showNotification, reason)
    if not json or not isMultiplayerRun() or pendingStageWarp or markReplayState or pendingFinalBuildApply then
        return false
    end
    local g = Game()
    local level = g:GetLevel()
    if not hasLeftStartRoom and level:GetStage() <= LevelStage.STAGE1_1 then
        return false
    end

    local okCap, cp = pcall(captureCheckpoint, reason == "new_floor")
    if not okCap or not cp then
        log("Checkpoint capture error: " .. tostring(cp))
        showToast("Save error (capture) - see log.txt", 120, 1.0, 0.35, 0.35)
        return false
    end

    -- Track previous floor snapshot for launcher-independent rollback
    local floorKey = tostring(cp.stage) .. "." .. tostring(cp.stageType)
    if lastSavedFloorKey ~= nil and floorKey ~= lastSavedFloorKey and lastSavedCpFlat ~= nil then
        prevFloorSnapshot = lastSavedCpFlat
    end
    local flatCopy = {}
    for k, v in pairs(cp) do
        if k ~= "prevFloor" then
            flatCopy[k] = v
        end
    end
    cp.prevFloor = prevFloorSnapshot

    local okEnc, encoded = pcall(json.encode, cp)
    if not okEnc or type(encoded) ~= "string" then
        log("Checkpoint encode error: " .. tostring(encoded))
        showToast("Save error (encode) - see log.txt", 120, 1.0, 0.35, 0.35)
        return false
    end

    local okSave, err = pcall(function()
        Shield:SaveData(encoded)
    end)
    if not okSave then
        log("Checkpoint SaveData error: " .. tostring(err))
        showToast("Save error (write) - see log.txt", 120, 1.0, 0.35, 0.35)
        return false
    end

    lastSavedCpFlat = flatCopy
    lastSavedFloorKey = floorKey
    lastAutoSaveFrame = g:GetFrameCount()
    if cp.hash ~= lastSavedHash then
        lastSavedHash = cp.hash
        log(string.format("Checkpoint saved (%s) | Stage=%s | Hash=%s | Players=%d",
            tostring(reason or "auto"), cp.stageName, cp.hash, cp.numPlayers))
    end
    return true
end

local function canOfferRestore()
    if not json or not loadedCheckpoint or not isMultiplayerRun() then
        return false
    end
    if hasLeftStartRoom or restoreCompletedThisRun or pendingStageWarp or markReplayState or pendingFinalBuildApply then
        return false
    end
    local g = Game()
    if g:GetNumPlayers() ~= loadedCheckpoint.numPlayers then
        return false
    end
    local level = g:GetLevel()
    if level:GetStage() ~= LevelStage.STAGE1_1 then
        return false
    end
    if level:GetCurrentRoomIndex() ~= level:GetStartingRoomIndex() then
        return false
    end
    return true
end

local function restoreHearts(p, pd)
    -- Clear existing hearts safely first
    local curBroken = p:GetBrokenHearts() or 0
    if curBroken > 0 then p:AddBrokenHearts(-curBroken) end
    local curEternal = p:GetEternalHearts() or 0
    if curEternal > 0 then p:AddEternalHearts(-curEternal) end
    local curRotten = p:GetRottenHearts() or 0
    if curRotten > 0 then p:AddRottenHearts(-curRotten) end
    local curSoul = p:GetSoulHearts() or 0
    if curSoul > 0 then p:AddSoulHearts(-curSoul) end
    local curBone = p:GetBoneHearts() or 0
    if curBone > 0 then p:AddBoneHearts(-curBone) end
    local curMax = p:GetMaxHearts() or 0
    if curMax > 0 then p:AddMaxHearts(-curMax) end

    -- Restore containers & broken/bone hearts
    if (pd.brokenHearts or 0) > 0 then p:AddBrokenHearts(pd.brokenHearts) end
    if (pd.maxHearts or 0) > 0 then p:AddMaxHearts(pd.maxHearts) end
    if (pd.boneHearts or 0) > 0 then p:AddBoneHearts(pd.boneHearts) end

    -- Clear any auto-filled red hearts before restoring exact soul/black/red/rotten
    local curRed = p:GetHearts() or 0
    if curRed > 0 then p:AddHearts(-curRed) end

    -- Restore soul & black hearts in exact left-to-right order using bitmask
    local soulTotal = pd.soulHearts or 0
    local blackMask = pd.blackMask or 0
    if soulTotal > 0 then
        local slots = math.ceil(soulTotal / 2)
        for s = 0, slots - 1 do
            local amt = math.min(2, soulTotal - (s * 2))
            local isBlack = (math.floor(blackMask / (2 ^ s)) % 2) == 1
            if isBlack then
                p:AddBlackHearts(amt)
            else
                p:AddSoulHearts(amt)
            end
        end
    end

    -- Restore rotten hearts, then exact remaining red hearts
    if (pd.rottenHearts or 0) > 0 then
        p:AddRottenHearts(pd.rottenHearts)
    end
    local targetRed = (pd.hearts or 0) - (p:GetHearts() or 0)
    if targetRed ~= 0 then
        p:AddHearts(targetRed)
    end

    if (pd.eternalHearts or 0) > 0 then
        p:AddEternalHearts(pd.eternalHearts)
    end

    -- Safety net: never leave a player with 0 total HP
    if ((p:GetHearts() or 0) + (p:GetSoulHearts() or 0) + (p:GetBoneHearts() or 0)) <= 0 then
        p:AddSoulHearts(2)
    end
end

local function applyRunAndPillState(cp)
    local g = Game()
    local level = g:GetLevel()
    local itemPool = g:GetItemPool()

    -- Restore pill pool mapping & identified pill status
    if type(cp.pills) == "table" then
        restoredPillMap = {}
        for c = 1, PILL_COLOR_COUNT do
            local entry = cp.pills[c]
            if type(entry) == "table" then
                if type(entry.e) == "number" and entry.e >= 0 then
                    restoredPillMap[c] = entry.e
                end
                if entry.i == true then
                    pcall(function()
                        itemPool:IdentifyPill(c)
                    end)
                end
            end
        end
    end

    -- Restore Devil/Angel deal state & run-level GameStateFlags
    if type(cp.runState) == "table" then
        local rs = cp.runState
        if type(rs.flags) == "table" then
            for _, f in ipairs(rs.flags) do
                if type(f) == "table" and type(f.id) == "number" then
                    pcall(function()
                        g:SetStateFlag(f.id, f.v and true or false)
                    end)
                end
            end
        end
        pcall(function()
            local d = (rs.devilDeals or 0) - (g:GetDevilRoomDeals() or 0)
            if d ~= 0 then
                g:AddDevilRoomDeals(d)
            end
        end)
        if type(rs.lastDevilStage) == "number" then
            pcall(function() g:SetLastDevilRoomStage(rs.lastDevilStage) end)
        end
        if type(rs.lastDamageStage) == "number" then
            pcall(function() g:SetLastLevelWithDamage(rs.lastDamageStage) end)
        end
        if type(rs.lastNoHalfHpStage) == "number" then
            pcall(function() g:SetLastLevelWithoutHalfHp(rs.lastNoHalfHpStage) end)
        end
        if type(rs.angelChance) == "number" then
            pcall(function()
                local curA = level:GetAngelRoomChance() or 0
                local dA = rs.angelChance - curA
                if math.abs(dA) > 0.0001 then
                    level:AddAngelRoomChance(dA)
                end
            end)
        end
        if type(rs.treasureRoomsSkipped) == "number" then
            runTreasureRoomsSkipped = math.max(0, math.floor(rs.treasureRoomsSkipped))
            pcall(function()
                if type(g.AddTreasureRoomsVisited) == "function" then
                    -- Best-effort Planetarium chance boost where API supports it
                    if type(level.AddPlanetariumChance) == "function" then
                        local target = rs.planetariumVisited and 0.01 or math.min(1.0, 0.01 + 0.20 * runTreasureRoomsSkipped)
                        local curP = (type(level.GetPlanetariumChance) == "function" and level:GetPlanetariumChance()) or 0.01
                        if math.abs(target - curP) > 0.001 then
                            level:AddPlanetariumChance(target - curP)
                        end
                    end
                end
            end)
        end
        if rs.ascent == true then
            pcall(function()
                g:SetStateFlag(safeEnum(GameStateFlag, "STATE_BACKWARDS_PATH_INIT") or 48, true)
                g:SetStateFlag(safeEnum(GameStateFlag, "STATE_BACKWARDS_PATH") or 49, true)
            end)
        end
    end
end

local function applyPlayersAndRunState(cp)
    local g = Game()
    local numPlayers = g:GetNumPlayers()
    local itemPool = g:GetItemPool()
    local itemConfig = Isaac.GetItemConfig()
    local smelterId = safeEnum(CollectibleType, "COLLECTIBLE_SMELTER")
    local useFlags = (safeEnum(UseFlag, "USE_NOANIM") or 1) + (safeEnum(UseFlag, "USE_NOCOSTUME") or 2)
    local pillFlags = useFlags + (safeEnum(UseFlag, "USE_NOANNOUNCER") or 256)

    -- Snapshot existing pickups so stray bonus drops from FirstTime=true / Void can be cleaned up
    local existingPickups = {}
    for _, e in ipairs(Isaac.GetRoomEntities()) do
        if e.Type == 5 then
            existingPickups[GetPtrHash(e)] = true
        end
    end

    isRestoringBuild = true
    local okRestore, errRestore = pcall(function()
    for idx = 0, math.min(numPlayers, #cp.players) - 1 do
        local p = Isaac.GetPlayer(idx)
        local pd = cp.players[idx + 1]
        if p and pd then
            restoredStatDeltas[idx + 1] = nil
            local ex = {
                largerPills = pd.largerPills or 0,
                smallerPills = pd.smallerPills or 0,
                prettyFlyPills = pd.prettyFlies or 0,
                touchedTransformItems = {},
                voidActives = {},
            }
            if type(pd.touchedTransform) == "table" then
                for _, tid in ipairs(pd.touchedTransform) do
                    ex.touchedTransformItems[tid] = true
                end
            end
            if type(pd.voidActives) == "table" then
                for _, vid in ipairs(pd.voidActives) do
                    if not VOID_ACTIVE_BLACKLIST[vid] then
                        table.insert(ex.voidActives, vid)
                    end
                end
            end
            playerRunExtras[idx + 1] = ex
            lastCleanFloorStats[idx + 1] = pd.cleanStats

            -- 1. Clear currently held trinkets
            for slot = 0, 1 do
                local curT = p:GetTrinket(slot) or 0
                if curT > 0 then
                    pcall(function() p:TryRemoveTrinket(curT) end)
                end
            end

            -- 2. Restore passives deterministically in ascending ID order
            -- Tainted Isaac (21): add Birthright (619) first and enforce 8/12 slot cap so items never spill
            if type(pd.passives) == "table" then
                local isTaintedIsaac = (p:GetPlayerType() == (safeEnum(PlayerType, "PLAYER_ISAAC_B") or 21))
                local birthrightId = safeEnum(CollectibleType, "COLLECTIBLE_BIRTHRIGHT") or 619
                local hasBirthright = false
                if isTaintedIsaac then
                    for _, item in ipairs(pd.passives) do
                        if item.id == birthrightId then
                            hasBirthright = true
                            break
                        end
                    end
                    if hasBirthright and (p:GetCollectibleNum(birthrightId, true) or 0) == 0 then
                        pcall(function() p:AddCollectible(birthrightId, 0, false) end)
                        pcall(function() itemPool:RemoveCollectible(birthrightId) end)
                    end
                end
                local maxSlots = hasBirthright and 12 or 8
                local usedSlots = 0
                local questTag = (ItemConfig and ItemConfig.TAG_QUEST) or (1 << 15)
                if isTaintedIsaac then
                    for _, item in ipairs(pd.passives) do
                        local cfg = itemConfig:GetCollectible(item.id)
                        local isQuest = cfg and cfg.HasTags and cfg:HasTags(questTag)
                        if not isQuest and item.id ~= birthrightId then
                            usedSlots = usedSlots + math.min(p:GetCollectibleNum(item.id, true) or 0, item.n or 0)
                        end
                    end
                end

                for _, item in ipairs(pd.passives) do
                    local cfg = itemConfig:GetCollectible(item.id)
                    local isQuest = isTaintedIsaac and (cfg and cfg.HasTags and cfg:HasTags(questTag))
                    local isSlotFree = (not isTaintedIsaac) or isQuest or (item.id == birthrightId)
                    local isTransformItem = (cfg and cfg.HasTags and cfg:HasTags(TRANSFORMATION_TAGS_MASK)) and true or false
                    local curCount = p:GetCollectibleNum(item.id, true) or 0
                    local delta = (item.n or 0) - curCount
                    for k = 1, delta do
                        if not isSlotFree and usedSlots >= maxSlots then
                            break
                        end
                        local firstTime = (k == 1 and curCount == 0 and isTransformItem)
                        pcall(function() p:AddCollectible(item.id, 0, firstTime) end)
                        if not isSlotFree then
                            usedSlots = usedSlots + 1
                        end
                    end
                    pcall(function() itemPool:RemoveCollectible(item.id) end)
                end
            end

            -- 2b. Touch previously seen transformation-tagged items (e.g. dropped books / Guppy actives)
            if type(pd.touchedTransform) == "table" then
                for _, tid in ipairs(pd.touchedTransform) do
                    if tid and tid > 0 then
                        pcall(function()
                            if not p:HasCollectible(tid) then
                                p:AddCollectible(tid, 0, true)
                                p:RemoveCollectible(tid)
                            end
                            itemPool:RemoveCollectible(tid)
                        end)
                    end
                end
            end

            -- 3. Restore active items & charges
            local voidSlotInfo = nil
            if type(pd.actives) == "table" then
                for _, act in ipairs(pd.actives) do
                    local slot = act.slot or 0
                    local curActive = 0
                    pcall(function() curActive = p:GetActiveItem(slot) or 0 end)
                    if curActive ~= act.id then
                        local firstTime = isTransformCollectible(itemConfig, act.id)
                        pcall(function() p:AddCollectible(act.id, act.charge or 0, firstTime, slot) end)
                    end
                    pcall(function() itemPool:RemoveCollectible(act.id) end)
                    local totalCharge = (act.charge or 0) + (act.battery or 0)
                    pcall(function() p:SetActiveCharge(totalCharge, slot) end)
                    if act.id == 477 then
                        voidSlotInfo = { slot = slot, charge = totalCharge }
                    end
                end
            end

            -- 4. Restore smelted trinkets via Smelter, then held trinkets (and remove from ItemPool)
            if smelterId and type(pd.smelted) == "table" then
                for _, st in ipairs(pd.smelted) do
                    if st and st > 0 then
                        pcall(function()
                            p:AddTrinket(st, false)
                            p:UseActiveItem(smelterId, useFlags)
                            itemPool:RemoveTrinket(st)
                        end)
                    end
                end
            end
            if type(pd.trinkets) == "table" then
                for _, t in ipairs(pd.trinkets) do
                    if t and t > 0 then
                        pcall(function()
                            p:AddTrinket(t, false)
                            itemPool:RemoveTrinket(t)
                        end)
                    end
                end
            end

            -- 4b. Replay non-blacklisted actives absorbed by Void (477)
            if voidSlotInfo and type(pd.voidActives) == "table" and #pd.voidActives > 0 then
                local spawned = {}
                for _, actId in ipairs(pd.voidActives) do
                    if actId and actId > 0 and not VOID_ACTIVE_BLACKLIST[actId] then
                        local okSp, ent = pcall(function()
                            return Isaac.Spawn(5, 100, actId, p.Position, Vector.Zero, nil)
                        end)
                        if okSp and ent then
                            table.insert(spawned, ent)
                        end
                    end
                end
                if #spawned > 0 then
                    pcall(function() p:UseActiveItem(477, useFlags) end)
                    for _, ent in ipairs(spawned) do
                        pcall(function()
                            if ent:Exists() then
                                ent:Remove()
                            end
                        end)
                    end
                    pcall(function() p:SetActiveCharge(voidSlotInfo.charge, voidSlotInfo.slot) end)
                end
            end

            -- 5. Restore cards / pills
            if type(pd.cards) == "table" then
                for slot = 0, 1 do
                    local cid = pd.cards[slot + 1] or 0
                    if cid > 0 then
                        pcall(function() p:SetCard(slot, cid) end)
                    end
                end
            end
            if type(pd.pills) == "table" then
                for slot = 0, 1 do
                    local pid = pd.pills[slot + 1] or 0
                    if pid > 0 then
                        pcall(function() p:SetPill(slot, pid) end)
                    end
                end
            end

            -- 5b. Restore Tainted Cain Bag of Crafting contents
            if type(pd.bagOfCrafting) == "table" and #pd.bagOfCrafting > 0 then
                pcall(function()
                    if type(p.SetBagOfCraftingContent) == "function" then
                        p:SetBagOfCraftingContent(pd.bagOfCrafting)
                    end
                end)
            end

            -- 6. Restore resources
            local dCoins = (pd.coins or 0) - (p:GetNumCoins() or 0)
            if dCoins ~= 0 then p:AddCoins(dCoins) end
            local dBombs = (pd.bombs or 0) - (p:GetNumBombs() or 0)
            if dBombs ~= 0 then p:AddBombs(dBombs) end
            local dKeys = (pd.keys or 0) - (p:GetNumKeys() or 0)
            if dKeys ~= 0 then p:AddKeys(dKeys) end
            if pd.goldenBomb and not p:HasGoldenBomb() then p:AddGoldenBomb() end
            if pd.goldenKey and not p:HasGoldenKey() then p:AddGoldenKey() end

            -- 7. Restore exact hearts last
            pcall(restoreHearts, p, pd)

            -- 7b. Restore Bethany / T.Bethany soul & blood charges + wisps, clots, abyss locusts
            if type(pd.soulCharge) == "number" then
                pcall(function()
                    local d = pd.soulCharge - (p:GetSoulCharge() or 0)
                    if d ~= 0 then p:AddSoulCharge(d) end
                end)
            end
            if type(pd.bloodCharge) == "number" then
                pcall(function()
                    local d = pd.bloodCharge - (p:GetBloodCharge() or 0)
                    if d ~= 0 then p:AddBloodCharge(d) end
                end)
            end
            local hasSpecialFams = (type(pd.wisps) == "table" and #pd.wisps > 0)
                or (type(pd.itemWisps) == "table" and #pd.itemWisps > 0)
                or (type(pd.bloodClots) == "table" and #pd.bloodClots > 0)
                or (type(pd.abyssLocusts) == "table" and #pd.abyssLocusts > 0)
            if hasSpecialFams then
                local famType = safeEnum(EntityType, "ENTITY_FAMILIAR") or 3
                local pHash = GetPtrHash(p)
                local okEx, existing = pcall(function() return Isaac.FindByType(famType, -1, -1, false, false) end)
                if okEx and existing then
                    for _, ent in ipairs(existing) do
                        local fam = ent:ToFamiliar()
                        if fam and fam.Player and GetPtrHash(fam.Player) == pHash then
                            local v = fam.Variant
                            if v == 206 or v == 237 or v == 238 or v == 231 then
                                ent:Remove()
                            end
                        end
                    end
                end
                if type(pd.wisps) == "table" then
                    for _, st in ipairs(pd.wisps) do
                        pcall(function() p:AddWisp(st, p.Position, true) end)
                    end
                end
                if type(pd.itemWisps) == "table" then
                    for _, st in ipairs(pd.itemWisps) do
                        pcall(function() p:AddItemWisp(st, p.Position, true) end)
                    end
                end
                if type(pd.bloodClots) == "table" then
                    for _, st in ipairs(pd.bloodClots) do
                        pcall(function() Isaac.Spawn(famType, 238, st, p.Position, Vector.Zero, p) end)
                    end
                end
                if type(pd.abyssLocusts) == "table" then
                    for _, st in ipairs(pd.abyssLocusts) do
                        pcall(function() Isaac.Spawn(famType, 231, st, p.Position, Vector.Zero, p) end)
                    end
                end
            end

            -- 7c. Replay permanent pills (One Makes You Larger / Smaller / Pretty Fly) + blue flies/spiders
            for _ = 1, (pd.largerPills or 0) do
                pcall(function() p:UsePill(32, 0, pillFlags) end)
            end
            for _ = 1, (pd.smallerPills or 0) do
                pcall(function() p:UsePill(33, 0, pillFlags) end)
            end
            for _ = 1, math.min(3, pd.prettyFlies or 0) do
                pcall(function() p:UsePill(10, 0, pillFlags) end)
            end
            if (pd.blueFlies or 0) > 0 then
                pcall(function() p:AddBlueFlies(pd.blueFlies, p.Position, nil) end)
            end
            if (pd.blueSpiders or 0) > 0 then
                for _ = 1, pd.blueSpiders do
                    pcall(function() p:AddBlueSpider(p.Position) end)
                end
            end

            -- 8. Re-evaluate baseline stats, then apply clean-floor hidden stat deltas
            p:AddCacheFlags(CacheFlag.CACHE_ALL)
            p:EvaluateItems()
            if type(pd.cleanStats) == "table" then
                local cs = pd.cleanStats
                local d = {
                    damage = (cs.damage or 0) - (p.Damage or 0),
                    tears = (cs.tears or 0) - (30.0 / ((p.MaxFireDelay or 10) + 1.0)),
                    speed = (cs.speed or 0) - (p.MoveSpeed or 1.0),
                    range = (cs.range or 0) - (p.TearRange or 260.0),
                    shotSpeed = (cs.shotSpeed or 0) - (p.ShotSpeed or 1.0),
                    luck = (cs.luck or 0) - (p.Luck or 0),
                }
                for k, v in pairs(d) do
                    if math.abs(v) < 0.01 then
                        d[k] = 0
                    end
                end
                restoredStatDeltas[idx + 1] = d
                p:AddCacheFlags(CacheFlag.CACHE_ALL)
                p:EvaluateItems()
            end

            -- 9. Restore twin / flipped form (T. Lazarus / Jacob & Esau) if saved
            if type(pd.twin) == "table" then
                local tw = getOtherTwinPlayer(p)
                local td = pd.twin
                if tw then
                    pcall(function()
                        if type(td.passives) == "table" then
                            for _, item in ipairs(td.passives) do
                                local curCnt = tw:GetCollectibleNum(item.id, true) or 0
                                for _ = 1, ((item.n or 0) - curCnt) do
                                    pcall(function() tw:AddCollectible(item.id, 0, false) end)
                                end
                                pcall(function() itemPool:RemoveCollectible(item.id) end)
                            end
                        end
                        if type(td.actives) == "table" then
                            for _, act in ipairs(td.actives) do
                                local slot = act.slot or 0
                                local curA = tw:GetActiveItem(slot) or 0
                                if curA ~= act.id then
                                    pcall(function() tw:AddCollectible(act.id, act.charge or 0, false, slot) end)
                                end
                                pcall(function() tw:SetActiveCharge((act.charge or 0) + (act.battery or 0), slot) end)
                                pcall(function() itemPool:RemoveCollectible(act.id) end)
                            end
                        end
                        if type(td.trinkets) == "table" then
                            for slot = 0, 1 do
                                local curT = tw:GetTrinket(slot) or 0
                                if curT > 0 then pcall(function() tw:TryRemoveTrinket(curT) end) end
                            end
                            for _, t in ipairs(td.trinkets) do
                                if t and t > 0 then
                                    pcall(function() tw:AddTrinket(t, false) end)
                                    pcall(function() itemPool:RemoveTrinket(t) end)
                                end
                            end
                        end
                        if smelterId and type(td.smelted) == "table" then
                            for _, st in ipairs(td.smelted) do
                                if st and st > 0 then
                                    pcall(function()
                                        tw:AddTrinket(st, false)
                                        tw:UseActiveItem(smelterId, useFlags)
                                        itemPool:RemoveTrinket(st)
                                    end)
                                end
                            end
                        end
                        if type(td.cards) == "table" then
                            for slot = 0, 1 do
                                local cid = td.cards[slot + 1] or 0
                                if cid > 0 then pcall(function() tw:SetCard(slot, cid) end) end
                            end
                        end
                        if type(td.pills) == "table" then
                            for slot = 0, 1 do
                                local pid = td.pills[slot + 1] or 0
                                if pid > 0 then pcall(function() tw:SetPill(slot, pid) end) end
                            end
                        end
                        pcall(restoreHearts, tw, td)
                        tw:AddCacheFlags(CacheFlag.CACHE_ALL)
                        tw:EvaluateItems()
                    end)
                end
            end
        end
    end
    end)
    isRestoringBuild = false

    -- Cleanup any stray pickups spawned by FirstTime=true transformation items or Void triggers
    for _, e in ipairs(Isaac.GetRoomEntities()) do
        if e.Type == 5 and not existingPickups[GetPtrHash(e)] then
            pcall(function() e:Remove() end)
        end
    end

    if not okRestore then
        error(errRestore)
    end

    -- Restore killedMarks and Mega Satan door flag
    runKilledMarks = {}
    if type(cp.killedMarks) == "table" then
        for _, def in ipairs(MARK_DEFS) do
            if cp.killedMarks[def.key] then
                runKilledMarks[def.key] = true
            end
        end
    end
    runMegaSatanOpened = (type(cp.runState) == "table" and cp.runState.megaSatanDoorOpen == true) or false

    -- Restore deal state & pill pool/identification
    pcall(applyRunAndPillState, cp)
    lastSavedHash = cp.hash

    -- Open Mega Satan door on Chest / Dark Room if previously unlocked
    local shouldOpenMega = runMegaSatanOpened
    if not shouldOpenMega and type(cp.runState) == "table" and type(cp.runState.flags) == "table" then
        local uriel, gabriel = false, false
        for _, f in ipairs(cp.runState.flags) do
            if f.id == 25 and f.v then uriel = true end
            if f.id == 26 and f.v then gabriel = true end
        end
        if uriel and gabriel then
            shouldOpenMega = true
        end
    end
    if shouldOpenMega then
        tryOpenMegaSatanDoor()
    end
end

local function startRestoreSequence(cp)
    restoreCompletedThisRun = true
    restoreHoldTicks = 0
    hasLeftStartRoom = true

    local g = Game()
    local frame = g:GetFrameCount()

    -- Pre-set Ascent / Backwards Path flags before any stage warp to Home / Ascent floors
    if type(cp.runState) == "table" and cp.runState.ascent == true then
        pcall(function()
            g:SetStateFlag(safeEnum(GameStateFlag, "STATE_BACKWARDS_PATH_INIT") or 48, true)
            g:SetStateFlag(safeEnum(GameStateFlag, "STATE_BACKWARDS_PATH") or 49, true)
        end)
    end

    -- Build ordered queue of killed boss marks to replay through real boss rooms
    local queue = {}
    if type(cp.killedMarks) == "table" then
        for _, def in ipairs(MARK_DEFS) do
            if cp.killedMarks[def.key] then
                table.insert(queue, def)
            end
        end
    end

    if #queue > 0 then
        markReplayState = {
            queue = queue,
            index = 1,
            total = #queue,
            phase = "warp",
            phaseFrame = frame + 5,
            clearTicks = 0,
            enterFrame = 0,
            finalCp = cp,
        }
        showToast("Replaying boss marks (1/" .. tostring(#queue) .. "): " .. queue[1].name, 120, 0.45, 0.95, 1.0)
        log("Starting boss mark replay sequence: " .. formatMarksSummary(cp.killedMarks))
        return
    end

    -- No boss marks to replay: standard v1.3 build + floor restore
    applyPlayersAndRunState(cp)
    local level = g:GetLevel()
    if cp.stage > LevelStage.STAGE1_1 or cp.stageType ~= level:GetStageType() then
        pendingPostWarpRunState = cp
        pendingStageWarp = {
            stage = cp.stage,
            stageType = cp.stageType,
            stageName = cp.stageName,
            targetFrame = frame + 10,
        }
        showToast("Build restored! Warping to " .. cp.stageName .. "...", 120, 0.45, 1.0, 0.85)
        log("Restored build + deals/pills [Hash=" .. cp.hash .. "], warping to " .. cp.stageName)
    else
        showToast("Build restored! [" .. cp.hash .. "]", 120, 0.45, 1.0, 0.65)
        log("Restored build + deals/pills [Hash=" .. cp.hash .. "] on Floor 1")
    end
end

local function onPostNpcDeath(_, npc)
    if not isMultiplayerRun() or markReplayState or not npc then
        return
    end
    local stage = Game():GetLevel():GetStage()
    local recorded = nil
    if npc.Type == 78 and stage == LevelStage.STAGE4_2 then
        recorded = "momsHeart"
    elseif npc.Type == 407 and stage == LevelStage.STAGE4_3 then
        recorded = "hush"
    elseif npc.Type == 912 and npc.Variant == 10 and stage == LevelStage.STAGE4_2 and Game():GetLevel():GetStageType() == StageType.STAGETYPE_REPENTANCE then
        recorded = "mother"
    elseif npc.Type == 102 and npc.Variant == 0 and stage == LevelStage.STAGE5 then
        recorded = "isaac"
    elseif npc.Type == 84 and stage == LevelStage.STAGE5 then
        recorded = "satan"
    elseif npc.Type == 102 and npc.Variant == 1 and stage == LevelStage.STAGE6 then
        recorded = "blueBaby"
    elseif npc.Type == 273 and stage == LevelStage.STAGE6 then
        recorded = "lamb"
    end

    if recorded and not runKilledMarks[recorded] then
        runKilledMarks[recorded] = true
        log("Recorded killed boss mark: " .. recorded)
        if hasLeftStartRoom then
            saveCheckpointNow(true, "boss_mark:" .. recorded)
        end
    end
end

Shield:AddCallback(ModCallbacks.MC_POST_NPC_DEATH, onPostNpcDeath)

local function onPostNewLevel()
    local g = Game()
    local level = g:GetLevel()
    local frame = g:GetFrameCount()

    -- Advance boss mark replay state machine on floor arrival
    if markReplayState then
        if markReplayState.phase == "waiting_level" then
            markReplayState.phase = "enter_boss"
            markReplayState.phaseFrame = frame + 4
        elseif markReplayState.phase == "waiting_final" then
            local cpFinal = markReplayState.finalCp
            local totalMarks = markReplayState.total
            markReplayState = nil
            pendingFinalBuildApply = {
                cp = cpFinal,
                totalMarks = totalMarks,
                targetFrame = frame + 4,
            }
        end
        return
    end

    -- Re-apply deal state & pill identification after warp so Level:Init cannot reset them
    if pendingPostWarpRunState then
        local cpToReapply = pendingPostWarpRunState
        pendingPostWarpRunState = nil
        pcall(applyRunAndPillState, cpToReapply)
        if runMegaSatanOpened then
            tryOpenMegaSatanDoor()
        end
        log("Re-applied deal & pill state after floor warp [Hash=" .. tostring(cpToReapply.hash) .. "]")
    end

    if not isMultiplayerRun() then
        return
    end
    local stage = level:GetStage()
    -- Update Planetarium skipped Treasure Room tracking when moving forward between Floors 1..6
    if not pendingStageWarp and not pendingPostWarpRunState then
        if currentFloorStage >= 1 and currentFloorStage <= 6 and currentFloorHadTreasure and not currentFloorVisitedTreasure and stage ~= currentFloorStage then
            runTreasureRoomsSkipped = math.min(6, runTreasureRoomsSkipped + 1)
            log("Planetarium tracking: skipped Treasure Room on stage " .. tostring(currentFloorStage) .. " (total=" .. tostring(runTreasureRoomsSkipped) .. ")")
        end
        currentFloorStage = stage
        currentFloorHadTreasure = floorHasTreasureRoom(level)
        currentFloorVisitedTreasure = false
    end
    logLiveSyncHash("new_level")
    if stage > LevelStage.STAGE1_1 then
        hasLeftStartRoom = true
        if not pendingStageWarp then
            pendingLevelSaveFrame = frame + 15
        end
    end
end

Shield:AddCallback(ModCallbacks.MC_POST_NEW_LEVEL, onPostNewLevel)

local function onPostNewRoom()
    if markReplayState or pendingFinalBuildApply then
        return
    end
    local g = Game()
    local level = g:GetLevel()
    local room = g:GetRoom()
    if level:GetStage() > LevelStage.STAGE1_1 or level:GetCurrentRoomIndex() ~= level:GetStartingRoomIndex() then
        hasLeftStartRoom = true
    end
    lastRoomWasCleared = room:IsClear()
    lastRoomActivePedestals = {}
    detectMegaSatanOpened()
    if runMegaSatanOpened and level:GetStage() == LevelStage.STAGE6 and level:GetCurrentRoomIndex() == level:GetStartingRoomIndex() then
        tryOpenMegaSatanDoor()
    end

    if isMultiplayerRun() and not markReplayState then
        if room:GetType() == (safeEnum(RoomType, "ROOM_TREASURE") or 4) then
            currentFloorVisitedTreasure = true
        end
        logLiveSyncHash("new_room")
    end

    -- Silent auto-save directly upon entering a final boss room (no green toast)
    if isMultiplayerRun() and hasLeftStartRoom and not pendingStageWarp and not pendingPostWarpRunState then
        if isFinalBossRoom(level, room) then
            local bKey = tostring(level:GetStage()) .. ":" .. tostring(level:GetCurrentRoomIndex())
            if bKey ~= lastPreBossSaveKey then
                lastPreBossSaveKey = bKey
                saveCheckpointNow(false, "pre_final_boss")
            end
        elseif room:IsClear() and (g:GetFrameCount() - lastAutoSaveFrame) >= AUTO_SAVE_COOLDOWN then
            saveCheckpointNow(false, "room_enter")
        end
    end
end

Shield:AddCallback(ModCallbacks.MC_POST_NEW_ROOM, onPostNewRoom)

local function onPostUpdate()
    local g = Game()
    local frame = g:GetFrameCount()

    -- Boss mark replay state machine (replays killed bosses cleanly so SharedSave records marks)
    if markReplayState then
        local st = markReplayState
        local cur = st.queue[st.index]
        for i = 0, g:GetNumPlayers() - 1 do
            local p = Isaac.GetPlayer(i)
            if p then
                p:SetMinDamageCooldown(120)
            end
        end

        if st.phase == "warp" and frame >= st.phaseFrame then
            if not cur then
                st.phase = "final_warp"
                st.phaseFrame = frame + 2
                return
            end
            st.phase = "waiting_level"
            local level = g:GetLevel()
            level:SetStage(cur.stage, cur.stageType)
            g:StartStageTransition(true, 1, Isaac.GetPlayer(0))
            log(string.format("Mark replay (%d/%d): warping to %s (%d.%d)", st.index, st.total, cur.name, cur.stage, cur.stageType))
            return
        elseif st.phase == "enter_boss" and frame >= st.phaseFrame then
            local bossIdx = (cur and cur.roomIdx ~= nil) and cur.roomIdx or findBossRoomGridIndex()
            if bossIdx == nil then
                log("Mark replay: boss room not found, skipping " .. tostring(cur and cur.name))
                st.index = st.index + 1
                st.phase = (st.index <= #st.queue) and "warp" or "final_warp"
                st.phaseFrame = frame + 4
                return
            end
            st.phase = "kill_boss"
            st.enterFrame = frame
            st.clearTicks = 0
            st.bossRushStarted = false
            st.bossRushTempItem = nil
            g:ChangeRoom(bossIdx)
            return
        elseif st.phase == "kill_boss" then
            local friendlyFlag = safeEnum(EntityFlag, "FLAG_FRIENDLY") or (1 << 20)
            local entities = Isaac.GetRoomEntities()
            local isBossRush = (cur and cur.key == "bossRush")
            if isBossRush and not st.bossRushStarted and frame >= st.enterFrame + 4 then
                local p0 = Isaac.GetPlayer(0)
                for _, e in ipairs(entities) do
                    if e.Type == 5 and e.Variant == 100 and e.SubType > 0 and p0 then
                        st.bossRushTempItem = e.SubType
                        p0.Position = e.Position
                        st.bossRushStarted = true
                        log("Mark replay: triggered Boss Rush via pedestal " .. tostring(e.SubType))
                        break
                    end
                end
            end
            for _, e in ipairs(entities) do
                -- Prevent accidentally touching the ending chest mid-replay
                if e.Type == 5 and e.Variant == 340 then
                    e:Remove()
                elseif frame >= st.enterFrame + 4 and (frame - st.enterFrame) % 3 == 0 then
                    local npc = e:ToNPC()
                    if npc and not npc:IsDead() and not npc:HasEntityFlags(friendlyFlag) then
                        npc:Kill()
                    end
                end
            end

            local roomClear = g:GetRoom():IsClear()
            local bossRushDone = true
            if isBossRush then
                local okBR, brFlag = pcall(function() return g:GetStateFlag(33) end)
                bossRushDone = (okBR and brFlag) and true or false
            end
            if roomClear and bossRushDone and frame >= st.enterFrame + 15 then
                st.clearTicks = st.clearTicks + 1
            else
                st.clearTicks = 0
            end

            local needTicks = isBossRush and 15 or 20
            local maxTicks = (cur and cur.maxTicks) or 210
            if st.clearTicks >= needTicks or (frame - st.enterFrame) >= maxTicks then
                if isBossRush and st.bossRushTempItem then
                    pcall(function() Isaac.GetPlayer(0):RemoveCollectible(st.bossRushTempItem) end)
                    st.bossRushTempItem = nil
                end
                st.index = st.index + 1
                if st.index <= #st.queue then
                    st.phase = "warp"
                    st.phaseFrame = frame + 5
                    showToast("Replaying boss marks (" .. tostring(st.index) .. "/" .. tostring(st.total) .. "): " .. st.queue[st.index].name, 90, 0.45, 0.95, 1.0)
                else
                    st.phase = "final_warp"
                    st.phaseFrame = frame + 5
                end
            end
            return
        elseif st.phase == "final_warp" and frame >= st.phaseFrame then
            st.phase = "waiting_final"
            local level = g:GetLevel()
            level:SetStage(st.finalCp.stage, st.finalCp.stageType)
            g:StartStageTransition(true, 1, Isaac.GetPlayer(0))
            log("Mark replay complete, warping to final stage " .. st.finalCp.stageName)
            return
        end
        return
    end

    -- Apply final build + deals + pills + Mega Satan door after boss mark replay lands on destination floor
    if pendingFinalBuildApply and frame >= pendingFinalBuildApply.targetFrame then
        local info = pendingFinalBuildApply
        pendingFinalBuildApply = nil
        local okA, errA = pcall(applyPlayersAndRunState, info.cp)
        if not okA then
            log("Final build apply error: " .. tostring(errA))
            showToast("Final restore error - see log.txt", 120, 1.0, 0.35, 0.35)
        else
            showToast("Restored build + " .. tostring(info.totalMarks) .. " boss marks! [" .. info.cp.hash .. "]", 150, 0.45, 1.0, 0.65)
            log("Finished restore + " .. tostring(info.totalMarks) .. " boss marks [Hash=" .. info.cp.hash .. "]")
        end
        return
    end

    -- Execute delayed stage warp after restoring a build
    if pendingStageWarp and frame >= pendingStageWarp.targetFrame then
        local warp = pendingStageWarp
        pendingStageWarp = nil
        hasLeftStartRoom = true
        local level = g:GetLevel()
        level:SetStage(warp.stage, warp.stageType)
        g:StartStageTransition(true, 1, Isaac.GetPlayer(0))
        return
    end

    -- Track Boss Rush completion mark live via STATE_BOSSRUSH_DONE (33)
    if isMultiplayerRun() and not runKilledMarks.bossRush then
        local okBR, brDone = pcall(function() return g:GetStateFlag(33) end)
        if okBR and brDone then
            runKilledMarks.bossRush = true
            log("Recorded killed boss mark: bossRush")
            if hasLeftStartRoom then
                saveCheckpointNow(true, "boss_mark:bossRush")
            end
        end
    end

    -- Track active-item pedestals in the current room for Void (477) absorption detection
    if isMultiplayerRun() and not isRestoringBuild and not markReplayState then
        local itemConfig = Isaac.GetItemConfig()
        local fresh = {}
        for _, e in ipairs(Isaac.GetRoomEntities()) do
            if e.Type == 5 and e.Variant == 100 and e.SubType > 0 then
                local cfg = itemConfig:GetCollectible(e.SubType)
                if cfg and cfg.Type == ItemType.ITEM_ACTIVE then
                    fresh[e.InitSeed] = e.SubType
                end
            end
        end
        lastRoomActivePedestals = fresh
    end

    -- Delayed auto-save after transitioning to a new floor
    if pendingLevelSaveFrame and frame >= pendingLevelSaveFrame then
        pendingLevelSaveFrame = nil
        saveCheckpointNow(true, "new_floor")
    end

    -- Auto-save when a combat room transitions from uncleared -> cleared
    if isMultiplayerRun() and hasLeftStartRoom and not pendingStageWarp then
        local isClearNow = g:GetRoom():IsClear()
        if not lastRoomWasCleared and isClearNow then
            saveCheckpointNow(true, "room_clear")
        end
        lastRoomWasCleared = isClearNow
    end

    -- Synchronous restore zone check (ALL players must stand in top-left corner for 2s)
    if canOfferRestore() then
        local numPlayers = g:GetNumPlayers()
        local allInside = true
        for i = 0, numPlayers - 1 do
            local p = Isaac.GetPlayer(i)
            if not p then
                allInside = false
                break
            end
            local pos = p.Position
            if pos.X < RESTORE_ZONE.minX or pos.X > RESTORE_ZONE.maxX
                or pos.Y < RESTORE_ZONE.minY or pos.Y > RESTORE_ZONE.maxY then
                allInside = false
                break
            end
        end

        if allInside then
            restoreHoldTicks = restoreHoldTicks + 1
            if restoreHoldTicks >= RESTORE_HOLD_TICKS then
                local okApply, err = pcall(startRestoreSequence, loadedCheckpoint)
                if not okApply then
                    log("Checkpoint restore error: " .. tostring(err))
                    showToast("Restore failed - see log.txt", 120, 1.0, 0.35, 0.35)
                end
            end
        else
            restoreHoldTicks = 0
        end
    else
        restoreHoldTicks = 0
    end
end

Shield:AddCallback(ModCallbacks.MC_POST_UPDATE, onPostUpdate)

-- ============================================================================
-- Run Lifecycle & Read-Only Diagnostics Banner
-- ============================================================================
local function onPostGameStarted(_, isContinued)
    detRngSeededForRun = nil
    ensureDetRngSeeded()
    toastText = nil
    toastUntilFrame = -1
    lastHoldRToastFrame = -999
    lastMcmToastFrame = -999
    lastEidToastFrame = -999

    -- Reset checkpoint state for this run
    hasLeftStartRoom = false
    restoreCompletedThisRun = false
    restoreHoldTicks = 0
    pendingStageWarp = nil
    pendingPostWarpRunState = nil
    pendingFinalBuildApply = nil
    pendingLevelSaveFrame = nil
    restoredPillMap = nil
    runKilledMarks = {}
    runMegaSatanOpened = false
    markReplayState = nil
    lastSavedFloorKey = nil
    lastSavedCpFlat = nil
    prevFloorSnapshot = nil
    runTreasureRoomsSkipped = 0
    currentFloorStage = Game():GetLevel():GetStage()
    currentFloorHadTreasure = floorHasTreasureRoom(Game():GetLevel())
    currentFloorVisitedTreasure = false
    lastPreBossSaveKey = nil
    playerRunExtras = {}
    restoredStatDeltas = {}
    lastCleanFloorStats = {}
    lastRoomActivePedestals = {}
    isRestoringBuild = false
    lastRoomWasCleared = Game():GetRoom():IsClear()
    lastAutoSaveFrame = -9999
    lastSavedHash = nil
    if isContinued then
        loadedCheckpoint = nil
    else
        loadedCheckpoint = loadCheckpoint()
    end

    -- Re-verify patches in case a mod initialized lazily
    patchStatsPlusTearCap()
    patchStatsPlusGameService()
    patchModConfigMenu()
    patchEID()

    local seedHex = "0"
    local ok, s = pcall(function()
        return Game():GetSeeds():GetStartSeedString()
    end)
    if ok and s then
        seedHex = s
    end
    log(string.format(
        "Run started | Seed=%s | Players=%d | StatsCap=%s StatsSpawn=%s MCM=%s EID=%s RNG=%s CKPT=%s | Loaded=%s",
        seedHex, Game():GetNumPlayers(), STATUS.statsTearCap, STATUS.statsSpawn, STATUS.mcm, STATUS.eid, STATUS.rng,
        STATUS.ckpt, loadedCheckpoint and (loadedCheckpoint.stageName .. ":" .. loadedCheckpoint.hash) or "none"
    ))
end

Shield:AddCallback(ModCallbacks.MC_POST_GAME_STARTED, onPostGameStarted)

local function onPostRender()
    local ok, frame = pcall(function()
        return Game():GetFrameCount()
    end)
    if not ok or not frame then
        return
    end

    -- Safety net: never let MCM stay visible in co-op
    if ModConfigMenu and ModConfigMenu.IsVisible and isMultiplayerRun() then
        ModConfigMenu.IsVisible = false
    end

    -- Startup sync banner for the first ~6 seconds (180 logic frames) in multiplayer
    if isMultiplayerRun() and frame >= 0 and frame <= 180 then
        local seedStr = "?"
        local sok, s = pcall(function()
            return Game():GetSeeds():GetStartSeedString()
        end)
        if sok and s then
            seedStr = s
        end
        local banner = string.format(
            "[DesyncShield v2.2] Seed:%s | Stats+:%s/%s MCM:%s EID:%s CKPT:%s",
            seedStr, STATUS.statsTearCap, STATUS.statsSpawn, STATUS.mcm, STATUS.eid, STATUS.ckpt
        )
        local alpha = 1.0
        if frame > 150 then
            alpha = math.max(0.0, (180 - frame) / 30.0)
        end
        Isaac.RenderText(banner, 50, 20, 0.55, 1.0, 0.65, alpha)
    end

    -- Live replay status banner
    if markReplayState then
        local cur = markReplayState.queue[markReplayState.index]
        local msg = string.format(
            "[DesyncShield] Replaying boss marks (%d/%d): %s...",
            markReplayState.index, markReplayState.total, cur and cur.name or "Finishing"
        )
        Isaac.RenderText(msg, 50, 48, 0.45, 0.95, 1.0, 1.0)
    end

    -- Restore Zone marker & prompt in Floor 1 Start Room
    if canOfferRestore() then
        local cp = loadedCheckpoint
        local p1Count = 0
        local p2Count = 0
        if cp.players[1] then
            p1Count = #(cp.players[1].passives or {}) + #(cp.players[1].actives or {})
        end
        if cp.players[2] then
            p2Count = #(cp.players[2].passives or {}) + #(cp.players[2].actives or {})
        end

        local header = string.format("[Checkpoint: %s | Hash:%s | P1:%d P2:%d items]", cp.stageName, cp.hash, p1Count, p2Count)
        Isaac.RenderText(header, 50, 48, 0.45, 0.95, 1.0, 1.0)
        Isaac.RenderText("Stand BOTH players in TOP-LEFT corner 2s to RESTORE (or leave room for new run)", 50, 60, 0.85, 0.95, 1.0, 0.9)
        local marksLine = "Marks: " .. formatMarksSummary(cp.killedMarks)
        if type(cp.runState) == "table" and cp.runState.megaSatanDoorOpen then
            marksLine = marksLine .. " | Mega Satan Door: OPEN"
        end
        Isaac.RenderText(marksLine, 50, 72, 0.65, 1.0, 0.75, 0.95)

        -- Warn gently if picked characters don't match saved checkpoint
        local charMismatch = false
        for i = 0, math.min(Game():GetNumPlayers(), #cp.players) - 1 do
            local p = Isaac.GetPlayer(i)
            if p and p:GetPlayerType() ~= cp.players[i + 1].playerType then
                charMismatch = true
                break
            end
        end
        if charMismatch then
            Isaac.RenderText("Tip: different character picked - items & floor will still restore", 50, 84, 1.0, 0.85, 0.35, 0.95)
        end

        -- World-anchored zone label in top-left corner
        local okW, screenPos = pcall(function()
            return Isaac.WorldToScreen(Vector(128, 190))
        end)
        if okW and screenPos then
            Isaac.RenderText("[RESTORE ZONE]", screenPos.X - 42, screenPos.Y - 10, 0.45, 1.0, 0.85, 0.95)
            if restoreHoldTicks > 0 then
                local pct = math.floor((restoreHoldTicks / RESTORE_HOLD_TICKS) * 100)
                Isaac.RenderText("HOLDING: " .. tostring(pct) .. "%", screenPos.X - 34, screenPos.Y + 4, 0.4, 1.0, 0.4, 1.0)
            end
        end
    end

    -- Action-blocked / checkpoint toast message
    if toastText and frame <= toastUntilFrame then
        local alpha = 1.0
        local remaining = toastUntilFrame - frame
        if remaining < 20 then
            alpha = math.max(0.0, remaining / 20.0)
        end
        Isaac.RenderText("[DesyncShield] " .. toastText, 50, 34, toastR, toastG, toastB, alpha)
    elseif toastText and frame > toastUntilFrame then
        toastText = nil
    end
end

Shield:AddCallback(ModCallbacks.MC_POST_RENDER, onPostRender)

-- Apply all patches immediately on load (install require hook first!)
local ok0, err0 = pcall(installRequireHook)
if not ok0 then log("require() hook error: " .. tostring(err0)) end

local ok1, err1 = pcall(patchStatsPlusTearCap)
if not ok1 then log("Stats+ TearCap patch error: " .. tostring(err1)) end

local ok2, err2 = pcall(patchStatsPlusGameService)
if not ok2 then log("Stats+ GameService patch error: " .. tostring(err2)) end

local ok3, err3 = pcall(patchModConfigMenu)
if not ok3 then log("MCM patch error: " .. tostring(err3)) end

local ok4, err4 = pcall(patchEID)
if not ok4 then log("EID patch error: " .. tostring(err4)) end

log(string.format(
    "Loaded v2.2 | StatsCap=%s StatsSpawn=%s MCM=%s EID=%s RNG=%s CKPT=%s",
    STATUS.statsTearCap, STATUS.statsSpawn, STATUS.mcm, STATUS.eid, STATUS.rng, STATUS.ckpt
))
