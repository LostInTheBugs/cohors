-- Cohors — Calendrier de guilde  le site de la guilde
-- Collecte les événements de guilde (raids, invitations, réponses) et génère
-- une chaîne à coller sur le site (page Calendrier  « Importer »).
-- Commandes : /cohors · /cohors collect · /cohors export · /cohors recettes · /cohors wishlist
--             · /cohors ici · /cohors loot · /cohors boss · /cohors diag · /cohors reset
--
-- Lecture du calendrier : même méthode que l'UI Blizzard — on affiche le mois
-- (SetAbsMonth/SetMonth) puis on lit les jours (GetNumDayEvents/GetDayEvent),
-- et on ouvre chaque événement (OpenEvent(0, jour, index)) pour les réponses.
-- Le moteur avance image par image (OnUpdate), jamais par minuteurs : même si
-- une étape échoue, la collecte se termine et écrit son rapport.
local ADDON_NAME = ...
local ADDON_VER = "1.17.0"
local WINDOW_DAYS = 21
local MAX_EVENTS = 40
local MONTH_WAIT = 1.0          -- attente de chargement avant lecture d'un mois
local OPEN_WAIT = 0.5           -- attente après positionnement avant OpenEvent
local EVENT_TIMEOUT = 3.0       -- attente maximale de CALENDAR_OPEN_EVENT
local GLOBAL_TIMEOUT = 90       -- durée maximale d'une collecte

Cohors_DB = Cohors_DB or {}

local f = CreateFrame("Frame")
f:Show()

local collecting = false
local engine = nil        -- machine à états pilotée par OnUpdate
local results = {}
local openedFrame = false
local watchMonth = nil
local collectStartAt = 0
local ui, statusText, eb, showSummary, scrollBar  -- créés plus bas (panneau à la demande)
local buildPanel, panelShow, showDetails   -- assignés plus bas (référencés AVANT par la wishlist)

-- ---------------------------------------------------------------- utilitaires
local function msg(text)
    DEFAULT_CHAT_FRAME:AddMessage("|cffdfa55aCohors|r " .. tostring(text))
end

local function clientIface()
    local ok, _, _, _, iface = pcall(GetBuildInfo)
    if not ok or type(iface) ~= "number" then return "?" end
    return iface
end

local function tocVersion()
    local ok, v = pcall(function()
        if C_AddOns and C_AddOns.GetAddOnMetadata then
            return C_AddOns.GetAddOnMetadata(ADDON_NAME or "Cohors", "Version")
        end
        return GetAddOnMetadata and GetAddOnMetadata(ADDON_NAME or "Cohors", "Version")
    end)
    return (ok and v and tostring(v)) or "?"
end

local function jsonEsc(s)
    s = tostring(s or "")
    s = s:gsub("\\", "\\\\"):gsub('"', '\\"'):gsub("\n", "\\n"):gsub("\r", "\\r"):gsub("\t", "\\t")
    return s
end

-- nombre JSON sûr : le client WoW écrit certains ids 64 bits en hexadécimal (0x1F45…) — invalide en JSON strict
local function jsonNum(v)
    local s = tostring(v == nil and 0 or v)
    if s:match("^%-?%d+$") then return s end
    return '"' .. jsonEsc(s) .. '"'
end

local function dateStr(t)
    local ok, s = pcall(date, "%Y-%m-%d %H:%M", t)  -- date() natif du client WoW (os absent en jeu)
    return ok and s or "?"
end

-- découpe un texte en lignes d'au plus w caractères : un EditBox du jeu ne fait PAS de retour
-- automatique, une longue ligne serait coupée à droite sans aucun signe visible (vécu 20/09).
-- Texte COLLÉ dans un champ du jeu : le client y double chaque « | » (caractère d'échappement des
-- codes couleur et liens), GetText() renvoie donc « 123||item||Nom » (vécu 14/10 : « aucune ligne
-- valide » sur un export correct). On remet les « | » simples avant de lire un export.
local function unpipe(s)
    return (tostring(s or ""):gsub("||", "|"))
end

local function wrapTxt(t, w)
    local out, cur = {}, ""
    for word in tostring(t):gmatch("%S+") do
        if #cur == 0 then
            cur = word
        elseif #cur + 1 + #word <= w then
            cur = cur .. " " .. word
        else
            out[#out + 1] = cur
            cur = "   " .. word
        end
    end
    if #cur > 0 then out[#out + 1] = cur end
    return out
end

-- conversion (annee, mois, jour, h, min) -> epoch sans os.time (absent du client WoW) :
-- algorithme jours-depuis-civil + decalage par rapport a l'heure courante
local function toEpoch(f)
    if not (f and f.year and f.month and (f.monthDay or f.day)) then return 0 end
    local nowT = date("*t", time())
    local function daysFromCivil(y, m, d)
        y = (m <= 2) and (y - 1) or y
        local era = math.floor(y / 400)
        local yoe = y - era * 400
        local mp = (m + 9) % 12
        local doy = math.floor((153 * mp + 2) / 5) + d - 1
        local doe = yoe * 365 + math.floor(yoe / 4) - math.floor(yoe / 100) + doy
        return era * 146097 + doe - 719468
    end
    local dNow = daysFromCivil(nowT.year, nowT.month, nowT.day)
    local dEv = daysFromCivil(f.year, f.month, f.monthDay or f.day)
    local secNow = (nowT.hour or 0) * 3600 + (nowT.min or 0) * 60 + (nowT.sec or 0)
    local secEv = (f.hour or 0) * 3600 + (f.minute or 0) * 60
    return time() - secNow + (dEv - dNow) * 86400 + secEv
end

local function timeFields(st)
    if type(st) ~= "table" then return "?", 0 end
    local y = st.year or st.y
    local mo = st.month or st.mo
    local d = st.monthDay or st.day
    local h = st.hour or 0
    local mi = st.minute or st.min or 0
    if not (y and mo and d) then return "?", 0 end
    local okf, date = pcall(string.format, "%04d-%02d-%02d %02d:%02d", y, mo, d, h, mi)
    if not okf then return "?", 0 end
    local ts = 0
    local ok, t = pcall(toEpoch, { year = y, month = mo, monthDay = d, hour = h, minute = mi })
    if ok and t then ts = t end
    return date, ts
end

local function nowCalendarTime()
    local ok, ct = pcall(C_DateAndTime.GetCurrentCalendarTime)
    if ok and type(ct) == "table" and ct.month then return ct end
    local nt = date("*t", time())
    return { year = nt.year, month = nt.month, monthDay = nt.day, hour = nt.hour, minute = nt.min }
end

local function openCalendarFrame()
    local ok, shown = pcall(function() return CalendarFrame and CalendarFrame:IsShown() end)
    if ok and not shown and CalendarFrame then
        openedFrame = true
        pcall(ToggleCalendar)
    end
end

local function restoreCalendar()
    if watchMonth then
        pcall(C_Calendar.SetAbsMonth, watchMonth.month, watchMonth.year)
        watchMonth = nil
    end
    if openedFrame then
        openedFrame = false
        pcall(ToggleCalendar)
    end
end

local function dtrace(s)
    Cohors_DB.trace = tostring(Cohors_DB.trace or ("trace — " .. dateStr(time()))) .. "\n- " .. tostring(s)
end

local function positionView(shift)
    local now = nowCalendarTime()
    pcall(C_Calendar.SetAbsMonth, now.month, now.year)
    if (shift or 0) > 0 then
        pcall(C_Calendar.SetMonth, shift)
    end
end

local function recordEvent(ev, invs)
    results[#results + 1] = { id = ev.id, title = ev.title, date = ev.date, ts = ev.ts,
                              etype = ev.etype, invites = invs or {} }
end

-- liste des dossiers d'addon « Cohors* » chargés (détection de doublons)
local function cohorsCopies()
    local out = {}
    local ok, n = pcall(function()
        if C_AddOns and C_AddOns.GetNumAddOns then return C_AddOns.GetNumAddOns() end
        return GetNumAddOns and GetNumAddOns() or 0
    end)
    if not ok or type(n) ~= "number" then return out end
    for i = 1, n do
        local okn, name = pcall(function()
            if C_AddOns and C_AddOns.GetAddOnInfo then return select(1, C_AddOns.GetAddOnInfo(i)) end
            return select(1, GetAddOnInfo(i))
        end)
        if okn and type(name) == "string" and name:upper():find("^Cohors") then
            local okv, ver = pcall(function()
                if C_AddOns and C_AddOns.GetAddOnMetadata then return C_AddOns.GetAddOnMetadata(name, "Version") end
                return GetAddOnMetadata(name, "Version")
            end)
            out[#out + 1] = name .. " v" .. tostring(okv and ver or "?")
        end
    end
    return out
end

local diagLines    -- définies plus bas
local finishCollect
local recTickSafe   -- moteur recettes (défini plus bas)
local progressUpdate  -- fenêtre de progression (définie plus bas)
local recEngine    -- moteur recettes, exclu du calendrier (défini plus bas)
local recOnTradeSkillOpened  -- réaction à l'ouverture d'une fenêtre de métier (définie plus bas)
local recSaveNow            -- sauvegarde immédiate des recettes (définie plus bas)

-- ------------------------------------------------------------------- export
local function buildExport()
    local parts = {}
    parts[#parts + 1] = '{"v":1,"ver":"' .. jsonEsc(ADDON_VER) .. '"'
    parts[#parts + 1] = ',"player":"' .. jsonEsc(UnitName("player") or "?") .. '"'
    parts[#parts + 1] = ',"realm":"' .. jsonEsc(GetRealmName() or "?") .. '"'
    parts[#parts + 1] = ',"at":' .. jsonNum(time()) .. ',"events":['
    for i, e in ipairs(results) do
        local ev = {}
        ev[#ev + 1] = '{"id":' .. jsonNum(e.id)
        ev[#ev + 1] = ',"title":"' .. jsonEsc(e.title) .. '"'
        ev[#ev + 1] = ',"date":"' .. jsonEsc(e.date) .. '"'
        ev[#ev + 1] = ',"ts":' .. jsonNum(e.ts)
        ev[#ev + 1] = ',"type":' .. jsonNum(e.etype)
        ev[#ev + 1] = ',"inv":['
        for j, inv in ipairs(e.invites or {}) do
            if j > 1 then ev[#ev + 1] = "," end
            ev[#ev + 1] = '{"n":"' .. jsonEsc(inv.n) .. '","s":' .. jsonNum(inv.s or -1)
            if inv.t then ev[#ev + 1] = ',"t":' .. jsonNum(inv.t) end
            ev[#ev + 1] = "}"
        end
        ev[#ev + 1] = "]}"
        if i > 1 then parts[#parts + 1] = "," end
        parts[#parts + 1] = table.concat(ev)
    end
    parts[#parts + 1] = "]}"
    return table.concat(parts)
end

local function readInvites()
    local invs = {}
    local ok, num = pcall(C_Calendar.GetNumInvites)
    local n = tonumber(ok and num or 0) or 0
    for j = 1, n do
        local ok2, inv = pcall(C_Calendar.EventGetInvite, j)
        if ok2 and type(inv) == "table" then
            local okn, name = pcall(function() return inv.name or inv.invitee or inv.characterName end)
            local okS, st = pcall(function() return inv.inviteStatus or inv.status end)
            if okn and name and tostring(name) ~= "" then
                local entry = { n = tostring(name), s = (okS and tonumber(st)) or -1 }
                invs[#invs + 1] = entry
            end
        end
    end
    return invs
end

finishCollect = function()
    if not collecting then return end
    collecting = false
    engine = nil
    restoreCalendar()
    Cohors_DB.export = buildExport()
    Cohors_DB.export_at = time()
    Cohors_DB.player = UnitName("player")
    if showDetails then pcall(showDetails) end   -- résumé détaillé au chat (le champ reste copiable)
    local okd, lines = pcall(diagLines)
    if okd and type(lines) == "table" then
        lines[#lines + 1] = ("résultat : %d événement(s) collecté(s)"):format(#results)
        for i, e in ipairs(results) do
            if i <= 10 then
                lines[#lines + 1] = ("  collecté : %s | %s | %d réponse(s)"):format(
                    tostring(e.date), tostring(e.title), #(e.invites or {}))
            end
        end
        lines[#lines + 1] = ""
        lines[#lines + 1] = "— trace —"
        lines[#lines + 1] = tostring(Cohors_DB.trace or "?")
        Cohors_DB.diag = table.concat(lines, "\n")
        Cohors_DB.diag_at = time()
    end
    local nresp = 0
    for _, e in ipairs(results) do
        nresp = nresp + #(e.invites or {})
    end
    if #results == 0 then
        msg("aucun événement trouvé. Ouvre le calendrier du jeu (touche C) pour vérifier, puis /cohors. "
            .. "(rapport enregistré : /reload puis envoie le fichier Cohors.lua)")
    else
        msg(("%d raid(s) lu(s), %d réponse(s) — la chaîne à coller sur le site est dans l'onglet Calendrier (ou /cohors export).")
            :format(#results, nresp))
    end
    progressUpdate(("calendrier — terminé : %d raid(s), %d réponse(s)"):format(#results, nresp), 1, true)
    -- fenêtre ouverte : on montre l'onglet Calendrier, où la chaîne attend d'être copiée
    if ui and ui:IsShown() and panelShow then pcall(panelShow, "collecter") end
    if Cohors_Refresh then Cohors_Refresh() end
end

-- Scan du mois affiché : renvoie les événements avec (shift du mois, jour, index).
local function scanViewedMonth(shift)
    local out = {}
    local okM, mi = pcall(C_Calendar.GetMonthInfo, 0)
    local numDays = 31
    if okM and type(mi) == "table" then
        local nd = tonumber(mi.numDays)
        if nd then numDays = nd end
    end
    for day = 1, numDays do
        local okN, n = pcall(C_Calendar.GetNumDayEvents, 0, day)
        local n2 = tonumber(okN and n or 0) or 0
        for i = 1, n2 do
            local okE, e = pcall(C_Calendar.GetDayEvent, 0, day, i)
            if okE and type(e) == "table" and (e.calendarType or "") ~= "HOLIDAY" then
                local date, ts = timeFields(e.startTime)
                out[#out + 1] = { id = e.eventID or 0, title = e.title or "?", date = date, ts = ts,
                                  etype = e.eventType or 0, shift = shift, day = day, idx = i }
            end
        end
    end
    return out
end

local function filterWindow(list)
    local now = time()
    local limit = now + WINDOW_DAYS * 86400
    local out = {}
    for _, e in ipairs(list) do
        local keep
        if e.ts and e.ts > 0 then
            keep = e.ts >= now - 86400 and e.ts <= limit
        else
            keep = true -- date illisible : on garde (le site filtrera)
        end
        if keep then out[#out + 1] = e end
        if #out >= MAX_EVENTS then break end
    end
    return out
end

-- ------------------------------------------- fenêtre de progression (exports)
-- Petite fenêtre autonome, construite à la demande, qui montre l'avancement
-- des exports (recettes, calendrier) : barre + pourcentage + détail vivant.
-- Elle s'affiche même quand le panneau principal est fermé, se laisse déplacer,
-- et disparaît quelques secondes après la fin. Toute construction ratée est
-- sans conséquence (l'addon continue, l'erreur est notée dans le rapport).
local pWin, pBar, pBarText, pLabel, pHideAt, pOpenBtn, pRecMode

local function buildProgress()
    if pWin then return true end
    local okB, errB = pcall(function()
        local okF, frame = pcall(CreateFrame, "Frame", "CohorsProgressFrame", UIParent,
            BackdropTemplateMixin and "BackdropTemplate" or nil)
        if not okF or not frame then
            frame = CreateFrame("Frame", nil, UIParent, BackdropTemplateMixin and "BackdropTemplate" or nil)
        end
        pWin = frame
        pWin:SetSize(440, 100)
        pWin:SetPoint("TOP", UIParent, "TOP", 0, -170)
        pWin:SetFrameStrata("HIGH")
        pWin:SetMovable(true)
        pWin:EnableMouse(true)
        pWin:RegisterForDrag("LeftButton")
        pWin:SetScript("OnDragStart", pWin.StartMoving)
        pWin:SetScript("OnDragStop", pWin.StopMovingOrSizing)
        if pWin.SetBackdrop then
            pWin:SetBackdrop({
                bgFile = "Interface\\DialogFrame\\UI-DialogBox-Background",
                edgeFile = "Interface\\DialogFrame\\UI-DialogBox-Border",
                tile = true, tileSize = 16, edgeSize = 24,
                insets = { left = 4, right = 4, top = 4, bottom = 4 },
            })
        end
        local title = pWin:CreateFontString(nil, "OVERLAY", "GameFontNormal")
        title:SetPoint("TOP", 0, -8)
        title:SetText("Cohors — progression")
        pLabel = pWin:CreateFontString(nil, "OVERLAY", "GameFontNormalSmall")
        pLabel:SetPoint("TOP", 0, -24)
        pLabel:SetWidth(408)
        pLabel:SetJustifyH("CENTER")
        pLabel:SetWordWrap(true)
        pLabel:SetText("…")
        pBar = CreateFrame("StatusBar", nil, pWin)
        pBar:SetSize(400, 16)
        pBar:SetPoint("TOP", 0, -54)
        pBar:SetStatusBarTexture("Interface\\TargetingFrame\\UI-StatusBar")
        pBar:SetMinMaxValues(0, 100)
        pBar:SetValue(0)
        if pBar.SetStatusBarColor then pBar:SetStatusBarColor(0.69, 0.0, 0.18, 1) end
        pBarText = pBar:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
        pBarText:SetPoint("CENTER")
        pBarText:SetText("0 %")
        -- « Ouvrir » : son CLIC est un événement matériel — le seul contexte dans lequel le
        -- client accepte C_TradeSkillUI.OpenTradeSkill. C'est LE moyen d'ouvrir les métiers
        -- depuis l'addon (un clic par métier).
        pOpenBtn = CreateFrame("Button", "CohorsProgressOpenBtn", pWin, "UIPanelButtonTemplate")
        pOpenBtn:SetSize(250, 22)
        pOpenBtn:SetPoint("TOP", 0, -76)
        pOpenBtn:SetText("Ouvrir le métier suivant")
        pOpenBtn:SetScript("OnClick", function()
            local okN, errN = pcall(Cohors_OpenNext)
            if not okN then
                Cohors_DB.last_error = "ouvrir : " .. tostring(errN)
                msg("erreur (ouvrir) — " .. tostring(errN))
            end
        end)
        pOpenBtn:Hide()   -- visible UNIQUEMENT pendant l'export des recettes (mode guidé)
        pWin:Hide()
        pWin:SetScript("OnUpdate", function()
            if pHideAt and GetTime() >= pHideAt then
                pHideAt = nil
                pWin:Hide()
            end
        end)
    end)
    if not okB then
        Cohors_DB.ui_error = "progression : " .. tostring(errB)
        pWin = nil
        return false
    end
    return true
end

-- progressUpdate(label, pct 0..1, done) — met à jour la ligne de statut du panneau
-- et la petite fenêtre ; done=true affiche 100 %, coche et referme après 8 s.
progressUpdate = function(label, pct, done)
    if statusText then statusText:SetText(tostring(label or "prêt")) end
    if not buildProgress() or not pWin then return end
    if done then pRecMode = false end          -- fin de l'export recettes : plus de bouton « Ouvrir »
    if pOpenBtn then
        if pRecMode then pOpenBtn:Show() else pOpenBtn:Hide() end
    end
    if pWin.SetHeight then pWin:SetHeight(pRecMode and 100 or 72) end
    pWin:Show()
    if done then
        pBar:SetValue(100)
        pBarText:SetText("OK")  --  (UTF-8)
        pHideAt = GetTime() + 8
    else
        pHideAt = nil
        local v = math.floor(math.max(0, math.min(1, pct or 0)) * 100 + 0.5)
        pBar:SetValue(v)
        pBarText:SetText(v .. " %")
    end
end

-- bouton « Ouvrir » : met à jour son libellé (métier suivant) et son état.
local function progressButton(nextName, busy)
    if not pOpenBtn then return end
    if nextName then
        pRecMode = true
        if pWin and pWin.SetHeight then pWin:SetHeight(100) end
        pOpenBtn:Show()
        pOpenBtn:SetText("Ouvrir « " .. tostring(nextName) .. " »")
        pOpenBtn:Enable()
    else
        pOpenBtn:SetText(busy and "lecture en cours…" or "terminé")
        pOpenBtn:Disable()
    end
end

-- ------------------------------------------------- moteur piloté par OnUpdate
local function engineTick(now, force)
    local e = engine
    if not e then return end
    if now > e.deadline then
        dtrace("délai global dépassé")
        msg("collecte interrompue (délai global) — le rapport a été enregistré.")
        finishCollect()
        return
    end
    local ph = e.phase
    if ph == "scanPos" then
        if not force and now < e.await then return end
        positionView(e.shift)
        e.phase = "scanRead"
        e.await = now + (e.shift == 0 and 0.6 or MONTH_WAIT)
        e.status = ("balayage du mois +%d…"):format(e.shift)
        return
    elseif ph == "scanRead" then
        if not force and now < e.await then return end
        local found = scanViewedMonth(e.shift)
        dtrace(("mois +%d : %d événement(s)"):format(e.shift, #found))
        msg(("· mois +%d : %d événement(s)"):format(e.shift, #found))
        for _, ev in ipairs(found) do e.scanned[#e.scanned + 1] = ev end
        e.shift = e.shift + 1
        if e.shift <= e.maxShift then
            e.phase = "scanPos"
            e.await = 0
        else
            local list = filterWindow(e.scanned)
            if #list > 0 then
                e.queue = list
                e.qi = 1
                e.phase = "openPos"
                e.await = 0
                dtrace(("%d événement(s) à ouvrir"):format(#list))
                msg(("%d événement(s) à collecter…"):format(#list))
            elseif not e.rescan then
                e.rescan = true
                e.phase = "rescanPos"
                e.await = now + 2.0
                e.status = "nouvelle tentative…"
            else
                finishCollect()
            end
        end
        return
    elseif ph == "rescanPos" then
        if not force and now < e.await then return end
        e.scanned = {}
        e.shift = 0
        e.phase = "scanPos"
        e.await = 0
        return
    elseif ph == "openPos" then
        if e.qi > #e.queue then
            dtrace("ouvertures terminées")
            finishCollect()
            return
        end
        if not force and now < e.await then return end
        local ev = e.queue[e.qi]
        e.current = ev
        positionView(ev.shift)
        e.phase = "openFire"
        e.await = now + OPEN_WAIT
        e.status = ("ouverture %d/%d…"):format(e.qi, #e.queue)
        return
    elseif ph == "openFire" then
        if not force and now < e.await then return end
        local ev = e.current
        dtrace(("ouverture #%d : %s (%s)"):format(e.qi, tostring(ev.title), tostring(ev.date)))
        e.eventAt = nil
        local okc, opened = pcall(C_Calendar.OpenEvent, 0, ev.day, ev.idx)
        if (not okc) or opened == false then
            dtrace("  · ouverture impossible")
            recordEvent(ev, {})
            e.current = nil
            e.qi = e.qi + 1
            e.phase = "openPos"
            e.await = now + 0.1
            return
        end
        e.phase = "openWait"
        e.await = now + EVENT_TIMEOUT
        return
    elseif ph == "openWait" then
        local ev = e.current
        if (e.eventAt and now >= e.eventAt + 0.3) or force then
            local invs = readInvites()
            dtrace(("  · %d réponse(s)"):format(#invs))
            msg(("· %s — %d réponse(s)"):format(tostring(ev.title), #invs))
            recordEvent(ev, invs)
            pcall(C_Calendar.CloseEvent)
            e.current = nil
            e.qi = e.qi + 1
            e.phase = "openPos"
            e.await = now + 0.2
            return
        end
        if now >= e.await then
            dtrace("  · pas de réponse du calendrier (délai)")
            recordEvent(ev, {})
            e.current = nil
            e.qi = e.qi + 1
            e.phase = "openPos"
            e.await = now + 0.2
        end
        return
    end
end

local function engineTickSafe(force)
    if not engine then return end
    local ok, err = pcall(engineTick, GetTime(), force)
    if not ok then
        local t = tostring(err)
        Cohors_DB.last_error = "moteur : " .. t
        dtrace("ERREUR moteur : " .. t)
        msg("erreur (moteur) — " .. t)
        pcall(finishCollect)
    end
    if engine then
        local e = engine
        local pct, step
        if e.phase == "openPos" or e.phase == "openFire" or e.phase == "openWait" then
            local nq = #(e.queue or {})
            pct = 0.5 + 0.5 * (((e.qi or 1) - 1) / math.max(1, nq))
            step = ("raids %d/%d"):format(math.min(e.qi or 1, math.max(1, nq)), math.max(1, nq))
        else
            local nm = (e.maxShift or 0) + 1
            pct = ((e.shift or 0) / math.max(1, nm)) * 0.5
            step = ("mois %d/%d"):format(math.min((e.shift or 0) + 1, nm), nm)
        end
        progressUpdate(("calendrier — %s · %s"):format(step, tostring(e.status or "")), pct)
    end
end

f:SetScript("OnUpdate", function()
    engineTickSafe()
    recTickSafe()
end)
-- pas de minuteur créé au chargement : la collecte avance par l'affichage (OnUpdate) et par les clics
-- (chaque clic sur « Collecter » force une étape, même si l'affichage ne tourne pas)
f:SetScript("OnEvent", function(_, event, arg1, ...)
    if event == "START_LOOT_ROLL" then
        if Cohors_LCOnRoll then Cohors_LCOnRoll(arg1) end
    elseif event == "ENCOUNTER_LOOT_RECEIVED" then
        if Cohors_LCOnLoot then Cohors_LCOnLoot(arg1, ...) end
    elseif event == "ENCOUNTER_START" then
        if Cohors_LCOnEncounter then Cohors_LCOnEncounter(arg1, ...) end
    elseif event == "ADDON_LOADED" then
        if arg1 == (ADDON_NAME or "Cohors") then
            if Cohors_DB.file_ok ~= ADDON_VER then
                msg("|cffff5555! chargement INCOMPLET du fichier (des fonctions manquent — " ..
                    "événements refusés : " .. tostring(Cohors_DB.bad_events or "aucun") ..
                    "). Signale-le.|r")
            end
            Cohors_DB.loaded_ver = ADDON_VER
            Cohors_DB.loaded_at = time()
            Cohors_DB.loaded_dossier = tostring(ADDON_NAME or "?")
            if Cohors_LCMigrate then pcall(Cohors_LCMigrate) end   -- identité complète (v1.17.0)
            local copies = cohorsCopies()
            if #copies > 1 then
                msg("|cffff5555ATTENTION : plusieurs dossiers Cohors détectés (" ..
                    table.concat(copies, ", ") .. ") — supprime les doublons !|r")
            end
            pcall(Cohors_BuildMinimapButton)
            if Cohors_DB.lc_txt and Cohors_LCHook then Cohors_LCHook() end   -- info-bulle loot
            msg(("v%s chargée (client %s · dossier « %s ») — %s"):format(ADDON_VER, tostring(clientIface()),
                tostring(ADDON_NAME or "?"),
                Cohors_DB.export and ("dernier export : " .. dateStr(Cohors_DB.export_at or 0) ..
                    " · /cohors pour ouvrir") or "/cohors pour ouvrir le panneau"))
        end
    elseif event == "CALENDAR_OPEN_EVENT" then
        if engine and engine.current then
            engine.eventAt = GetTime()
        end
    elseif event == "TRADE_SKILL_SHOW" or event == "TRADE_SKILL_UPDATE" then
        if recEngine and recOnTradeSkillOpened then pcall(recOnTradeSkillOpened) end
    elseif event == "PLAYER_ENTERING_WORLD" or event == "ZONE_CHANGED_NEW_AREA" then
        -- entrée dans une instance : petit délai (les infos de zone arrivent parfois juste après)
        if Cohors_WLZoneCheck then
            local run = function() pcall(Cohors_WLZoneCheck) end
            if C_Timer and C_Timer.After then pcall(C_Timer.After, 2, run) else run() end
        end
    elseif event == "PLAYER_LOGOUT" then
        -- /reload ou déconnexion : on écrit tout de suite ce qui a été lu (zéro perte)
        if recEngine and recSaveNow then recSaveNow() end
    end
end)
-- ! Inscrire un événement INCONNU fait planter TOUT le chargement du fichier (le client lève
-- « Attempt to register unknown event »). C'est arrivé en v1.8.0 avec TRADE_SKILL_UPDATE, retiré
-- du client : l'addon restait à moitié chargé et spammait « attempt to call a nil value ». Toute
-- inscription passe donc par un pcall, et les refus sont journalisés (visibles dans /cohors diag).
local function regEvent(ev)
    local ok, err = pcall(f.RegisterEvent, f, ev)
    if not ok then
        Cohors_DB.bad_events = (Cohors_DB.bad_events or "") .. ev .. " "
        dtrace("événement refusé par le client : " .. ev .. " (" .. tostring(err) .. ")")
    end
end
regEvent("ADDON_LOADED")
regEvent("CALENDAR_OPEN_EVENT")
regEvent("TRADE_SKILL_SHOW")
regEvent("PLAYER_LOGOUT")
regEvent("PLAYER_ENTERING_WORLD")
regEvent("ZONE_CHANGED_NEW_AREA")
regEvent("START_LOOT_ROLL")            -- loot council : objet mis en jet
regEvent("ENCOUNTER_LOOT_RECEIVED")    -- loot council : qui a reçu quoi (soirée)
regEvent("ENCOUNTER_START")            -- loot council : boss choisi au début du combat (v1.14.0)

function Cohors_Collect()
    if recEngine then
        msg("export des recettes en cours — attends la fin avant de lancer le calendrier.")
        return
    end
    if engine then
        local age = GetTime() - (engine.startedAt or 0)
        if age > 60 then
            msg(("collecte précédente bloquée (%d s) — réinitialisation…"):format(math.floor(age)))
            dtrace("réinitialisation forcée")
            engine = nil
            collecting = false
        else
            dtrace("clic : étape forcée (phase " .. tostring(engine.phase) .. ")")
            engineTickSafe(true)
            if engine then
                msg("étape forcée (« " .. tostring(engine.phase) .. " ») — reclique « Collecter » pour continuer.")
            else
                msg("étape forcée — collecte terminée.")
            end
            return
        end
    end
    collecting = true
    results = {}
    collectStartAt = time()
    Cohors_DB.last_error = nil
    Cohors_DB.trace = ("trace — %s (addon v%s · client %s · dossier « %s »)"):format(dateStr(time()),
        ADDON_VER, tostring(clientIface()), tostring(ADDON_NAME or "?"))
    dtrace("collecte démarrée")
    local now = GetTime()
    engine = {
        startedAt = now, deadline = now + GLOBAL_TIMEOUT,
        phase = "scanPos", shift = 0, maxShift = 2, await = now + 0.5,
        scanned = {}, queue = {}, qi = 1, rescan = false, status = "préparation…",
    }
    local cnow = nowCalendarTime()
    watchMonth = { month = cnow.month, year = cnow.year }
    openCalendarFrame()
    pcall(C_Calendar.OpenCalendar)
    pcall(C_Calendar.SetAbsMonth, cnow.month, cnow.year)
    local okA, ctEnd = pcall(C_DateAndTime.GetCalendarTimeFromEpoch, time() + WINDOW_DAYS * 86400)
    if okA and type(ctEnd) == "table" and ctEnd.month and ctEnd.year then
        engine.maxShift = math.max(0, math.min(3, (ctEnd.year * 12 + ctEnd.month) - (cnow.year * 12 + cnow.month)))
    end
    dtrace(("vue : mois +0 à +%d"):format(engine.maxShift))
    msg("lecture du calendrier de guilde…")
    progressUpdate("calendrier — préparation…", 0)
end

function Cohors_Reset()
    if engine or collecting then
        engine = nil
        collecting = false
        pcall(restoreCalendar)
        if pWin then pHideAt = nil; pWin:Hide() end
        if statusText then statusText:SetText("prêt") end
        msg("collecte réinitialisée — tu peux relancer.")
    else
        msg("rien à réinitialiser.")
    end
end

-- ------------------------------------------------------------------ diagnostic
diagLines = function()
    local L = {}
    L[#L + 1] = "Cohors diag — " .. dateStr(time())
    L[#L + 1] = ("addon v%s (TOC %s) · client %s · dossier « %s »"):format(ADDON_VER, tostring(tocVersion()),
        tostring(clientIface()), tostring(ADDON_NAME or "?"))
    if Cohors_DB.ui_error then
        L[#L + 1] = "erreur fenêtre : " .. tostring(Cohors_DB.ui_error)
    end
    L[#L + 1] = ("collecte : %s"):format(collecting and
        ("en cours depuis " .. dateStr(collectStartAt) .. " · phase " .. tostring(engine and engine.phase)) or "au repos")
    local copies = cohorsCopies()
    L[#L + 1] = "dossiers Cohors : " .. (#copies > 0 and table.concat(copies, ", ") or "?")
    if Cohors_DB.last_error then
        L[#L + 1] = "dernière erreur : " .. tostring(Cohors_DB.last_error)
    end
    L[#L + 1] = ("joueur %s — %s"):format(tostring(UnitName("player")), tostring(GetRealmName()))
    local okS, shown = pcall(function() return CalendarFrame and (CalendarFrame:IsShown() and "affiché" or "existe (fermé)") end)
    L[#L + 1] = "CalendarFrame : " .. tostring(okS and shown or "absent")
    local okQ, gt = pcall(C_DateAndTime.GetCurrentCalendarTime)
    if okQ and type(gt) == "table" then
        L[#L + 1] = ("heure calendrier : %s-%s-%s %s:%s"):format(tostring(gt.year), tostring(gt.month),
            tostring(gt.monthDay), tostring(gt.hour), tostring(gt.minute))
    end
    local okC, clubs = pcall(C_Club.GetSubscribedClubs)
    if okC and type(clubs) == "table" then
        L[#L + 1] = ("clubs : %d"):format(#clubs)
        for i, c in ipairs(clubs) do
            if i <= 5 then
                L[#L + 1] = ("  club %d : id=%s type=%s nom=%s"):format(i, tostring(c.clubId),
                    tostring(c.clubType), tostring(c.name))
            end
        end
    end
    local okG, gid = pcall(C_Club.GetGuildClubId)
    L[#L + 1] = "guildClubId : " .. tostring(okG and gid or "erreur")
    local ok1, n1 = pcall(C_Calendar.GetNumGuildEvents)
    L[#L + 1] = "GetNumGuildEvents : " .. tostring(ok1 and n1 or "erreur")
    if okG and gid then
        local okT, ct = pcall(C_DateAndTime.GetCurrentCalendarTime)
        local okT2, ct2 = pcall(C_DateAndTime.AdjustTimeByDays, okT and ct or nil, WINDOW_DAYS)
        if okT and okT2 and type(ct) == "table" and type(ct2) == "table" then
            local ok2, evs = pcall(C_Calendar.GetClubCalendarEvents, gid, ct, ct2)
            L[#L + 1] = "GetClubCalendarEvents : " .. tostring(ok2 and (type(evs) == "table" and #evs or "?") or "erreur")
            if ok2 and type(evs) == "table" then
                for i = 1, math.min(2, #evs) do
                    local e = evs[i]
                    local d = timeFields(e.startTime)
                    L[#L + 1] = ("  #%d %s | %s | id=%s"):format(i, tostring(e.title), tostring(d), tostring(e.eventID))
                end
            end
        else
            L[#L + 1] = "GetClubCalendarEvents : dates indisponibles"
        end
    end
    local okM, mi = pcall(C_Calendar.GetMonthInfo, 0)
    if okM and type(mi) == "table" then
        L[#L + 1] = ("mois affiché : %s/%s (%s jours)"):format(tostring(mi.month), tostring(mi.year), tostring(mi.numDays))
    end
    for off = 0, 2 do
        local total = 0
        local samples = {}
        local numDays = 0
        local okMo, mio = pcall(C_Calendar.GetMonthInfo, off)
        if okMo and type(mio) == "table" then numDays = tonumber(mio.numDays) or 31 end
        for day = 1, numDays do
            local okN, n = pcall(C_Calendar.GetNumDayEvents, off, day)
            n = tonumber(okN and n or 0) or 0
            total = total + n
            for i = 1, n do
                if #samples < 3 then
                    local okE, e = pcall(C_Calendar.GetDayEvent, off, day, i)
                    if okE and type(e) == "table" then
                        local d = timeFields(e.startTime)
                        samples[#samples + 1] = ("j%s #%s [%s] %s (%s)"):format(tostring(day), tostring(i),
                            tostring(e.calendarType), tostring(e.title), tostring(d))
                    end
                end
            end
        end
        L[#L + 1] = ("offset %d : %d événement(s) au total"):format(off, total)
        for _, s in ipairs(samples) do L[#L + 1] = "   " .. s end
    end
    L[#L + 1] = ("recettes exportées : %s (total %s)"):format(
        Cohors_DB.recipes and (dateStr(Cohors_DB.recipes_at or 0)) or "aucune", tostring(Cohors_DB.recipes_total or 0))
    if engine then
        L[#L + 1] = "collecte calendrier en cours : phase " .. tostring(engine.phase)
    end
    if recEngine then
        L[#L + 1] = ("export recettes en cours : métier %d/%d, phase %s"):format(
            recEngine.pi or 0, (recEngine.progs and #recEngine.progs) or 0, tostring(recEngine.phase))
    end
    if Cohors_DB.rec_diag then
        L[#L + 1] = ("dernier rapport recettes : %s"):format(dateStr(Cohors_DB.rec_diag_at or 0))
        for line in tostring(Cohors_DB.rec_diag):gmatch("[^\n]+") do L[#L + 1] = "  " .. line end
    end
    if Cohors_DB.wl_at or (Cohors_DB.wl and #Cohors_DB.wl > 0) then
        L[#L + 1] = ("wishlist : %d objet(s), importée le %s — alerte %s"):format(#(Cohors_DB.wl or {}),
            Cohors_DB.wl_at and dateStr(Cohors_DB.wl_at) or "?",
            Cohors_DB.wl_alert == false and "désactivée" or "activée")
    end
    if Cohors_DB.wl_last then
        L[#L + 1] = ("dernier scan d'instance : %s (%s)"):format(tostring(Cohors_DB.wl_last),
            dateStr(Cohors_DB.wl_last_at or 0))
    end
    if Cohors_DB.wl_error then L[#L + 1] = "wishlist : " .. tostring(Cohors_DB.wl_error) end
    if Cohors_DB.bad_events then
        L[#L + 1] = "événements refusés par le client : " .. tostring(Cohors_DB.bad_events)
    end
    local ok3, ni = pcall(C_Calendar.GetNumInvites)
    L[#L + 1] = "GetNumInvites (événement ouvert) : " .. tostring(ok3 and ni or "erreur")
    return L
end

local function dumpDiag(writeFile)
    local L = diagLines()
    for _, line in ipairs(L) do
        msg(line)
    end
    if writeFile then
        Cohors_DB.diag = table.concat(L, "\n")
        Cohors_DB.diag_at = time()
        msg("rapport enregistré — tape /reload puis envoie le fichier "
            .. "WTF/Account/<compte>/SavedVariables/Cohors.lua")
    end
end

-- ------------------------------------------------- recettes des artisans (export)
-- Lit les recettes connues du personnage, PAR MÉTIER ET PAR EXTENSION
-- (paliers GetChildProfessionInfos, comme l'interface des métiers), et les
-- écrit dans Cohors_DB.recipes pour l'import sur le site (Préparation de raid, bouton importer).
-- Depuis la v1.8.0, le mode est GUIDÉ : C_TradeSkillUI.OpenTradeSkill est RÉSERVÉE aux
-- événements matériels (wiki : « restricted » + #hwevent) — un addon ne peut PAS ouvrir les
-- fenêtres de métier depuis une boucle. On lit donc les fenêtres que le JOUEUR ouvre
-- (TRADE_SKILL_SHOW + suivi périodique), palier par palier, en lui disant quoi ouvrir ; une
-- relance douce de l'ouverture est tentée (acceptée depuis un clic, ignorée sinon — jamais d'erreur).
recEngine = nil   -- (déclaré plus haut : Cohors_Collect le consulte)
local recResults = {}
local recApiNotes = {}  -- API en échec : notées, plus jamais d'échec silencieux
local recTiers = {}     -- stats par métier/palier pour le rapport
local REC_IDLE_TIMEOUT = 600   -- sans aucune activité (métier lu / fenêtre ouverte) : on clôt

local function itemName(id)
    if not id or id <= 0 then return "" end
    local ok, name = pcall(function()
        return C_Item.GetItemNameByID(id) or select(1, C_Item.GetItemInfo(id))
    end)
    if ok and type(name) == "string" and name ~= "" then return name end
    return ""
end

local function recProfs()
    local out = {}
    local ok, p1, p2, p3, p4, p5 = pcall(GetProfessions)
    if not ok then return out end
    for _, idx in ipairs({ p1, p2, p3, p4, p5 }) do
        if idx then
            -- GetProfessionInfo(index) : name, icon, lvl, max, nb, offset, skillLine, ...
            local info = { pcall(GetProfessionInfo, idx) }
            local name, skillLine = info[2], info[8]
            if info[1] and name and tonumber(skillLine) and tonumber(skillLine) > 0 then
                out[#out + 1] = { name = tostring(name), skillLine = skillLine }
            end
        end
    end
    return out
end

-- Liste des recettes du métier ouvert + provenance. C_TradeSkillUI.GetAllRecipeIDs()
-- est l'API ACTUELLE (elle ignore tous les filtres et inclut les recettes NON apprises :
-- d'où le filtre `learned` ci-dessous). GetFilteredRecipeIDs a disparu du client actuel
-- (page wiki supprimée) — on la garde en secours pour les vieux clients. Les échecs
-- d'API sont NOTÉS : avant, un pcall muet rendait « 0 recette » sans aucune explication.
local function recIds()
    local okA, all = pcall(C_TradeSkillUI.GetAllRecipeIDs)
    if okA and type(all) == "table" and #all > 0 then return all, "GetAllRecipeIDs" end
    if not okA then recApiNotes.GetAllRecipeIDs = tostring(all) end
    local okF, fids = pcall(C_TradeSkillUI.GetFilteredRecipeIDs)
    if okF and type(fids) == "table" and #fids > 0 then return fids, "GetFilteredRecipeIDs" end
    if not okF then recApiNotes.GetFilteredRecipeIDs = tostring(fids) end
    return {}, "vide"
end

local function recApiWhy()
    local notes = {}
    for k in pairs(recApiNotes) do notes[#notes + 1] = k end
    if #notes > 0 then
        table.sort(notes)
        return "API en échec : " .. table.concat(notes, ", ")
    end
    return "liste vide (fenêtre de métier pas prête ?)"
end

local function collectProfession(eName, eRank)
    local out = {}
    local seen = {}
    local ids, src = recIds()
    local stats = { ids = #ids, kept = 0, unlearned = 0, disabled = 0, err_info = 0, mats = 0 }
    for _, rid in ipairs(ids) do
        local oki, info = pcall(C_TradeSkillUI.GetRecipeInfo, rid)
        if not oki then
            stats.err_info = stats.err_info + 1
            recApiNotes.GetRecipeInfo = tostring(info)
        elseif type(info) == "table" and info.name then
            if info.learned == false then
                stats.unlearned = stats.unlearned + 1
            elseif info.disabled == true then
                stats.disabled = stats.disabled + 1
            elseif info.isGatheringRecipe == true or info.isDummyRecipe == true then
                stats.skipped = (stats.skipped or 0) + 1   -- récolte/artifices : hors artisanat
            elseif not seen[info.name] then
                seen[info.name] = true
                local mats = {}
                local oks, sch = pcall(C_TradeSkillUI.GetRecipeSchematic, rid, false)
                if oks and type(sch) == "table" then
                    for _, slot in ipairs(sch.reagentSlotSchematics or {}) do
                        local qty = tonumber(slot.quantityRequired) or 0
                        for _, r in ipairs(slot.reagents or {}) do
                            local iid = tonumber(r.itemID) or 0
                            if iid > 0 then
                                mats[#mats + 1] = { iid, itemName(iid), qty }
                                break
                            end
                        end
                    end
                elseif not oks then
                    recApiNotes.GetRecipeSchematic = tostring(sch)
                end
                stats.mats = stats.mats + #mats
                stats.kept = stats.kept + 1
                out[#out + 1] = { n = tostring(info.name), i = info.recipeID or rid,
                                  e = eName or "", t = eRank or 0, m = mats }
            end
        end
    end
    return out, src, stats
end

local function recSave()
    local parts = {}
    parts[#parts + 1] = '{"v":1,"player":"' .. jsonEsc(UnitName("player") or "?") .. '"'
    parts[#parts + 1] = ',"realm":"' .. jsonEsc(GetRealmName() or "?") .. '"'
    parts[#parts + 1] = ',"at":' .. jsonNum(time()) .. ',"professions":['
    local firstP = true
    for _, prof in ipairs(recResults) do
        if not firstP then parts[#parts + 1] = "," end
        firstP = false
        parts[#parts + 1] = '{"name":"' .. jsonEsc(prof.name) .. '","recipes":['
        local firstR = true
        for _, r in ipairs(prof.recipes or {}) do
            if not firstR then parts[#parts + 1] = "," end
            firstR = false
            parts[#parts + 1] = '{"n":"' .. jsonEsc(r.n) .. '","i":' .. jsonNum(r.i)
                .. ',"e":"' .. jsonEsc(r.e or "") .. '","t":' .. jsonNum(r.t or 0) .. ',"m":['
            local firstM = true
            for _, m in ipairs(r.m or {}) do
                if not firstM then parts[#parts + 1] = "," end
                firstM = false
                parts[#parts + 1] = "[" .. jsonNum(m[1]) .. ',"' .. jsonEsc(m[2]) .. '",' .. jsonNum(m[3]) .. "]"
            end
            parts[#parts + 1] = "]}"
        end
        parts[#parts + 1] = "]}"
    end
    parts[#parts + 1] = "]}"
    Cohors_DB.recipes = table.concat(parts)
    Cohors_DB.recipes_at = time()
end
recSaveNow = function() pcall(recSave) end

local function recFinish(note)
    local e = recEngine
    if not e then return end
    recEngine = nil
    -- on ne ferme PAS la fenêtre du joueur : elle lui appartient, laissons-la ouverte
    -- (et on n'écrase pas une sauvegarde existante avec un export vide)
    local hadRecipes = false
    for _, prof in ipairs(recResults) do
        if #(prof.recipes or {}) > 0 then hadRecipes = true end
    end
    if hadRecipes or not Cohors_DB.recipes then pcall(recSave) end
    local total, exts = 0, {}
    for _, prof in ipairs(recResults) do
        for _, r in ipairs(prof.recipes or {}) do
            total = total + 1
            if r.e and r.e ~= "" and not exts[r.e] then exts[r.e] = true end
        end
    end
    Cohors_DB.recipes_total = total
    local L = {}
    L[#L + 1] = ("Cohors recettes — %s (addon v%s · client %s)"):format(dateStr(time()), ADDON_VER,
        tostring(clientIface()))
    L[#L + 1] = ("total : %d recette(s) sur %d palier(s)"):format(total, #recTiers)
    local ndone, skipNames = 0, {}
    for _ in pairs(e.done or {}) do ndone = ndone + 1 end
    for _, n in pairs(e.skipped or {}) do skipNames[#skipNames + 1] = tostring(n) end
    L[#L + 1] = ("métiers lus : %d/%d"):format(ndone, (e.progs and #e.progs) or 0)
    if #skipNames > 0 then
        table.sort(skipNames)
        L[#L + 1] = "métiers ignorés (pas de fenêtre standard) : " .. table.concat(skipNames, ", ")
    end
    for _, t in ipairs(recTiers) do
        L[#L + 1] = ("  %s · %s : %d recette(s) [%s — %d ids, %d non apprises, %d matériaux]")
            :format(t.prof, t.tier ~= "" and t.tier or "?", t.n, t.src, t.ids, t.unlearned, t.mats)
    end
    local apiNames = {}
    for k in pairs(recApiNotes) do apiNames[#apiNames + 1] = k end
    if #apiNames > 0 then
        table.sort(apiNames)
        L[#L + 1] = "API en échec : " .. table.concat(apiNames, ", ")
        for k, v in pairs(recApiNotes) do L[#L + 1] = ("  %s : %s"):format(k, tostring(v)) end
    end
    L[#L + 1] = "— trace —"
    L[#L + 1] = tostring(Cohors_DB.trace or "?")
    Cohors_DB.rec_diag = table.concat(L, "\n")
    Cohors_DB.rec_diag_at = time()
    msg(("%d recette(s) exportée(s)%s — tape /reload PUIS envoie le fichier WTF/Account/<compte>/SavedVariables/Cohors.lua au site (Moi > Mes recettes, importer le fichier) — facultatif, le site les lit aussi depuis Blizzard.")
        :format(total, note and (" (" .. tostring(note) .. ")") or ""))
    if #apiNames > 0 then
        msg("! API recettes en échec : " .. table.concat(apiNames, ", ") .. " — détail via /cohors diag.")
    end
    progressUpdate(("recettes — terminé : %d recette(s)"):format(total), 1, true)
    progressButton(nil, false)
end

-- --------------------------------------------------------------- mode guidé
local function recRemaining()
    local out = {}
    local e = recEngine
    for _, p in ipairs((e and e.progs) or {}) do
        if not (e.done or {})[p.skillLine] and not (e.skipped or {})[p.skillLine] then
            out[#out + 1] = p.name
        end
    end
    return out
end

local function recNextProf()
    local e = recEngine
    for _, p in ipairs((e and e.progs) or {}) do
        if not (e.done or {})[p.skillLine] and not (e.skipped or {})[p.skillLine] then return p end
    end
end

local function recDoneCount()
    local n = 0
    for _ in pairs((recEngine and recEngine.done) or {}) do n = n + 1 end
    for _ in pairs((recEngine and recEngine.skipped) or {}) do n = n + 1 end
    return n
end

-- Quel métier est ouvert dans l'interface ? (nil si rien, parentID si inconnu/déjà lu)
local function recDetectOpenProf()
    local e = recEngine
    if not e then return nil end
    local parentID
    local okc, infos = pcall(C_TradeSkillUI.GetChildProfessionInfos)
    if okc and type(infos) == "table" and infos[1] then parentID = tonumber(infos[1].parentProfessionID) end
    if not parentID then
        local okg, cinf = pcall(C_TradeSkillUI.GetChildProfessionInfo)
        if okg and type(cinf) == "table" then parentID = tonumber(cinf.parentProfessionID) end
    end
    if not parentID then return nil end
    for _, p in ipairs(e.progs) do
        if tonumber(p.skillLine) == parentID then
            if e.done[p.skillLine] then return nil, parentID end
            return p, parentID
        end
    end
    return nil, parentID
end

local function recBeginProfession(prof)
    local e = recEngine
    if not e or not prof or e.busy then return end
    e.busy = { prof = prof, phase = "childs", attempts = 0, childs = {}, ci = 1, total = 0,
               await = GetTime() + 0.8 }
    e.openPending = nil
    e.lastActionAt = GetTime()
    dtrace(("fenêtre ouverte : %s — lecture"):format(prof.name))
    msg(("lecture de « %s »…"):format(prof.name))
    progressUpdate(("recettes — %s : lecture…"):format(prof.name),
        recDoneCount() / math.max(1, (e.progs and #e.progs) or 1), false)
end

local function recProfessionDone(why)
    local e = recEngine
    if not e or not e.busy then return end
    local cur = e.busy
    local prof = cur.prof
    e.done[prof.skillLine] = true
    e.busy = nil
    e.lastActionAt = GetTime()
    pcall(recSave)   -- sauvegarde INCRÉMENTALE : rien ne se perd si on s'arrête en route
    local note = why
    if not note and (cur.total or 0) == 0 then
        note = (next(recApiNotes) and recApiWhy()) or "aucune recette (normal hors artisanat)"
    end
    dtrace(("métier lu : %s — %d recette(s)%s"):format(prof.name, cur.total or 0,
        note and (" (" .. note .. ")") or ""))
    msg(("OK — %s : %d recette(s)%s."):format(prof.name, cur.total or 0,
        note and (" (" .. note .. ")") or ""))
    local left = recRemaining()
    if #left == 0 then
        recFinish(nil)
    else
        msg(("métier(s) restant(s) : %s — ouvre une fenêtre de métier."):format(table.concat(left, ", ")))
    end
end

recOnTradeSkillOpened = function()
    local e = recEngine
    if not e or e.busy then return end
    local prof = recDetectOpenProf()
    if prof then
        recBeginProfession(prof)
    end
end

recTick = function(now, force)
    local e = recEngine
    if not e then return end
    if now > (e.lastActionAt or e.started or 0) + REC_IDLE_TIMEOUT then
        dtrace("recettes : délai d'inactivité dépassé")
        recFinish("délai dépassé")
        return
    end
    local cur = e.busy
    if not cur then
        -- un métier est-il ouvert ? (le joueur a peut-être déjà la fenêtre sous les yeux)
        local prof, openID = recDetectOpenProf()
        if prof then recBeginProfession(prof); return end
        if openID and openID ~= e.saidOpen then
            e.saidOpen = openID
            local pn = "?"
            for _, p in ipairs(e.progs) do
                if tonumber(p.skillLine) == openID then pn = p.name end
            end
            dtrace(("fenêtre ignorée : %s (déjà lue ?)"):format(pn))
            msg(("« %s » est déjà lue — ouvre un des métiers restants."):format(pn))
        elseif not openID then
            e.saidOpen = nil
        end
        -- ouverture demandée (clic « Ouvrir » accepté) mais aucune fenêtre STANDARD n'apparaît :
        -- après 8 s on l'ignore et on passe au suivant. C'est le cas de l'archéologie (interface
        -- de fouilles, pas une fenêtre de métier). Rien n'est bloqué : s'il finit par s'ouvrir
        -- comme un vrai métier, il sera lu quand même.
        if e.openPending and now >= (e.openPending.at or 0) + 8 then
            local op = e.openPending
            e.openPending = nil
            if not (e.done or {})[op.skillLine] then
                e.skipped = e.skipped or {}
                e.skipped[op.skillLine] = op.name
                dtrace(("métier ignoré (fenêtre jamais ouverte) : %s"):format(op.name))
                msg(("! « %s » ne s'ouvre pas comme un métier standard — ignoré (normal pour l'archéologie).")
                    :format(op.name))
                pcall(recSave)
                local left2 = recRemaining()
                if #left2 > 0 then
                    msg(("reste : %s — clique « Ouvrir « %s » »."):format(table.concat(left2, ", "),
                        left2[1] or "?"))
                end
            end
        end
        local left = recRemaining()
        if #left == 0 then
            dtrace("recettes : terminé")
            recFinish(nil)
            return
        end
        local nxt = recNextProf()
        if now > (e.remindAt or 0) then
            e.remindAt = now + 45
            msg((" en attente — clique « Ouvrir « %s » » sur la barre de progression (ou ouvre-le à la main : Livre de sorts, onglet Métiers).")
                :format((nxt and nxt.name) or left[1] or "?"))
        end
        -- relance douce : acceptée par le client seulement depuis un clic/commande matériel,
        -- ignorée le reste du temps — jamais d'erreur, jamais bloquant.
        if now > (e.retryAt or 0) and nxt then
            e.retryAt = now + 3
            pcall(C_TradeSkillUI.OpenTradeSkill, nxt.skillLine)
        end
        return
    end

    local prof = cur.prof
    -- la fenêtre du métier lu est-elle toujours ouverte ? (2 échecs consécutifs avant d'abandonner)
    if now > (cur.liveAt or 0) then
        cur.liveAt = now + 2
        local live = false
        local okc, infos = pcall(C_TradeSkillUI.GetChildProfessionInfos)
        if okc and type(infos) == "table" and infos[1] and
           tonumber(infos[1].parentProfessionID) == tonumber(prof.skillLine) then
            live = true
        else
            local okg, cinf = pcall(C_TradeSkillUI.GetChildProfessionInfo)
            if okg and type(cinf) == "table" and
               tonumber(cinf.parentProfessionID) == tonumber(prof.skillLine) then live = true end
        end
        if not live then
            cur.dead = (cur.dead or 0) + 1
            if cur.dead >= 2 then
                dtrace(("%s : fenêtre fermée en cours de lecture"):format(prof.name))
                recProfessionDone("fenêtre fermée")
                return
            end
        else
            cur.dead = 0
        end
    end

    local wait = (not force) and now < (cur.await or 0)
    if cur.phase == "childs" then
        if wait then return end
        local okc, ck = pcall(C_TradeSkillUI.GetChildProfessionInfos)
        if okc and type(ck) == "table" and #ck > 0 then
            cur.phase = "settle"; cur.settleUntil = now + 0.6
        elseif (cur.attempts or 0) > 8 then
            cur.phase = "settle"; cur.settleUntil = now
        else
            cur.attempts = (cur.attempts or 0) + 1; cur.await = now + 0.8
        end
        return
    end
    if wait then return end
    if cur.phase == "settle" then
        if not force and now < (cur.settleUntil or 0) then return end
        cur.phase = "collect"; cur.await = now + 0.05
        return
    elseif cur.phase == "collect" then
        -- UNE SEULE passe par métier : en jeu, GetAllRecipeIDs renvoie TOUT le métier (tous
        -- paliers confondus — vérifié dans la trace : mêmes 96/116/194 ids quel que soit le
        -- palier affiché). Basculer les paliers ne lisait donc rien de plus et DUPLIQUAIT
        -- toutes les recettes (Cuisine : 53 comptées 3 fois).
        local okc2, list, src, stats = pcall(collectProfession, "", 0)
        list = (okc2 and type(list) == "table") and list or {}
        stats = (okc2 and type(stats) == "table") and stats or {}
        recResults[#recResults + 1] = { name = prof.name, recipes = list }
        recTiers[#recTiers + 1] = { prof = prof.name, tier = "", n = #list,
                                    src = tostring(src or "?"), ids = stats.ids or 0,
                                    unlearned = stats.unlearned or 0, mats = stats.mats or 0,
                                    err_info = stats.err_info or 0 }
        cur.total = (cur.total or 0) + #list
        dtrace(("%s : %d recette(s) [%s : %d ids, %d non apprises]")
            :format(prof.name, #list, tostring(src or "?"), stats.ids or 0, stats.unlearned or 0))
        msg(("· %s : %d recette(s)"):format(prof.name, #list))
        recProfessionDone(nil)
        return
    end
end

recTickSafe = function(force)
    if not recEngine then return end
    local ok, err = pcall(recTick, GetTime(), force)
    if not ok then
        local t2 = tostring(err)
        Cohors_DB.last_error = "recettes : " .. t2
        dtrace("ERREUR recettes : " .. t2)
        msg("erreur (recettes) — " .. t2)
        pcall(recFinish, "erreur")
    end
    if recEngine then
        local e = recEngine
        local nprogs = math.max(1, (e.progs and #e.progs) or 1)
        local ndone = recDoneCount()
        local n = 0
        for _, prof in ipairs(recResults) do n = n + #(prof.recipes or {}) end
        local elapsed = math.floor(GetTime() - (e.started or GetTime()))
        local label, pct
        local cur = e.busy
        if cur then
            local sub
            if cur.phase == "childs" then
                sub = "lecture de la fenêtre…"
            elseif cur.phase == "collect" then
                sub = "lecture des recettes…"
            else
                sub = "préparation…"
            end
            label = ("recettes — %s : %s · %d recette(s) · %d s"):format(cur.prof.name, sub, n, elapsed)
            pct = ndone / nprogs
            progressButton(nil, true)
        else
            local left = recRemaining()
            local nxt = left[1]
            label = ("recettes — %d/%d lu(s) · clique « Ouvrir »%s · %d recette(s) · %d s")
                :format(ndone, nprogs, nxt and (" (« " .. nxt .. " »)") or "", n, elapsed)
            if #left > 1 then label = label .. " · reste : " .. table.concat(left, ", ") end
            pct = ndone / nprogs
            progressButton(nxt, false)
        end
        progressUpdate(label, pct)
    end
end

function Cohors_Recipes()
    if engine then
        msg("collecte du calendrier en cours — attends la fin (ou /cohors reset) avant l'export des recettes.")
        return
    end
    if recEngine then
        local age = GetTime() - (recEngine.started or 0)
        if age > 150 then
            msg("export précédent bloqué — réinitialisation…")
            recEngine = nil
        else
            local left = recRemaining()
            if #left == 0 then
                msg("export en cours — dernière étape…")
            else
                msg(("export en cours — reste : %s. Clique « Ouvrir « %s » » sur la barre de progression.")
                    :format(table.concat(left, ", "), left[1] or "?"))
                for _, p in ipairs(recEngine.progs) do
                    if not recEngine.done[p.skillLine] then
                        pcall(C_TradeSkillUI.OpenTradeSkill, p.skillLine)
                        break
                    end
                end
            end
            return
        end
    end
    local profs = recProfs()
    Cohors_DB.rec_trace = ("recettes — %s (addon v%s · client %s)"):format(dateStr(time()), ADDON_VER,
        tostring(clientIface()))
    if #profs == 0 then
        msg("aucun métier détecté sur ce personnage.")
        return
    end
    recResults = {}
    recApiNotes = {}
    recTiers = {}
    recEngine = {
        progs = profs, done = {}, busy = nil, started = GetTime(), lastActionAt = GetTime(),
        retryAt = GetTime() + 0.5,
    }
    pRecMode = true
    dtrace(("recettes : %d métier(s) — %s"):format(#profs, profs[1] and profs[1].name or "?"))
    local pnames = {}
    for _, p in ipairs(profs) do pnames[#pnames + 1] = p.name end
    msg(("lecture des recettes (%d métier(s) : %s). Ouvre tes fenêtres de métier (Livre de sorts, onglet Métiers) une par une : l'addon lit celle qui est ouverte et enchaîne.")
        :format(#profs, table.concat(pnames, ", ")))
    msg(("métier(s) à ouvrir : %s — ouvre chaque fenêtre (ou clique « Ouvrir » sur la barre de progression)."):format(table.concat(pnames, ", ")))
    progressUpdate(("recettes — clique « Ouvrir » : %s"):format(table.concat(pnames, ", ")), 0, false)
    progressButton(profs[1].name, false)
    -- tentative immédiate : la commande/le clic est un événement matériel, le client peut accepter
    pcall(C_TradeSkillUI.OpenTradeSkill, profs[1].skillLine)
end

-- Ouvre le prochain métier restant. À appeler depuis un CLIC (bouton ) ou une commande :
-- événement matériel = seul contexte où le client accepte OpenTradeSkill. Sans acceptation,
-- on l'explique et le joueur ouvre à la main.
function Cohors_OpenNext()
    if not recEngine then
        msg("lance d'abord « Recettes » (ou /cohors recettes).")
        return
    end
    local nextProf = recNextProf()
    if not nextProf then
        msg("tous les métiers sont lus")
        return
    end
    -- 2e clic sur un métier qui ne veut pas s'ouvrir (fenêtre non standard) : on l'ignore
    local op = recEngine.openPending
    if op and op.skillLine == nextProf.skillLine and GetTime() >= (op.at or 0) + 4 then
        recEngine.skipped = recEngine.skipped or {}
        recEngine.skipped[nextProf.skillLine] = nextProf.name
        recEngine.openPending = nil
        dtrace(("métier ignoré sur 2e clic : %s"):format(nextProf.name))
        msg(("« %s » ne s'ouvre pas comme un métier standard — ignorée (2e clic)."):format(nextProf.name))
        pcall(recSave)
        nextProf = recNextProf()
        if not nextProf then
            recFinish(nil)
            return
        end
    end
    local okCall, ret = pcall(C_TradeSkillUI.OpenTradeSkill, nextProf.skillLine)
    local accepted = okCall and ret == true
    dtrace(("ouverture demandée (clic) : %s — acceptée=%s"):format(nextProf.name, tostring(accepted)))
    if accepted then
        local prev = recEngine.openPending
        if not prev or prev.skillLine ~= nextProf.skillLine then
            recEngine.openPending = { name = nextProf.name, skillLine = nextProf.skillLine, at = GetTime() }
        end
    else
        recEngine.openPending = nil
        msg(("le client a refusé — ouvre « %s » à la main (Livre de sorts, onglet Métiers) ; s'il ne s'ouvre pas, reclique « Ouvrir » pour l'ignorer.")
            :format(nextProf.name))
    end
end

-- ------------------------------------------------------------------- wishlist
-- La wishlist du site (pièces + recettes) se colle ici, puis l'addon alerte en
-- entrant dans une instance quand un objet de la liste y tombe : les boss sont
-- retrouvés via le Journal d'aventure du client (rien à maintenir côté addon
-- quand un raid change — le client sait où ça tombe).
local wlAlertBtn, wlField, panelTab = nil, nil, "home"
local wlAlertWin, wlAlertTxt, wlAlertScroll
local wlItems, wlRecipes
local wlLastMap, wlLastAt = nil, 0

local WL_ACCENTS = {
    ["á"] = "a", ["à"] = "a", ["â"] = "a", ["ä"] = "a", ["ã"] = "a", ["å"] = "a",
    ["é"] = "e", ["è"] = "e", ["ê"] = "e", ["ë"] = "e",
    ["í"] = "i", ["ì"] = "i", ["î"] = "i", ["ï"] = "i",
    ["ó"] = "o", ["ò"] = "o", ["ô"] = "o", ["ö"] = "o", ["õ"] = "o",
    ["ú"] = "u", ["ù"] = "u", ["û"] = "u", ["ü"] = "u",
    ["ç"] = "c", ["ñ"] = "n", ["œ"] = "oe", ["æ"] = "ae",
    ["Á"] = "a", ["À"] = "a", ["Â"] = "a", ["Ä"] = "a", ["Ã"] = "a",
    ["É"] = "e", ["È"] = "e", ["Ê"] = "e", ["Ë"] = "e",
    ["Í"] = "i", ["Î"] = "i", ["Ï"] = "i",
    ["Ó"] = "o", ["Ô"] = "o", ["Ö"] = "o",
    ["Ú"] = "u", ["Ù"] = "u", ["Û"] = "u", ["Ü"] = "u",
    ["Ç"] = "c", ["Ñ"] = "n", ["Œ"] = "oe", ["Æ"] = "ae",
}

local function wlNorm(s)
    s = tostring(s or "")
    local ok, low = pcall(strlower, s)
    if not ok or type(low) ~= "string" then low = s:lower() end
    return (low:gsub(".", WL_ACCENTS))
end

local function wlCount()
    return #(Cohors_DB.wl or {})
end

local function wlBuildCache()
    wlItems, wlRecipes = {}, {}
    for _, e in ipairs(Cohors_DB.wl or {}) do
        if e.t == "recipe" then
            wlRecipes[#wlRecipes + 1] = { key = e.k, name = e.n, norm = wlNorm(e.n) }
        elseif e.k then
            wlItems[e.k] = e.n
        end
    end
end

local function wlStatusText()
    local n = wlCount()
    if n == 0 then return "Aucun objet importé — colle l'export du site puis clique « Importer la liste »." end
    local bad = tonumber(Cohors_DB.wl_bad) or 0
    return ("%d objet(s) — importé le %s%s"):format(n,
        Cohors_DB.wl_at and dateStr(Cohors_DB.wl_at) or "?",
        bad > 0 and (" · " .. tostring(bad) .. " ligne(s) ignorée(s)") or "")
end

local function wlParse(txt)
    local out, bad, n = {}, 0, 0
    for line in unpipe(txt):gmatch("[^\r\n]+") do
        local trimmed = line:match("^%s*(.-)%s*$")
        if n == 0 then
            if trimmed ~= "CohorsWL1" then
                return nil, "en-tête « CohorsWL1 » introuvable — copie bien tout l'export du site."
            end
        elseif trimmed ~= "" then
            local k, t, nm = trimmed:match("^(%-?%d+)|([%a]+)|(.+)$")
            if k and nm and (t == "item" or t == "recipe") then
                out[#out + 1] = { k = tonumber(k), t = t, n = nm }
            else
                bad = bad + 1
            end
        end
        n = n + 1
    end
    if n == 0 then return nil, "texte vide" end
    if #out == 0 then return nil, "aucune ligne valide" end
    return out, nil, bad
end

-- L'import se fait dans le champ PARTAGÉ du panneau principal (onglet « Wishlist »).
local function wlImport()
    local txt = (wlField and wlField:GetText()) or ""
    local list, err, bad = wlParse(txt)
    if not list then
        Cohors_DB.wl_error = tostring(err)
        if panelRefreshStatus then panelRefreshStatus() end
        msg("import wishlist refusé — " .. tostring(err))
        return
    end
    Cohors_DB.wl = list
    Cohors_DB.wl_at = time()
    Cohors_DB.wl_bad = bad or 0
    Cohors_DB.wl_error = nil
    wlBuildCache()
    if wlField then
        wlField:SetText(("Import réussi : %d objet(s)%s dans l'addon.\nL'alerte te préviendra en entrant dans un raid ou un donjon.")
            :format(#list, (bad or 0) > 0 and (", " .. tostring(bad) .. " ligne(s) ignoree(s),") or ""))
    end
    if panelRefreshStatus then panelRefreshStatus() end
    msg(("wishlist importée : %d objet(s)%s — alerte en instance %s.")
        :format(#list, (bad or 0) > 0 and (", " .. tostring(bad) .. " ligne(s) ignorée(s)") or "",
            Cohors_DB.wl_alert == false and "désactivée" or "activée"))
end

local function wlClear()
    Cohors_DB.wl = {}
    Cohors_DB.wl_at = nil
    Cohors_DB.wl_bad = 0
    wlBuildCache()
    if wlField then wlField:SetText("") end
    if panelRefreshStatus then panelRefreshStatus() end
    msg("wishlist vidée dans l'addon (celle du site n'est pas touchée).")
end

local function wlSyncAlertBtn()
    local on = Cohors_DB.wl_alert ~= false
    if wlAlertBtn and wlAlertBtn.SetText then
        wlAlertBtn:SetText("Alerte : " .. (on and "oui" or "non"))
    end
    if wlChk and wlChk.SetChecked then wlChk:SetChecked(on) end   -- (stub/BCC : méthode absente possible)
end

local function wlToggleAlert()
    Cohors_DB.wl_alert = not (Cohors_DB.wl_alert ~= false)
    wlSyncAlertBtn()
    msg("alerte en instance : " .. (Cohors_DB.wl_alert and "activée" or "désactivée") .. ".")
end

-- ------------------------------------------------------------------ lecture du butin
local function wlItemName(iid)
    local ok, nm = pcall(C_Item.GetItemInfo, iid)
    if ok and type(nm) == "string" and nm ~= "" then return nm end
    local ok2, nm2 = pcall(GetItemInfo, iid)
    if ok2 and type(nm2) == "string" then return nm2 or "" end
    return ""
end

-- Recette déjà apprise ? On demande au client le sort enseigné par l'objet, puis
-- on vérifie qu'il est connu. Toute étape indisponible => on considère « pas connue ».
local function wlRecipeKnown(iid)
    local okI, _n, link = pcall(C_Item.GetItemInfo, iid)
    if not okI or type(link) ~= "string" then return false end
    local okS, _sname, spellID = pcall(C_Item.GetItemSpell, link)
    if not okS or not spellID then return false end
    local okK, known = pcall(IsSpellKnown, spellID)
    return okK and known == true
end

-- ------------------------------------------------------- journal d'aventure (v1.14.0)
-- EJ_GetEncounterInfoByIndex renvoie name, description, journalEncounterID, rootSectionID, link,
-- journalInstanceID, dungeonEncounterID… — jusqu'à la 1.13 l'addon le lisait à tort comme
-- (id, nom) : le boss n'était pas sélectionné et la description s'affichait à la place du nom.
local function ejEncounter(i, jid)
    local r = { pcall(EJ_GetEncounterInfoByIndex, i, jid) }
    if not r[1] or r[2] == nil then return nil end
    if type(r[2]) == "number" then return r[2], tostring(r[3] or ""), nil end
    return tonumber(r[4]), tostring(r[2]), tonumber(r[8])
end

local function ejNumLoot()
    local n
    if C_EncounterJournal and C_EncounterJournal.GetNumLoot then
        local ok, v = pcall(C_EncounterJournal.GetNumLoot)
        if ok then n = v end
    end
    if type(n) ~= "number" and EJ_GetNumLoot then
        local ok, v = pcall(EJ_GetNumLoot)
        if ok then n = v end
    end
    n = tonumber(n) or 0
    if n > 500 then n = 500 end
    return n
end

local function ejLootInfo(j)
    if C_EncounterJournal and C_EncounterJournal.GetLootInfoByIndex then
        local ok, info = pcall(C_EncounterJournal.GetLootInfoByIndex, j)
        if ok and type(info) == "table" then return info end
    end
    if EJ_GetLootInfoByIndex then
        local ok, info = pcall(EJ_GetLootInfoByIndex, j)
        if ok and type(info) == "table" then return info end
    end
    return nil
end

-- Le journal filtre le butin (classe/spé du joueur, emplacement) : on lève les filtres le temps
-- de la lecture, puis on remet ceux du joueur.
local function ejAllLoot(fn)
    local cls, spec, slot
    local okF, c, s = pcall(EJ_GetLootFilter)
    if okF then cls, spec = c, s end
    local CEJ = C_EncounterJournal
    if CEJ and CEJ.GetSlotFilter then
        local okS, v = pcall(CEJ.GetSlotFilter)
        if okS then slot = v end
    end
    pcall(EJ_ResetLootFilter)
    if CEJ and CEJ.ResetSlotFilter then pcall(CEJ.ResetSlotFilter) end
    local ok, res = pcall(fn)
    if cls ~= nil then pcall(EJ_SetLootFilter, cls, spec or 0) end
    if slot ~= nil and CEJ and CEJ.SetSlotFilter then pcall(CEJ.SetSlotFilter, slot) end
    if not ok then error(res, 0) end
    return res
end

local function wlScanLoot()
    local hits = {}
    for j = 1, ejNumLoot() do
        local info = ejLootInfo(j)
        local iid = info and tonumber(info.itemID)
        if iid then
            if wlItems[iid] then
                hits[#hits + 1] = { iid = iid, name = wlItems[iid], why = "item" }
            elseif #wlRecipes > 0 then
                local nm = wlItemName(iid)
                local low = wlNorm(nm)
                if low ~= "" then
                    for _, r in ipairs(wlRecipes) do
                        if r.norm ~= "" and low:find(r.norm, 1, true) then
                            -- les recettes sont reconnues au nom (« Plans : <objet fabriqué> »)
                            if not wlRecipeKnown(iid) then
                                hits[#hits + 1] = { iid = iid, name = r.name, why = "recipe", drop = nm }
                            end
                            break
                        end
                    end
                end
            end
        end
    end
    return hits
end

local function wlInstance()
    local ok, name, iType, _diffID, diffName, _maxP, _dyn, _isDyn, mapID = pcall(GetInstanceInfo)
    if not ok or not mapID or not iType then return nil end
    if iType ~= "party" and iType ~= "raid" and iType ~= "scenario" then return nil end
    return { name = name or "?", itype = iType, mapID = mapID, diff = diffName or "" }
end

local function wlScan(inst)
    if not wlItems then wlBuildCache() end
    local jid = nil
    local okJ, j = pcall(EJ_GetInstanceForMap, inst.mapID)
    if okJ and j then jid = j end
    if not jid then return nil, "journal d'aventure introuvable pour cette instance" end
    if C_EncounterJournal and C_EncounterJournal.InstanceHasLoot then
        local okH, h = pcall(C_EncounterJournal.InstanceHasLoot, jid)
        if okH and h == false then return nil, "pas de butin au journal" end
    end
    local bosses, extra = {}, {}
    local okS, errS = pcall(ejAllLoot, function()
        pcall(EJ_SelectInstance, jid)
        for i = 1, 50 do
            local eid, ename = ejEncounter(i, jid)
            if not eid then break end
            pcall(EJ_SelectEncounter, eid)
            local hits = wlScanLoot()
            if #hits > 0 then
                bosses[#bosses + 1] = { name = (ename ~= "" and ename) or ("Boss " .. tostring(i)), items = hits }
            end
        end
        pcall(EJ_SelectInstance, jid)
        -- sans boss choisi, le journal liste le butin de TOUTE l'instance : on ne garde que ce qui
        -- n'est rattaché à aucun boss (sinon chaque objet apparaissait deux fois)
        local seen = {}
        for _, b in ipairs(bosses) do
            for _, it in ipairs(b.items) do seen[it.iid] = true end
        end
        for _, it in ipairs(wlScanLoot()) do
            if not seen[it.iid] then extra[#extra + 1] = it end
        end
    end)
    if not okS then return nil, "lecture du journal : " .. tostring(errS) end
    return { name = inst.name, diff = inst.diff, bosses = bosses, extra = extra }
end

-- ------------------------------------------------------------------ fenêtres
local function wlBuildAlertWin()
    if wlAlertWin then return true end
    local okB, errB = pcall(function()
        local frame = CreateFrame("Frame", nil, UIParent,
            BackdropTemplateMixin and "BackdropTemplate" or nil)
        wlAlertWin = frame
        frame:SetSize(430, 250)
        frame:SetPoint("TOP", UIParent, "TOP", 0, -120)
        frame:SetFrameStrata("DIALOG")
        frame:SetMovable(true)
        frame:EnableMouse(true)
        frame:SetClampedToScreen(true)
        frame:RegisterForDrag("LeftButton")
        frame:SetScript("OnDragStart", frame.StartMoving)
        frame:SetScript("OnDragStop", frame.StopMovingOrSizing)
        if frame.SetBackdrop then
            frame:SetBackdrop({
                bgFile = "Interface\\DialogFrame\\UI-DialogBox-Background",
                edgeFile = "Interface\\DialogFrame\\UI-DialogBox-Border",
                tile = true, tileSize = 16, edgeSize = 24,
                insets = { left = 4, right = 4, top = 4, bottom = 4 },
            })
        end
        local title = frame:CreateFontString(nil, "OVERLAY", "GameFontNormalLarge")
        title:SetPoint("TOPLEFT", 18, -12)
        title:SetText("Cohors — wishlist")
        local close = CreateFrame("Button", nil, frame, "UIPanelCloseButton")
        close:SetPoint("TOPRIGHT", -6, -6)
        local bg = CreateFrame("Frame", nil, frame)
        bg:SetPoint("TOPLEFT", 14, -44)
        bg:SetPoint("BOTTOMRIGHT", -14, 12)
        local bgt = bg:CreateTexture(nil, "BACKGROUND")
        bgt:SetAllPoints(true)
        bgt:SetColorTexture(0, 0, 0, 0.45)
        local sf = CreateFrame("ScrollFrame", nil, bg, "UIPanelScrollFrameTemplate")
        sf:SetPoint("TOPLEFT", 6, -6)
        sf:SetPoint("BOTTOMRIGHT", -26, 6)
        local eb = CreateFrame("EditBox", nil, sf)
        eb:SetMultiLine(true)
        eb:SetAutoFocus(false)
        eb:SetFontObject(ChatFontNormal)
        eb:SetWidth(360)
        eb:SetHeight(12)
        eb:SetTextInsets(2, 2, 2, 2)
        eb:SetScript("OnEscapePressed", function(self) self:ClearFocus() end)
        sf:SetScrollChild(eb)
        if sf.EnableMouseWheel then sf:EnableMouseWheel(true) end
        sf:SetScript("OnMouseWheel", function(self, delta)
            local sb = self.ScrollBar
            if sb and sb.SetValue then sb:SetValue((sb:GetValue() or 0) - (delta or 0) * 40) end
        end)
        wlAlertTxt, wlAlertScroll = eb, sf
    end)
    if not okB then
        Cohors_DB.wl_error = "fenêtre alerte : " .. tostring(errB)
        wlAlertWin = nil
        return false
    end
    return true
end

local function wlShow(inst, res)
    local lines, total = {}, 0
    for _, b in ipairs(res.bosses or {}) do
        for _i, _it in ipairs(b.items) do total = total + 1 end
    end
    total = total + #(res.extra or {})
    if total == 0 then return false end
    local head = ("%s%s — %d objet(s) de ta wishlist")
        :format(tostring(res.name or "?"), (res.diff ~= "" and (" (" .. tostring(res.diff) .. ")")) or "", total)
    lines[#lines + 1] = head
    for _, b in ipairs(res.bosses or {}) do
        local names = {}
        for _i, it in ipairs(b.items) do
            names[#names + 1] = it.name .. (it.why == "recipe" and " (recette)" or "")
        end
        for _w, wl in ipairs(wrapTxt("• " .. b.name .. " : " .. table.concat(names, ", "), 58)) do
            lines[#lines + 1] = wl
        end
    end
    if #(res.extra or {}) > 0 then
        local names = {}
        for _i, it in ipairs(res.extra) do names[#names + 1] = it.name end
        for _w, wl in ipairs(wrapTxt("• Autres (dans l'instance) : " .. table.concat(names, ", "), 58)) do
            lines[#lines + 1] = wl
        end
    end
    lines[#lines + 1] = ""
    lines[#lines + 1] = "Objet obtenu ? Retire-le de ta wishlist sur le site (Moi > Ma wishlist)."
    Cohors_DB.wl_last = ("%s — %d objet(s)"):format(tostring(res.name or "?"), total)
    Cohors_DB.wl_last_at = time()
    if not wlBuildAlertWin() then
        msg(head)
        if lines[2] then msg(lines[2]) end
        msg("(fenêtre indisponible — /cohors diag pour le rapport)")
        return false
    end
    local txt = table.concat(lines, "\n")
    local nl = 1
    for _ in txt:gmatch("\n") do nl = nl + 1 end
    if wlAlertTxt.SetHeight then wlAlertTxt:SetHeight(math.max(12, nl * 13 + 8)) end
    if wlAlertScroll and wlAlertScroll.ScrollBar and wlAlertScroll.ScrollBar.SetValue then
        wlAlertScroll.ScrollBar:SetValue(0)
    end
    wlAlertTxt:SetText(txt)
    wlAlertWin:Show()
    return true
end

function Cohors_WLZoneCheck(force)
    if not force then
        if Cohors_DB.wl_alert == false then return end
        if wlCount() == 0 then return end
    end
    local inst = wlInstance()
    if not inst then
        if force then msg("tu n'es pas dans une instance (raid, donjon ou scénario).") end
        return
    end
    local now = (GetTime and GetTime()) or 0
    if not force and wlLastMap == inst.mapID and (now - wlLastAt) < 45 then return end
    wlLastMap, wlLastAt = inst.mapID, now
    local res, why = wlScan(inst)
    if not res then
        Cohors_DB.wl_na = tostring(why)
        if force then
            msg(("wishlist : rien à signaler dans %s — %s."):format(tostring(inst.name or "?"), tostring(why)))
        end
        return
    end
    local shown = wlShow(inst, res)
    if not shown and force then
        msg(("wishlist : rien à signaler dans %s."):format(tostring(res.name or "?")))
    end
end

-- La wishlist s'importe dans le panneau principal (onglet « Wishlist ») : plus de 2e fenêtre.
function Cohors_Wishlist()
    buildPanel()
    if not ui then
        msg("fenêtre indisponible — /cohors diag pour le rapport.")
        return
    end
    if not ui:IsShown() then ui:Show() end
    if panelShow then pcall(panelShow, "wishlist") end
    if wlSyncAlertBtn then pcall(wlSyncAlertBtn) end
end


Cohors_WLImport = function() pcall(wlImport) end
Cohors_WLClear = function() pcall(wlClear) end
Cohors_WLToggleAlert = function() pcall(wlToggleAlert) end

-- ------------------------------------------------------------- loot council (v1.13.0)
-- Pour les officiers : l'export « CohorsLC1 » du site (page Calendrier → « Export loot ») dit qui
-- veut quel objet (wishlist, ⭐ prio, BIS), l'iLvl porté par emplacement et l'état du set de tier.
-- En jeu : au survol d'un objet (info-bulle) et quand un objet est mis en jet, l'addon résume
-- QUI EN A BESOIN parmi les joueurs du groupe ; il note aussi qui a reçu quoi pendant la soirée.
local LC_SLOTS = {
    INVTYPE_HEAD = { "HEAD" }, INVTYPE_NECK = { "NECK" }, INVTYPE_SHOULDER = { "SHOULDER" },
    INVTYPE_CLOAK = { "BACK" }, INVTYPE_CHEST = { "CHEST" }, INVTYPE_ROBE = { "CHEST" },
    INVTYPE_WRIST = { "WRIST" }, INVTYPE_HAND = { "HANDS" }, INVTYPE_WAIST = { "WAIST" },
    INVTYPE_LEGS = { "LEGS" }, INVTYPE_FEET = { "FEET" },
    INVTYPE_FINGER = { "FINGER_1", "FINGER_2" }, INVTYPE_TRINKET = { "TRINKET_1", "TRINKET_2" },
    INVTYPE_WEAPON = { "MAIN_HAND", "OFF_HAND" }, INVTYPE_2HWEAPON = { "MAIN_HAND" },
    INVTYPE_WEAPONMAINHAND = { "MAIN_HAND" }, INVTYPE_RANGED = { "MAIN_HAND" },
    INVTYPE_RANGEDRIGHT = { "MAIN_HAND" }, INVTYPE_WEAPONOFFHAND = { "OFF_HAND" },
    INVTYPE_SHIELD = { "OFF_HAND" }, INVTYPE_HOLDABLE = { "OFF_HAND" },
}
-- type d'armure porté par classe (classID 4 = armure ; sous-classes 1 tissu … 4 plaques)
local LC_ARMOR = {
    Mage = 1, Priest = 1, Warlock = 1, Druid = 2, Rogue = 2, Monk = 2, DemonHunter = 2,
    Hunter = 3, Shaman = 3, Evoker = 3, Warrior = 4, Paladin = 4, DeathKnight = 4,
}
local LC_ARMOR_SLOTS = { HEAD = true, SHOULDER = true, CHEST = true, WRIST = true, HANDS = true,
    WAIST = true, LEGS = true, FEET = true }
local LC_TONIGHT = 6 * 3600         -- « ce soir » = les 6 dernières heures
local LC_UPPER = {                  -- minuscules des majuscules accentuées (noms de personnages)
    ["À"] = "à", ["Á"] = "á", ["Â"] = "â", ["Ã"] = "ã", ["Ä"] = "ä", ["Å"] = "å", ["Æ"] = "æ",
    ["Ç"] = "ç", ["È"] = "è", ["É"] = "é", ["Ê"] = "ê", ["Ë"] = "ë", ["Ì"] = "ì", ["Í"] = "í",
    ["Î"] = "î", ["Ï"] = "ï", ["Ñ"] = "ñ", ["Ò"] = "ò", ["Ó"] = "ó", ["Ô"] = "ô", ["Õ"] = "õ",
    ["Ö"] = "ö", ["Ø"] = "ø", ["Ù"] = "ù", ["Ú"] = "ú", ["Û"] = "û", ["Ü"] = "ü", ["Ý"] = "ý",
    ["Œ"] = "œ", ["Ÿ"] = "ÿ",
}
local lcData = nil                  -- export décodé (cache de Cohors_DB.lc)

-- Identité canonique d'un personnage : « royaume-slug|nom », la MÊME clé que le site
-- (app/core/identity.py). Le royaume suit le slug Battle.net : minuscules, accents ramenés à
-- l'ASCII, apostrophes retirées, espaces → « - » (« Conseil des Ombres » → « conseil-des-ombres »,
-- « Kirin Tor » → « kirin-tor », « Chants éternels » → « chants-eternels »). Le nom garde ses
-- accents en minuscules (« Hÿpérion » et « Hypérïon » restent deux personnages différents).
local function lcName(s)
    s = tostring(s or "")
    s = s:gsub("[%z\1-\127\194-\244][\128-\191]*", function(ch) return LC_UPPER[ch] or ch:lower() end)
    return (s:gsub("^%s+", ""):gsub("%s+$", ""))
end

local function lcFold(s)
    s = tostring(s or "")
    local ok, low = pcall(strlower, s)
    if not ok or type(low) ~= "string" then low = s:lower() end
    return (low:gsub("[%z\1-\127\194-\244][\128-\191]*", function(ch) return WL_ACCENTS[ch] or ch end))
end

local function lcRealmSlug(s)
    s = lcFold(s)
    s = s:gsub("['\226\128\153`]", "")
    s = s:gsub("%s+", "-")
    s = s:gsub("[^a-z0-9%-]", "")
    s = s:gsub("%-+", "-"):gsub("^%-", ""):gsub("%-$", "")
    return s
end

local function lcRealmToken(slug)
    return (tostring(slug or ""):gsub("%-", ""))
end

-- « Nom-Royaume » (jamais de tiret dans un nom de perso WoW) → nom, royaume
local function lcSplit(who)
    local s = tostring(who or "")
    local nm, rlm = s:match("^([^%-]+)%-(.+)$")
    if nm then return nm, rlm end
    return s, ""
end

local function lcOwnRealm()
    local r = ""
    if GetNormalizedRealmName then
        local ok, v = pcall(GetNormalizedRealmName)
        if ok and type(v) == "string" and v ~= "" then r = v end
    end
    if r == "" and GetRealmName then
        local ok, v = pcall(GetRealmName)
        if ok and type(v) == "string" then r = v end
    end
    return r
end

local function lcRealmResolve(raw, d)
    local slug = lcRealmSlug(raw)
    if slug == "" then return "" end
    local tok = lcRealmToken(slug)
    if d and d.realms and d.realms[tok] then return d.realms[tok] end
    if Cohors_DB.realms and Cohors_DB.realms[tok] then return Cohors_DB.realms[tok] end
    return slug
end

local function lcKey(realm, name)
    local slug = lcRealmSlug(realm)
    return (slug ~= "" and slug or "?") .. "|" .. lcName(name)
end

-- Registre des personnages connus (SavedVariables) : [nom] = { [royaume]=true }, alimenté par
-- les exports CohorsLC2 et les butins notés. Sert à résoudre un ancien nom SANS royaume.
local function lcRemember(realm, name)
    local slug = lcRealmSlug(realm)
    local nm = lcName(name)
    if slug == "" or nm == "" then return end
    Cohors_DB.chars = Cohors_DB.chars or {}
    local t = Cohors_DB.chars[nm] or {}
    t[slug] = true
    Cohors_DB.chars[nm] = t
    Cohors_DB.realms = Cohors_DB.realms or {}
    Cohors_DB.realms[lcRealmToken(slug)] = slug
end

local function lcKnownRealms(name)
    local t = (Cohors_DB.chars or {})[lcName(name)] or {}
    local out = {}
    for slug in pairs(t) do out[#out + 1] = slug end
    table.sort(out)
    return out
end

local function lcParse(txt)
    local d = { users = {}, players = {}, wants = {}, track = 0, at = 0, fmt = "", realms = {}, nambig = 0 }
    local n, bad = 0, 0
    for line in unpipe(txt):gmatch("[^\r\n]+") do
        local t = line:match("^%s*(.-)%s*$")
        if n == 0 then
            if t ~= "CohorsLC2" and t ~= "CohorsLC1" then
                return nil, "en-tête « CohorsLC2 » (ou « CohorsLC1 ») introuvable — copie bien tout l'export loot du site."
            end
            d.fmt = t
        elseif t ~= "" then
            local kind = t:sub(1, 2)
            if kind == "H|" then
                local at, track = t:match("^H|(%d+)|(%d+)")
                d.at, d.track = tonumber(at) or 0, tonumber(track) or 0
            elseif kind == "U|" then
                local k, disp = t:match("^U|(u%d+)|(.*)$")
                if k then d.users[k] = disp else bad = bad + 1 end
            elseif kind == "P|" then
                -- 7e champ (v1.15.0) : objets reçus en 30 j ; 9e champ (CohorsLC2, v1.17.0) : royaume
                local nm, cls, u, tn, to, sl, got, rlm
                if d.fmt == "CohorsLC2" then
                    nm, cls, u, tn, to, sl, got, rlm = t:match("^P|([^|]+)|([^|]*)|([^|]*)|(%d+)|(%d+)|([^|]*)|?(%d*)|([^|]*)$")
                end
                if not nm then
                    nm, cls, u, tn, to, sl, got = t:match("^P|([^|]+)|([^|]*)|([^|]*)|(%d+)|(%d+)|([^|]*)|?(%d*)$")
                    rlm = ""
                end
                if nm then
                    local slots = {}
                    for st, il in sl:gmatch("([%u_%d]+)=(%d+)") do slots[st] = tonumber(il) end
                    local slug = lcRealmSlug(rlm or "")
                    local ambig = false
                    if slug ~= "" then
                        lcRemember(slug, nm)
                        d.realms[lcRealmToken(slug)] = slug
                    else
                        -- ancien export sans royaume : associé SEULEMENT si un seul perso connu
                        local known = lcKnownRealms(nm)
                        if #known == 1 then slug = known[1]
                        elseif #known > 1 then ambig = true end
                    end
                    local key
                    if ambig then
                        d.nambig = d.nambig + 1
                        key = "?|" .. lcName(nm) .. "#" .. d.nambig     -- jamais confondu avec un vrai perso
                    else
                        key = lcName(nm)   -- CASSE VOLONTAIRE (preuve CI rouge)
                    end
                    d.players[key] = { n = nm, c = cls, u = (u ~= "" and u or nil),
                        tn = tonumber(tn) or 0, to = tonumber(to) or 0, s = slots, g = tonumber(got) or 0,
                        r = slug, ambig = ambig }
                else
                    bad = bad + 1
                end
            elseif kind == "W|" then
                -- 6e champ (v1.13.1) : iLvl minimal visé (piste Mythe/Héros/Champion de la wishlist)
                local iid, u, prio, bis, mn = t:match("^W|(%d+)|(u%d+)|(%d)|([%d%.]+)|?(%d*)$")
                if iid then
                    iid = tonumber(iid)
                    d.wants[iid] = d.wants[iid] or {}
                    table.insert(d.wants[iid], { u = u, p = prio == "1", b = tonumber(bis) or 0, m = tonumber(mn) or 0 })
                else
                    bad = bad + 1
                end
            else
                bad = bad + 1
            end
        end
        n = n + 1
    end
    if n == 0 then return nil, "texte vide" end
    local np = 0
    for _ in pairs(d.players) do np = np + 1 end
    if np == 0 then return nil, "aucun joueur dans l'export" end
    -- butin des 30 jours compté par COMPTE (main + rerolls) quand les persos sont liés
    local byU = {}
    for _, p in pairs(d.players) do
        if p.u then byU[p.u] = (byU[p.u] or 0) + p.g end
    end
    for _, p in pairs(d.players) do
        if p.u then p.m = byU[p.u] else p.m = p.g end
    end
    return d, nil, bad, np
end

local function lcGet()
    if lcData then return lcData end
    if Cohors_DB.lc_txt then
        local d = lcParse(Cohors_DB.lc_txt)
        lcData = d
    end
    return lcData
end

-- Membres du groupe : {clé canonique « royaume|nom » = nom affiché} ; nil hors groupe (on montre
-- alors tout le monde, sous le nom de l'export). Le royaume vient de UnitFullName / du nom
-- « Nom-Royaume », sinon GetNormalizedRealmName() pour son propre royaume.
local function lcUnitParts(unit, fallback)
    local nm, rlm
    if UnitFullName then
        local ok, a, b = pcall(UnitFullName, unit)
        if ok and type(a) == "string" and a ~= "" then nm, rlm = a, b end
    end
    if not nm then nm = fallback end
    return nm, (type(rlm) == "string" and rlm or "")
end

local function lcGroup(d)
    local okN, n = pcall(GetNumGroupMembers)
    if not okN or type(n) ~= "number" or n == 0 then return nil end
    local g, slugs, names, dup = {}, {}, {}, {}
    local function add(nm, rlm)
        if type(nm) ~= "string" or nm == "" then return end
        local snm, srlm = lcSplit(nm)
        if srlm == "" then srlm = rlm or "" end
        if srlm == "" then srlm = lcOwnRealm() end
        local slug = lcRealmResolve(srlm, d)
        local key = (slug ~= "" and slug or "?") .. "|" .. lcName(snm)
        g[key] = snm
        slugs[key] = slug
        local kn = lcName(snm)
        names[kn] = (names[kn] or 0) + 1
        if names[kn] > 1 then dup[kn] = true end
    end
    local okR, raid = pcall(IsInRaid)
    if okR and raid then
        for i = 1, n do
            local ok, nm = pcall(GetRaidRosterInfo, i)
            local un, ur = lcUnitParts("raid" .. i, ok and nm or nil)
            add(un or nm, ur)
        end
    else
        local un, ur = lcUnitParts("player", nil)
        if not un then local okP, me = pcall(UnitName, "player"); if okP then un = me end end
        add(un, ur)
        for i = 1, n - 1 do
            local ok, nm = pcall(UnitName, "party" .. i)
            local pn, pr = lcUnitParts("party" .. i, ok and nm or nil)
            add(pn or nm, pr)
        end
    end
    -- deux membres homonymes (royaumes différents) : afficher le royaume pour les distinguer
    for k, nm in pairs(g) do
        if dup[lcName(nm)] then g[k] = nm .. " (" .. tostring(slugs[k] or "") .. ")" end
    end
    return g
end

local function lcTonight(d)
    local cnt, now = {}, time()
    for _, e in ipairs(Cohors_DB.lc_log or {}) do
        if type(e) == "table" and (e.t or 0) >= now - LC_TONIGHT and not e.ambig then
            local k = e.k
            if not k or k == "" then
                local nm, rlm = lcSplit(e.w)
                if rlm == "" then rlm = e.r or "" end
                local slug = lcRealmResolve(rlm, d)
                k = (slug ~= "" and slug or "?") .. "|" .. lcName(nm)
            end
            cnt[k] = (cnt[k] or 0) + 1
        end
    end
    return cnt
end

local function lcItemFacts(iid, link)
    local equip, classID, subID, setID, ilvl = "", nil, nil, nil, nil
    local okI, _id, _t, _st, eq, _ic, cid, sid = pcall(C_Item.GetItemInfoInstant, iid)
    if okI then equip, classID, subID = eq or "", cid, sid end
    local okS = { pcall(C_Item.GetItemInfo, link or iid) }
    if okS[1] then setID = okS[17] end          -- 16e valeur : identifiant d'ensemble (set de tier)
    if link and C_Item.GetDetailedItemLevelInfo then
        local okL, il = pcall(C_Item.GetDetailedItemLevelInfo, link)
        if okL and type(il) == "number" then ilvl = il end
    end
    return equip, classID, subID, setID, ilvl
end

-- Repères après un nom : déjà reçu ce soir (noté par l'addon), reçu ces 30 jours (site)
local function lcTag(p, k, tonight)
    if not p or p.ambig then return "" end
    local t = {}
    if tonight[k] and tonight[k] > 0 then t[#t + 1] = tonight[k] .. " ce soir" end
    if (p.m or 0) > 0 then t[#t + 1] = p.m .. " en 30 j" end
    if #t == 0 then return "" end
    return " |cff999999[" .. table.concat(t, " · ") .. "]|r"
end

-- Vue des joueurs de l'export pour un groupe donné : associe un ancien nom SANS royaume à un
-- membre du groupe seulement s'il est le seul homonyme ; sinon le marque AMBIGU (affiché comme
-- tel, jamais attribué). Renvoie la liste des lignes et l'index par compte.
local function lcWho(d, group)
    local list, byU = {}, {}
    for k, p in pairs(d.players) do
        local key, present, inGroup = k, true, true
        if p.ambig then
            present, inGroup = true, false
        elseif p.r == "" then
            local hits = {}
            if group then
                for gk in pairs(group) do
                    local gn = gk:match("^[^|]*|(.+)$") or gk
                    if gn == lcName(p.n) then hits[#hits + 1] = gk end
                end
            end
            if #hits == 1 then
                key, present, inGroup = hits[1], true, true
            elseif #hits > 1 then
                p.ambig, present, inGroup = true, true, false
            else
                present, inGroup = (group == nil), false
            end
        else
            present = (group == nil or group[k] ~= nil)
            inGroup = present
        end
        local label = p.n
        if p.ambig then
            label = (tostring(p.n or ""):gsub("^(%a)", string.upper)) .. " (ambigu)"
        elseif group and group[key] then
            label = group[key]
        end
        local row = { k = key, p = p, label = label, present = present, inGroup = inGroup }
        list[#list + 1] = row
        if p.u then byU[p.u] = row end
    end
    return list, byU
end

-- Piste visée d'un souhait d'après son iLvl minimal (H = seuil Héros ; Mythe = +13, Champion = -13)
local function lcTrackLabel(d, m)
    m = tonumber(m) or 0
    local h = tonumber(d.track) or 0
    if m <= 0 or h <= 0 then return "" end
    if m >= h + 13 then return "Mythe" end
    if m >= h then return "Héros" end
    return "Champion"
end

-- Wishlist d'un objet : comptes qui le veulent, sous le nom de leur personnage présent (sinon du
-- main), ⭐ prio puis gain BIS d'abord. Un objet tombé SOUS la piste visée (ex. Champion pour un
-- souhait Mythe) ne compte pas. withTrack : ajoute la piste quand elle n'est pas Mythe.
local function lcWantList(d, iid, ilvl, group, tonight, withTrack)
    local rows, byU = lcWho(d, group)
    local wl = {}
    for _, w in ipairs(d.wants[iid] or {}) do
        local row = byU[w.u]
        local below = ilvl and (w.m or 0) > 0 and ilvl < w.m
        if not below and (row or group == nil) and (row == nil or row.present) then
            local nm = row and row.label or (d.users[w.u] or w.u)
            -- notes entre parenthèses, sans symbole : les polices du jeu n'affichent ni ⭐ ni →
            local notes = {}
            if w.p then notes[#notes + 1] = "|cffffd100prio|r" end
            if (w.b or 0) > 0 then notes[#notes + 1] = "BIS +" .. w.b .. " %" end
            if withTrack then
                local tl = lcTrackLabel(d, w.m)
                if tl ~= "" and tl ~= "Mythe" then notes[#notes + 1] = "visé " .. tl end
            end
            local s = nm .. (#notes > 0 and (" (" .. table.concat(notes, ", ") .. ")") or "")
            if row and row.inGroup then s = s .. lcTag(row.p, row.k, tonight) end
            wl[#wl + 1] = { s = s, p = w.p, b = w.b or 0 }
        end
    end
    table.sort(wl, function(a, b)
        if a.p ~= b.p then return a.p end
        return a.b > b.b
    end)
    return wl
end

-- Lignes de résumé pour un objet : qui le veut, meilleurs gains, set de tier, déjà reçu ce soir.
local function lcSummary(iid, link)
    local d = lcGet()
    iid = tonumber(iid)
    if not d or not iid then return nil end
    local group = lcGroup(d)
    local tonight = lcTonight(d)
    local rows = lcWho(d, group)
    local lines = {}
    local equip, classID, subID, setID, ilvl = lcItemFacts(iid, link)
    -- 1. wishlist
    local wl = lcWantList(d, iid, ilvl, group, tonight, false)
    if #wl > 0 then
        local t = {}
        for i = 1, math.min(#wl, 6) do t[#t + 1] = wl[i].s end
        lines[#lines + 1] = "|cffdfa55aWishlist :|r " .. table.concat(t, ", ")
    end
    -- 2. gain d'iLvl (pièces d'équipement), en respectant le type d'armure de la classe
    local slots = LC_SLOTS[equip]
    if slots and ilvl then
        local gains = {}
        for _, row in ipairs(rows) do
            local p = row.p
            if row.inGroup then
                local okArmor = true
                if classID == 4 and subID and subID >= 1 and subID <= 4 and LC_ARMOR_SLOTS[slots[1]] then
                    okArmor = (LC_ARMOR[p.c] == nil) or (LC_ARMOR[p.c] == subID)
                end
                local worn
                for _, st in ipairs(slots) do
                    local v = p.s[st]
                    if v and (worn == nil or v < worn) then worn = v end
                end
                if okArmor and worn and ilvl > worn then
                    gains[#gains + 1] = { row = row, n = row.label, g = ilvl - worn }
                end
            end
        end
        table.sort(gains, function(a, b) return a.g > b.g end)
        if #gains > 0 then
            local t = {}
            for i = 1, math.min(#gains, 5) do
                t[#t + 1] = gains[i].n .. " +" .. gains[i].g .. lcTag(gains[i].row.p, gains[i].row.k, tonight)
            end
            lines[#lines + 1] = "|cffdfa55aGain d'iLvl :|r " .. table.concat(t, ", ")
        end
    end
    -- 3. set de tier : pièce de set (ou jeton sans emplacement) → qui est à une pièce d'un bonus
    if setID or (equip == "" and classID == 15) then
        local near = {}
        for _, row in ipairs(rows) do
            local p = row.p
            if row.inGroup and p.to == 5 and (p.tn == 1 or p.tn == 3) then
                near[#near + 1] = row.label .. " " .. p.tn .. "/5" .. lcTag(p, row.k, tonight)
            end
        end
        table.sort(near)
        if #near > 0 then
            lines[#lines + 1] = "|cffdfa55aBonus de set à 1 pièce :|r " .. table.concat(near, ", ", 1, math.min(#near, 6))
        end
    end
    if #lines == 0 then return nil end
    return lines
end

-- Info-bulle : lignes Cohors sous l'objet survolé (si un export loot est importé)
local function lcTooltip(tooltip, data)
    if not Cohors_DB.lc_txt or not tooltip or not tooltip.AddLine then return end
    local iid = data and data.id
    local link
    if tooltip.GetItem then
        local ok, _nm, l = pcall(tooltip.GetItem, tooltip)
        if ok then link = l end
    end
    if not iid and link then iid = tonumber(link:match("item:(%d+)")) end
    local lines = iid and lcSummary(iid, link)
    if not lines then return end
    tooltip:AddLine(" ")
    tooltip:AddLine("Cohors — loot")
    for _, l in ipairs(lines) do tooltip:AddLine(l, 1, 1, 1, true) end
end

local function lcHookTooltip()
    if Cohors_LCHooked then return end
    if TooltipDataProcessor and TooltipDataProcessor.AddTooltipPostCall and Enum and Enum.TooltipDataType then
        local ok = pcall(TooltipDataProcessor.AddTooltipPostCall, Enum.TooltipDataType.Item,
            function(tt, data) pcall(lcTooltip, tt, data) end)
        Cohors_LCHooked = ok
    end
end

local function lcStatusText()
    local d = lcGet()
    if not d then return "Aucun export loot — colle l'export du site (Calendrier > « Export loot ») puis « Importer l'export »." end
    local np, nw, na = 0, 0, 0
    for _, p in pairs(d.players) do np = np + 1; if p.ambig then na = na + 1 end end
    for _ in pairs(d.wants) do nw = nw + 1 end
    return ("%d joueur(s) · %d objet(s) en wishlist%s — export du %s"):format(np, nw,
        na > 0 and (" · " .. na .. " ambigu(s)") or "", d.at > 0 and dateStr(d.at) or "?")
end

local function lcImport()
    local txt = (wlField and wlField:GetText()) or ""
    local d, err, bad, np = lcParse(txt)
    if not d then
        msg("import loot refusé — " .. tostring(err))
        return
    end
    Cohors_DB.lc_txt = txt
    lcData = d
    lcHookTooltip()
    local nw = 0
    for _ in pairs(d.wants) do nw = nw + 1 end
    if wlField then
        wlField:SetText(("Import réussi : %d joueur(s), %d objet(s) en wishlist.\nSurvole un objet (ou attends un jet de butin) pour voir qui en a besoin.")
            :format(np, nw))
    end
    if panelRefreshStatus then panelRefreshStatus() end
    msg(("export loot importé : %d joueur(s), %d objet(s) en wishlist%s%s.")
        :format(np, nw, (bad or 0) > 0 and (", " .. bad .. " ligne(s) ignorée(s)") or "",
            (d.nambig or 0) > 0 and (", " .. d.nambig .. " ambigu(s) signalé(s)") or ""))
end

local function lcClear()
    Cohors_DB.lc_txt = nil
    lcData = nil
    if wlField then wlField:SetText("") end
    if panelRefreshStatus then panelRefreshStatus() end
    msg("export loot vidé dans l'addon.")
end

-- Texte « CohorsLOOT1 » pour le site (Calendrier → « Importer le butin ») : tout le journal (300
-- dernières entrées) ; le site ignore ce qu'il connaît déjà, on peut donc le recoller sans risque.
local function lcHistoryText()
    local out = { "CohorsLOOT1" }
    for _, e in ipairs(Cohors_DB.lc_log or {}) do
        local nm = type(e.l) == "string" and e.l:match("|h%[(.-)%]|h") or ""
        nm = nm:gsub("|", " ")
        local who = tostring(e.w or "?")
        if e.r and e.r ~= "" and not e.ambig then who = who .. "-" .. e.r end
        out[#out + 1] = ("L|%d|%d|%s|%d|%s"):format(tonumber(e.t) or 0, tonumber(e.id) or 0,
            who:gsub("|", " "), tonumber(e.e) or 0, nm)
    end
    return table.concat(out, "\n"), #out - 1
end

-- Soirée : qui a reçu quoi (6 dernières heures) dans le chat, et le texte pour le site dans le champ
local function lcEvening()
    local now, list = time(), {}
    for _, e in ipairs(Cohors_DB.lc_log or {}) do
        if (e.t or 0) >= now - LC_TONIGHT then list[#list + 1] = e end
    end
    if #list == 0 then
        msg("aucun butin noté ce soir (6 dernières heures).")
    else
        msg(("butin de la soirée : %d objet(s)."):format(#list))
        for _, e in ipairs(list) do
            msg(("%s — %s"):format(e.w or "?", e.l or ("objet " .. tostring(e.id))))
        end
    end
    local txt, n = lcHistoryText()
    if n > 0 and wlField then
        wlField:SetText(txt)
        local nl = n + 1
        if wlField.SetHeight then wlField:SetHeight(math.max(12, nl * 13 + 8)) end
        if wlField.HighlightText then wlField:HighlightText() end
        if wlField.SetFocus then wlField:SetFocus() end
        msg(("historique : %d objet(s) dans le champ — Ctrl+C puis colle-le sur le site (Calendrier > « Importer le butin »).")
            :format(n))
    end
end

-- Événements : objet mis en jet → résumé dans le chat ; butin reçu → noté pour la soirée
local function lcOnRoll(rollID)
    if not Cohors_DB.lc_txt then return end
    local ok, link = pcall(GetLootRollItemLink, rollID)
    if not ok or type(link) ~= "string" then return end
    local iid = tonumber(link:match("item:(%d+)"))
    local lines = iid and lcSummary(iid, link)
    if not lines then return end
    msg(link .. " :")
    for _, l in ipairs(lines) do msg("  " .. l) end
end

local function lcOnLoot(encounterID, iid, link, _qty, player)
    if not player or not iid then return end
    local nm, rlm = lcSplit(player)
    if rlm == "" then rlm = lcOwnRealm() end
    local slug = lcRealmResolve(rlm, lcGet())
    local key = lcName(nm)   -- CASSE VOLONTAIRE (preuve CI rouge)
    if slug ~= "" then lcRemember(slug, nm) end
    Cohors_DB.lc_log = Cohors_DB.lc_log or {}
    local log = Cohors_DB.lc_log
    log[#log + 1] = { t = time(), id = tonumber(iid), l = link, w = nm, r = slug, k = key,
        e = tonumber(encounterID) or 0 }
    while #log > 300 do table.remove(log, 1) end
end

-- Migration des SavedVariables (v1.17.0) : anciennes entrées de butin SANS royaume. Même règle
-- que le site : un seul perso connu de ce nom → associé ; plusieurs → marqué ambigu, conservé,
-- jamais attribué ; aucune entrée perdue. Idempotente (drapeau lc_mig).
local function lcMigrateDB()
    if (tonumber(Cohors_DB.lc_mig) or 0) >= 2 then return 0, 0 end
    if Cohors_DB.lc_txt then pcall(lcParse, Cohors_DB.lc_txt) end   -- registre des persos (LC2)
    local fixed, ambig = 0, 0
    for _, e in ipairs(Cohors_DB.lc_log or {}) do
        if type(e) == "table" and (not e.k or e.k == "") then
            local nm, rlm = lcSplit(e.w)
            if rlm ~= "" then
                local slug = lcRealmResolve(rlm, nil)
                e.w = nm
                e.r = slug
                e.k = lcKey(slug, nm)
                fixed = fixed + 1
            else
                local known = lcKnownRealms(nm)
                if #known == 1 then
                    e.r = known[1]
                    e.k = lcKey(known[1], nm)
                    fixed = fixed + 1
                elseif #known > 1 then
                    e.ambig = true
                    e.k = "?|" .. lcName(nm)
                    ambig = ambig + 1
                else
                    e.k = "?|" .. lcName(nm)
                end
            end
        end
    end
    Cohors_DB.lc_mig = 2
    return fixed, ambig
end
Cohors_LCMigrate = function() return lcMigrateDB() end

-- ------------------------------------------------------------- loot par boss (v1.14.0)
-- Pour le boss choisi (automatiquement au début du combat, ou « Boss ▶ »), chaque objet de son
-- butin (journal d'aventure, toutes classes) avec les joueurs du groupe qui l'ont en wishlist.
local lcBossIdx = 0

-- Boss de l'instance : celle où l'on est, sinon la dernière visitée (préparer avant d'entrer).
local function lcInstanceBosses()
    local jid
    local inst = wlInstance()
    if inst then
        local ok, j = pcall(EJ_GetInstanceForMap, inst.mapID)
        if ok and j then jid = j end
    end
    jid = jid or Cohors_DB.lc_jid
    if not jid then
        return nil, "entre dans le raid (ou le donjon) : la liste des boss vient du journal d'aventure de l'instance."
    end
    if Cohors_DB.lc_jid ~= jid then lcBossIdx = 0 end
    Cohors_DB.lc_jid = jid
    local list = ejAllLoot(function()
        local l = {}
        pcall(EJ_SelectInstance, jid)
        for i = 1, 50 do
            local eid, name, deid = ejEncounter(i, jid)
            if not eid then break end
            pcall(EJ_SelectEncounter, eid)
            local items = {}
            for j = 1, ejNumLoot() do
                local info = ejLootInfo(j)
                local iid = info and tonumber(info.itemID)
                if iid then items[#items + 1] = { id = iid, name = info.name } end
            end
            l[#l + 1] = { name = (name ~= "" and name) or ("Boss " .. i), deid = deid, items = items }
        end
        pcall(EJ_SelectInstance, jid)
        return l
    end)
    if #list == 0 then return nil, "aucun boss trouvé dans le journal pour cette instance." end
    return list
end

local function lcBossLines(d, list, idx)
    local boss = list[idx]
    local group, tonight = lcGroup(d), lcTonight(d)
    local lines = { ("%s — boss %d/%d"):format(boss.name, idx, #list) }
    local n = 0
    for _, it in ipairs(boss.items) do
        local wl = lcWantList(d, it.id, nil, group, tonight, true)
        if #wl > 0 then
            n = n + 1
            local t = {}
            for i = 1, math.min(#wl, 8) do t[#t + 1] = wl[i].s end
            if #wl > 8 then t[#t + 1] = "+" .. (#wl - 8) end
            local nm = wlItemName(it.id)
            if nm == "" then nm = it.name or ("objet " .. it.id) end
            -- une ligne par objet : le champ revient lui-même à la ligne (couper à la main cassait
            -- les codes couleur des repères « [1 ce soir · 2 en 30 j] »)
            lines[#lines + 1] = "• " .. nm .. " : " .. table.concat(t, ", ")
        end
    end
    if n == 0 then
        lines[#lines + 1] = (group and "Personne du groupe n'a" or "Personne n'a") .. " d'objet de ce boss en wishlist."
    end
    if #boss.items == 0 then
        lines[#lines + 1] = "(butin pas encore chargé par le jeu — reclique dans un instant)"
    end
    lines[#lines + 1] = ""
    lines[#lines + 1] = "Le boss change tout seul à chaque pull · « Boss suivant » pour préparer le prochain."
    return lines, n
end

local function lcFieldShow(lines)
    if not wlField then return false end
    local txt = table.concat(lines, "\n")
    wlField:SetText(txt)
    local nl = 0
    for _, l in ipairs(lines) do nl = nl + math.max(1, math.ceil(#l / 62)) end
    if wlField.SetHeight then wlField:SetHeight(math.max(12, nl * 13 + 8)) end
    if scrollBar and scrollBar.ScrollBar and scrollBar.ScrollBar.SetValue then scrollBar.ScrollBar:SetValue(0) end
    return true
end

-- step : 0 = boss courant (le 1er au départ), 1 = suivant (on reboucle)
local function lcShowBoss(step)
    local d = lcGet()
    if not d then
        msg("par boss : importe d'abord l'export loot du site (Calendrier > « Export loot »).")
        return
    end
    local list, why = lcInstanceBosses()
    if not list then
        msg("par boss : " .. tostring(why))
        return
    end
    local idx = lcBossIdx + (step or 0)
    if idx < 1 or idx > #list then idx = 1 end
    lcBossIdx = idx
    local lines = lcBossLines(d, list, idx)
    buildPanel()
    if ui and not ui:IsShown() then ui:Show() end
    if panelShow and panelTab ~= "loot" then pcall(panelShow, "loot") end
    if not lcFieldShow(lines) then
        for _, l in ipairs(lines) do msg(l) end
    end
end

-- Début de combat : le boss est choisi tout seul ; un mot dans le chat s'il y a des souhaits.
local function lcOnEncounter(deid, ename)
    if not Cohors_DB.lc_txt then return end
    local d = lcGet()
    local list = d and lcInstanceBosses()
    if not list then return end
    local found
    for i, b in ipairs(list) do
        if (b.deid and b.deid == tonumber(deid)) or b.name == ename then found = i; break end
    end
    if not found then return end
    lcBossIdx = found
    local lines, n = lcBossLines(d, list, found)
    if ui and ui:IsShown() and panelTab == "loot" then lcFieldShow(lines) end
    if n > 0 then
        msg(("%s : %d objet(s) en wishlist dans le groupe — détail : onglet Loot ou /cohors boss.")
            :format(list[found].name, n))
    end
end

Cohors_LCImport = function() pcall(lcImport) end
Cohors_LCClear = function() pcall(lcClear) end
Cohors_LCEvening = function() pcall(lcEvening) end
Cohors_LCSummary = lcSummary
Cohors_LCOnRoll = function(id) pcall(lcOnRoll, id) end
Cohors_LCOnLoot = function(...) pcall(lcOnLoot, ...) end
Cohors_LCBoss = function(step)
    local ok, err = pcall(lcShowBoss, step)
    if not ok then msg("par boss : erreur — " .. tostring(err)) end
end
Cohors_LCOnEncounter = function(...) pcall(lcOnEncounter, ...) end
Cohors_LCStatus = lcStatusText
Cohors_LCHook = function() pcall(lcHookTooltip) end

-- ------------------------------------------------------------------- panneau
-- La fenêtre est construite À LA DEMANDE (jamais au chargement) : si sa
-- construction échoue, l'addon continue de fonctionner sans fenêtre.
buildPanel = function()
    if ui then return true end
    local okB, errB = pcall(function()
        local okF, frame = pcall(CreateFrame, "Frame", "CohorsFrame", UIParent,
            BackdropTemplateMixin and "BackdropTemplate" or nil)
        if not okF or not frame then
            -- nom déjà pris (vieille copie ?) : fenêtre sans nom, on ne plante jamais
            frame = CreateFrame("Frame", nil, UIParent, BackdropTemplateMixin and "BackdropTemplate" or nil)
        end
        ui = frame
        ui:SetSize(580, 500)
        ui:SetPoint("CENTER")
        ui:SetFrameStrata("DIALOG")
        ui:SetMovable(true)
        ui:EnableMouse(true)
        ui:SetClampedToScreen(true)
        ui:RegisterForDrag("LeftButton")
        ui:SetScript("OnDragStart", ui.StartMoving)
        ui:SetScript("OnDragStop", ui.StopMovingOrSizing)
        if ui.SetBackdrop then
            ui:SetBackdrop({
                bgFile = "Interface\\DialogFrame\\UI-DialogBox-Background",
                edgeFile = "Interface\\DialogFrame\\UI-DialogBox-Border",
                tile = true, tileSize = 16, edgeSize = 24,
                insets = { left = 4, right = 4, top = 4, bottom = 4 },
            })
        end
        ui:Hide()

        local title = ui:CreateFontString(nil, "OVERLAY", "GameFontNormalLarge")
        title:SetPoint("TOPLEFT", 18, -14)
        title:SetText("Cohors — compagnon de guilde")
        local verTxt = ui:CreateFontString(nil, "OVERLAY", "GameFontDisableSmall")
        verTxt:SetPoint("TOPRIGHT", -20, -18)
        verTxt:SetText("addon v" .. ADDON_VER)

        -- v1.16.0 : la fenêtre s'ouvre sur un ACCUEIL qui dit où on en est (vert = prêt,
        -- orange = à faire, gris = facultatif / officiers) ; chaque onglet commence par des
        -- étapes numérotées, et le champ vide dit ce qu'il faut y coller. Pas d'emoji ni de
        -- flèche dans le texte affiché : les polices du jeu ne les dessinent pas.
        local GOLD, GREEN, ORANGE, GREY = "|cffffd100", "|cff40ff40", "|cffffa040", "|cff9d9d9d"
        local menuBtns, groupBtns = {}, {}
        local fieldMem = {}               -- texte du champ partagé, mémorisé PAR onglet
        local TABS = {
            home = { field = false },
            wishlist = { field = true,
                steps = {
                    "Sois prévenu en entrant dans un raid ou un donjon quand un boss donne un objet de ta wishlist.",
                    "Sur le site : Moi > Ma wishlist > « Export pour l'addon » (le texte est copié).",
                    "Clique dans le cadre ci-dessous, puis colle avec Ctrl+V.",
                    "Clique « Importer la liste ». À refaire quand tu changes ta liste sur le site.",
                },
                hint = "Clique ici puis colle l'export de ta wishlist (Ctrl+V)" },
            loot = { field = true,
                steps = {
                    "Officiers : qui veut quoi pendant le raid, et l'historique du butin pour le site.",
                    "Avant le raid : site > Calendrier > Outils officiers > « Export loot (addon) », colle-le ici puis « Importer l'export ».",
                    "Pendant : survole un objet ou attends un jet. Au pull, le butin du boss s'affiche ici tout seul.",
                    "Après : « Fin de soirée », puis Ctrl+C et colle sur le site (Calendrier > « Importer le butin »).",
                },
                hint = "Clique ici puis colle l'export loot du site (Ctrl+V)" },
            collecter = { field = true,
                steps = {
                    "Officiers : envoyer au site les raids du calendrier de guilde et les réponses des joueurs.",
                    "Clique « Lire le calendrier » et attends la fin (le calendrier du jeu s'ouvre un instant).",
                    "La chaîne apparaît dans le cadre : clique dedans, Ctrl+A puis Ctrl+C.",
                    "Sur le site : Calendrier > Outils officiers > « Importer la chaîne », colle et valide.",
                },
                hint = "La chaîne à copier apparaîtra ici après « Lire le calendrier »." },
            metiers = { field = false,
                steps = {
                    "Facultatif : le site lit déjà tes recettes chez Blizzard (tous les quelques jours). Ceci sert à une mise à jour immédiate.",
                    "Clique « Lire mes recettes » et suis les consignes dans le chat, métier par métier.",
                    "Tape /reload : le jeu écrit alors le fichier SavedVariables\\Cohors.lua.",
                    "Sur le site : Moi > Mes recettes > importe ce fichier (dossier WTF\\Account\\<compte>).",
                } },
            outils = { field = false,
                steps = {
                    "À utiliser seulement en cas de souci.",
                    "« Recommencer » : arrête une lecture du calendrier bloquée ou à moitié faite.",
                    "« Diagnostic » : écrit un rapport dans SavedVariables\\Cohors.lua (après /reload) à envoyer au développeur.",
                    "Commandes : /cohors (cette fenêtre) · /cohors wishlist · /cohors ici · /cohors boss · /cohors loot",
                } },
        }
        local function stepsText(tab)
            local st = TABS[tab] and TABS[tab].steps
            if not st then return "" end
            local out = { st[1] }
            for i = 2, #st do out[#out + 1] = GOLD .. (i - 1) .. ".|r " .. st[i] end
            return table.concat(out, "\n")
        end

        local statusDefault = function()
            if panelTab == "wishlist" then return wlStatusText() end
            if panelTab == "loot" and Cohors_LCStatus then return Cohors_LCStatus() end
            if panelTab == "collecter" then
                if Cohors_DB.export then
                    return ("calendrier lu le %s — chaîne prête dans le cadre.")
                        :format(Cohors_DB.export_at and dateStr(Cohors_DB.export_at) or "?")
                end
                return "calendrier pas encore lu."
            end
            if panelTab == "metiers" then
                if Cohors_DB.recipes then
                    return ("%s recette(s) lue(s) le %s."):format(tostring(Cohors_DB.recipes_total or 0),
                        dateStr(Cohors_DB.recipes_at or 0))
                end
                return "recettes pas encore lues (facultatif)."
            end
            return "Survole un bouton pour savoir ce qu'il fait."
        end

        local steps = ui:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
        steps:SetPoint("TOPLEFT", 22, -78)
        steps:SetWidth(536)
        steps:SetJustifyH("LEFT")
        if steps.SetSpacing then steps:SetSpacing(3) end

        -- Champ partagé (wishlist, loot, calendrier), sous les étapes
        local ebBg = CreateFrame("Frame", nil, ui)
        ebBg:SetPoint("TOPLEFT", steps, "BOTTOMLEFT", -4, -10)
        ebBg:SetPoint("BOTTOMRIGHT", ui, "BOTTOMRIGHT", -18, 92)
        local bgTx = ebBg:CreateTexture(nil, "BACKGROUND")
        bgTx:SetAllPoints(true)
        bgTx:SetColorTexture(0, 0, 0, 0.5)

        -- Un EditBox du jeu ne rogne PAS son texte : au-delà de sa zone il le dessine par-dessus
        -- les boutons et hors du cadre (vécu 20/09). On le place donc dans un ScrollFrame à
        -- ascenseur : le texte reste dans la fenêtre et se parcourt (barre + molette).
        local sf = CreateFrame("ScrollFrame", nil, ebBg, "UIPanelScrollFrameTemplate")
        sf:SetPoint("TOPLEFT", 6, -6)
        sf:SetPoint("BOTTOMRIGHT", -26, 6)
        eb = CreateFrame("EditBox", nil, sf)
        eb:SetMultiLine(true)
        eb:SetAutoFocus(false)
        eb:SetFontObject(ChatFontNormal)
        eb:SetWidth(504)
        eb:SetHeight(12)
        eb:SetTextInsets(2, 2, 2, 2)
        eb:SetText("")
        eb:SetScript("OnEscapePressed", function() eb:ClearFocus() end)
        sf:SetScrollChild(eb)
        if sf.EnableMouseWheel then sf:EnableMouseWheel(true) end
        sf:SetScript("OnMouseWheel", function(self, delta)
            local sb = self.ScrollBar
            if sb and sb.SetValue then sb:SetValue((sb:GetValue() or 0) - (delta or 0) * 40) end
        end)
        scrollBar = sf
        wlField = eb                     -- le champ partagé sert aussi à coller la wishlist
        -- tout le cadre est cliquable (avant : il fallait viser la 1re ligne du champ)
        if ebBg.EnableMouse then ebBg:EnableMouse(true) end
        ebBg:SetScript("OnMouseDown", function() if eb.SetFocus then eb:SetFocus() end end)

        -- Aide grisée dans le champ vide : ce qu'il faut y coller
        local hint = ebBg:CreateFontString(nil, "OVERLAY", "GameFontDisable")
        hint:SetPoint("TOPLEFT", 12, -12)
        hint:SetWidth(480)
        hint:SetJustifyH("LEFT")
        local hasFocus = false
        local function hintRefresh()
            local t = TABS[panelTab] and TABS[panelTab].hint
            if t and not hasFocus and (eb:GetText() or "") == "" then
                hint:SetText(t)
                hint:Show()
            else
                hint:Hide()
            end
        end
        eb:SetScript("OnTextChanged", function() pcall(hintRefresh) end)
        eb:SetScript("OnEditFocusGained", function() hasFocus = true; pcall(hintRefresh) end)
        eb:SetScript("OnEditFocusLost", function() hasFocus = false; pcall(hintRefresh) end)

        local function fieldSet(txt)
            txt = tostring(txt or "")
            eb:SetText(txt)
            local nl = 1
            for l in (txt .. "\n"):gmatch("(.-)\n") do nl = nl + math.max(1, math.ceil(#l / 70)) end
            if eb.SetHeight then eb:SetHeight(math.max(12, nl * 13 + 8)) end
            if scrollBar and scrollBar.ScrollBar and scrollBar.ScrollBar.SetValue then
                scrollBar.ScrollBar:SetValue(0)
            end
        end

        statusText = ui:CreateFontString(nil, "OVERLAY", "GameFontNormalSmall")
        statusText:SetPoint("BOTTOMLEFT", 22, 22)
        statusText:SetWidth(440)
        statusText:SetJustifyH("LEFT")

        local function tipFor(b, text, tip)
            b:SetScript("OnEnter", function(self)
                GameTooltip:SetOwner(self, "ANCHOR_TOP")
                GameTooltip:AddLine(text)
                GameTooltip:AddLine(tip, 1, 1, 1, true)
                GameTooltip:Show()
            end)
            b:SetScript("OnLeave", function() GameTooltip:Hide() end)
        end
        local function safeClick(label, fn)
            dtrace("clic « " .. label .. " »")
            local ok, err = pcall(fn)
            if not ok then
                local t = tostring(err)
                Cohors_DB.last_error = "clic " .. label .. " : " .. t
                msg("ERREUR (clic « " .. label .. " ») — " .. t)
            end
        end
        local function mkButton(text, x, y, w, fn, tip, group, parent)
            local b = CreateFrame("Button", nil, parent or ui, "UIPanelButtonTemplate")
            b:SetSize(w, 24)
            if not parent then b:SetPoint("BOTTOMLEFT", x, y) end
            b:SetText(text)
            if tip then tipFor(b, text, tip) end
            b:SetScript("OnClick", function() safeClick(b:GetText() or text, fn) end)
            if group then
                groupBtns[group] = groupBtns[group] or {}
                groupBtns[group][#groupBtns[group] + 1] = b
            end
            return b
        end

        -- ------------------------------------------------------------- accueil
        local home = CreateFrame("Frame", nil, ui)
        home:SetPoint("TOPLEFT", 18, -74)
        home:SetPoint("BOTTOMRIGHT", -18, 92)
        local homeIntro = home:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
        homeIntro:SetPoint("TOPLEFT", 4, -4)
        homeIntro:SetWidth(536)
        homeIntro:SetJustifyH("LEFT")
        homeIntro:SetText("Où en es-tu ? " .. GREEN .. "Vert|r = prêt · " .. ORANGE .. "orange|r = à faire · "
            .. GREY .. "gris|r = facultatif ou réservé aux officiers. « Ouvrir » explique la marche à suivre.")
        local homeRows = {}
        local function mkRow(i, label, tab)
            local y = -34 - (i - 1) * 76
            local bg = home:CreateTexture(nil, "BACKGROUND")
            bg:SetPoint("TOPLEFT", 0, y + 6)
            bg:SetSize(544, 66)
            bg:SetColorTexture(0, 0, 0, 0.35)
            local t = home:CreateFontString(nil, "OVERLAY", "GameFontNormal")
            t:SetPoint("TOPLEFT", 10, y - 2)
            t:SetText(label)
            local st = home:CreateFontString(nil, "OVERLAY", "GameFontHighlightSmall")
            st:SetPoint("TOPLEFT", 10, y - 22)
            st:SetWidth(400)
            st:SetJustifyH("LEFT")
            local b = mkButton("Ouvrir", 0, 0, 104, function() panelShow(tab) end, nil, nil, home)
            b:SetPoint("TOPRIGHT", home, "TOPRIGHT", -10, y - 12)
            homeRows[tab] = { st = st, b = b }
        end
        mkRow(1, "Ma wishlist", "wishlist")
        mkRow(2, "Loot (officiers)", "loot")
        mkRow(3, "Calendrier des raids (officiers)", "collecter")
        mkRow(4, "Mes recettes (facultatif)", "metiers")

        local function ago(t)
            local d = math.floor((time() - (tonumber(t) or 0)) / 86400)
            if d <= 0 then return "aujourd'hui" end
            if d == 1 then return "hier" end
            return "il y a " .. d .. " jours"
        end
        local function homeRefresh()
            -- wishlist
            local r, n = homeRows.wishlist, wlCount()
            if n == 0 then
                r.st:SetText(ORANGE .. "Pas encore importée|r — l'addon ne peut pas te prévenir en raid.")
                r.b:SetText("Commencer")
            else
                local old = Cohors_DB.wl_at and (time() - Cohors_DB.wl_at) > 14 * 86400
                r.st:SetText((old and ORANGE or GREEN) .. n .. " objet(s)|r, importée " .. ago(Cohors_DB.wl_at)
                    .. " · alerte en raid : " .. (Cohors_DB.wl_alert == false and "non" or "oui")
                    .. (old and "\nRéimporte-la si tu as changé ta liste sur le site." or ""))
                r.b:SetText("Ouvrir")
            end
            -- loot
            r = homeRows.loot
            local d = lcGet()
            local tonight = 0
            for _, e in ipairs(Cohors_DB.lc_log or {}) do
                if (e.t or 0) >= time() - LC_TONIGHT then tonight = tonight + 1 end
            end
            if not d then
                r.st:SetText(GREY .. "Rien d'importé.|r Avant un raid, importe l'export loot du site.")
            else
                local np, nw = 0, 0
                for _ in pairs(d.players) do np = np + 1 end
                for _ in pairs(d.wants) do nw = nw + 1 end
                local old = d.at > 0 and (time() - d.at) > 3 * 86400
                r.st:SetText((old and ORANGE or GREEN) .. "Export " .. (d.at > 0 and ago(d.at) or "?") .. "|r · "
                    .. np .. " joueur(s) · " .. nw .. " objet(s) voulus"
                    .. (tonight > 0 and (" · " .. tonight .. " butin(s) noté(s) ce soir") or "")
                    .. (old and "\nAvant le raid, réimporte l'export du jour." or ""))
            end
            -- calendrier
            r = homeRows.collecter
            if Cohors_DB.export then
                r.st:SetText(GREEN .. "Lu " .. ago(Cohors_DB.export_at) .. "|r — chaîne prête à copier vers le site.")
            else
                r.st:SetText(GREY .. "Pas encore lu.|r Un officier le lit pour remplir le calendrier du site.")
            end
            -- recettes
            r = homeRows.metiers
            if Cohors_DB.recipes then
                r.st:SetText(GREEN .. tostring(Cohors_DB.recipes_total or 0) .. " recette(s)|r lue(s) "
                    .. ago(Cohors_DB.recipes_at) .. ".")
            else
                r.st:SetText(GREY .. "Pas lues ici|r — le site les récupère déjà chez Blizzard.")
            end
        end

        -- Le champ reçoit la CHAÎNE À COPIER (rien d'autre) : un texte propre se colle tel quel
        -- sur le site. Le résumé détaillé (qui n'a pas répondu) part dans le chat. Si on est sur un
        -- autre onglet, la chaîne attend dans l'onglet Calendrier.
        showSummary = function()
            if Cohors_DB.export then
                if panelTab == "collecter" then
                    fieldSet(Cohors_DB.export)
                else
                    fieldMem.collecter = Cohors_DB.export
                end
            end
            if statusText then statusText:SetText(statusDefault()) end
            if panelTab == "home" then pcall(homeRefresh) end
        end
        showDetails = function()
            local nresp = 0
            for _, e in ipairs(results) do nresp = nresp + #(e.invites or {}) end
            msg(("calendrier : %d événement(s) · %d réponse(s)."):format(#results, nresp))
            for _, e in ipairs(results) do
                local c = { ok = 0, maybe = 0, no = 0, wait = 0 }
                local waiting = {}
                for _, inv in ipairs(e.invites or {}) do
                    if inv.s == 1 or inv.s == 3 then c.ok = c.ok + 1
                    elseif inv.s == 8 then c.maybe = c.maybe + 1
                    elseif inv.s == 2 then c.no = c.no + 1
                    else
                        c.wait = c.wait + 1
                        if #waiting < 25 then waiting[#waiting + 1] = inv.n end
                    end
                end
                msg(("%s %s — %d dispo · %d incertain · %d non · %d sans réponse")
                    :format(e.date or "?", e.title or "?", c.ok, c.maybe, c.no, c.wait))
                if #waiting > 0 then
                    for _, wl in ipairs(wrapTxt("en attente : " .. table.concat(waiting, ", "), 70)) do
                        msg(wl)
                    end
                end
            end
            msg("chaîne prête dans le cadre (onglet Calendrier) — Ctrl+A puis Ctrl+C pour la copier vers le site.")
        end

        panelShow = function(tab)
            tab = tab or panelTab
            if TABS[tab] == nil then tab = "home" end
            local prev = panelTab
            if prev ~= tab then
                if TABS[prev] and TABS[prev].field then fieldMem[prev] = eb:GetText() end
                if TABS[tab].field then
                    if tab == "collecter" and (fieldMem.collecter or "") == "" and Cohors_DB.export then
                        fieldMem.collecter = Cohors_DB.export
                    end
                    fieldSet(fieldMem[tab] or "")
                end
            elseif tab == "collecter" and (eb:GetText() or "") == "" and Cohors_DB.export then
                fieldSet(Cohors_DB.export)
            end
            panelTab = tab
            Cohors_DB.panel_tab = tab
            steps:SetText(stepsText(tab))
            if tab == "home" then home:Show() else home:Hide() end
            if TABS[tab].field then ebBg:Show() else ebBg:Hide(); if eb.ClearFocus then eb:ClearFocus() end end
            for k, list in pairs(groupBtns) do
                for _, b in ipairs(list) do
                    if k == tab then
                        if b.Show then b:Show() end
                    else
                        if b.Hide then b:Hide() end
                    end
                end
            end
            for k, b in pairs(menuBtns) do     -- onglet actif : surligné (pas grisé : grisé = indisponible)
                if k == tab then
                    if b.LockHighlight then b:LockHighlight() end
                else
                    if b.UnlockHighlight then b:UnlockHighlight() end
                end
            end
            if tab == "home" then pcall(homeRefresh) end
            pcall(hintRefresh)
            if statusText then statusText:SetText(statusDefault()) end
        end
        panelRefreshStatus = function()
            if statusText then statusText:SetText(statusDefault()) end
            if panelTab == "home" then pcall(homeRefresh) end
            pcall(hintRefresh)
        end

        local function mkMenu(label, key, x, w)
            local b = CreateFrame("Button", nil, ui, "UIPanelButtonTemplate")
            b:SetSize(w, 24)
            b:SetPoint("TOPLEFT", x, -42)
            b:SetText(label)
            b:SetScript("OnClick", function()
                dtrace("menu « " .. label .. " »")
                local ok, err = pcall(function() panelShow(key) end)
                if not ok then
                    Cohors_DB.last_error = "menu " .. label .. " : " .. tostring(err)
                    msg("ERREUR (menu « " .. label .. " ») — " .. tostring(err))
                end
            end)
            menuBtns[key] = b
            return b
        end
        mkMenu("Accueil", "home", 12, 84)
        mkMenu("Wishlist", "wishlist", 100, 84)
        mkMenu("Loot (officiers)", "loot", 188, 116)
        mkMenu("Calendrier", "collecter", 308, 92)
        mkMenu("Métiers", "metiers", 404, 84)
        mkMenu("Outils", "outils", 492, 76)

        -- Wishlist
        mkButton("Importer la liste", 18, 56, 128, function() Cohors_WLImport() end,
            "Lit le texte collé dans le cadre et enregistre ta liste dans l'addon.", "wishlist")
        wlAlertBtn = mkButton("Alerte : " .. (Cohors_DB.wl_alert == false and "non" or "oui"), 150, 56, 128,
            function() Cohors_WLToggleAlert() end,
            "Active ou coupe la fenêtre d'alerte en entrant dans un raid ou un donjon.", "wishlist")
        mkButton("Vérifier ici", 282, 56, 128, function() Cohors_WLZoneCheck(true) end,
            "Cherche maintenant les objets de ta wishlist dans l'instance où tu es.", "wishlist")
        mkButton("Effacer la liste", 414, 56, 128, function() Cohors_WLClear() end,
            "Efface la liste de l'addon (rien n'est effacé sur le site).", "wishlist")
        -- Loot (officiers)
        mkButton("Importer l'export", 18, 56, 128, function() Cohors_LCImport() end,
            "Lit l'export loot collé dans le cadre (qui veut quoi, iLvl portés, sets).", "loot")
        mkButton("Boss suivant", 150, 56, 128, function() Cohors_LCBoss(1) end,
            "Affiche le butin du boss suivant de l'instance et qui l'a en wishlist. Au pull, le boss est choisi tout seul.", "loot")
        mkButton("Fin de soirée", 282, 56, 128, function() Cohors_LCEvening() end,
            "Liste dans le chat qui a reçu quoi ce soir, et met dans le cadre le texte à coller sur le site (Calendrier > « Importer le butin »).", "loot")
        mkButton("Effacer", 414, 56, 128, function() Cohors_LCClear() end,
            "Efface l'export loot de l'addon.", "loot")
        -- Calendrier
        mkButton("Lire le calendrier", 18, 56, 150, function()
            if statusText then statusText:SetText("lecture du calendrier en cours…") end
            Cohors_Collect()
        end, "Lit les raids du calendrier de guilde et les réponses — la chaîne apparaît dans le cadre à la fin.", "collecter")
        -- Métiers
        mkButton("Lire mes recettes", 18, 56, 150, function() Cohors_Recipes() end,
            "Lit tes recettes d'artisanat ; l'addon te guide dans le chat, métier par métier.", "metiers")
        -- Outils
        mkButton("Recommencer", 18, 56, 128, function() Cohors_Reset() end,
            "Arrête une lecture du calendrier en cours ou bloquée.", "outils")
        mkButton("Diagnostic", 150, 56, 128, function()
            dumpDiag(true)
        end, "Écrit un rapport de diagnostic dans le fichier Cohors.lua (après /reload).", "outils")
        -- Toujours visible
        mkButton("Fermer", 472, 16, 90, function() ui:Hide() end,
            "Ferme la fenêtre. Tape /cohors (ou clique l'icône de la mini-carte) pour la rouvrir.")

        panelTab = "home"
        panelShow("home")
    end)
    if not okB then
        Cohors_DB.ui_error = tostring(errB)
        msg("interface impossible : " .. tostring(errB) .. " — mode sans fenêtre (/cohors diag)")
        ui = nil
        return false
    end
    return true
end

-- --------------------------------------------------------------- mini-carte
-- Petite icône autour de la mini-carte (comme les autres addons) : clic gauche =
-- ouvrir/fermer le panneau, glisser = déplacer autour du cercle (position mémorisée).
function Cohors_TogglePanel()
    buildPanel()
    if not ui then return end
    if ui:IsShown() then
        ui:Hide()
    else
        ui:Show()
        if panelShow then pcall(panelShow, "home") end      -- toujours l'accueil : où en est-on ?
    end
end

function Cohors_BuildMinimapButton()
    if Cohors_MinimapBtn then return end
    local ok, b = pcall(CreateFrame, "Button", "CohorsMinimapButton", Minimap)
    if not ok or not b then
        Cohors_DB.mm_error = tostring(b)
        return
    end
    Cohors_MinimapBtn = b
    b:SetSize(32, 32)
    b:SetFrameStrata("MEDIUM")
    b:SetMovable(true)
    b:RegisterForDrag("LeftButton")
    b:SetHighlightTexture("Interface\\Minimap\\UI-Minimap-ZoomButton-Highlight")
    local ring = b:CreateTexture(nil, "BACKGROUND")
    ring:SetTexture("Interface\\Minimap\\MiniMap-TrackingBorder")
    ring:SetAllPoints(true)
    local ic = b:CreateTexture(nil, "ARTWORK")
    ic:SetTexture("Interface\\AddOns\\Cohors\\icon.tga")
    ic:SetSize(20, 20)
    ic:SetPoint("CENTER", 0, 1)
    local function place()
        local a = math.rad(tonumber(Cohors_DB.mm_angle) or 220)
        b:ClearAllPoints()
        b:SetPoint("CENTER", Minimap, "CENTER", math.cos(a) * 80, math.sin(a) * 80)
    end
    place()
    b:SetScript("OnDragStart", function(self)
        self:SetScript("OnUpdate", function()
            local mx, my = GetCursorPosition()
            local sc = Minimap:GetEffectiveScale()
            local cx, cy = Minimap:GetCenter()
            local ang = math.deg(math.atan2(my / sc - cy, mx / sc - cx))
            Cohors_DB.mm_angle = ang
            place()
        end)
    end)
    b:SetScript("OnDragStop", function(self) self:SetScript("OnUpdate", nil) end)
    b:SetScript("OnClick", function(self, button)
        if button == "LeftButton" then
            dtrace("clic « mini-carte »")
            local okT, errT = pcall(Cohors_TogglePanel)
            if not okT then
                Cohors_DB.last_error = "mini-carte : " .. tostring(errT)
                msg("erreur (mini-carte) — " .. tostring(errT))
            end
        end
    end)
    b:SetScript("OnEnter", function(self)
        GameTooltip:SetOwner(self, "ANCHOR_LEFT")
        GameTooltip:AddLine("Cohors — compagnon de guilde")
        GameTooltip:AddLine("Clic gauche : ouvrir ou fermer le panneau", 1, 1, 1)
        GameTooltip:AddLine("Glisser : déplacer autour de la mini-carte", 1, 1, 1)
        GameTooltip:Show()
    end)
    b:SetScript("OnLeave", function() GameTooltip:Hide() end)
end

function Cohors_Refresh()
    if ui and ui:IsShown() and not collecting and showSummary then
        pcall(showSummary)
    end
end

-- commande unique et toujours disponible
Cohors_DB.file_ok = ADDON_VER   -- marqueur : le chargement est ALLÉ JUSQU'AU BOUT du fichier
msg("v" .. ADDON_VER .. " — fichier execute jusqu au bout (dossier " .. tostring(ADDON_NAME or "?") .. "). Si aucun autre message Cohors n apparait ensuite, le probleme est cote client.")

SLASH_Cohors1 = "/cohors"
SlashCmdList["Cohors"] = function(arg)
    arg = (arg or ""):lower()
    dtrace("commande : /cohors " .. arg)
    local okAll, errAll = pcall(function()
        if arg == "" then
            buildPanel()
            if ui then ui:Show() end
            if panelShow then pcall(panelShow, "home") end
            msg(("v%s · dossier « %s » (TOC %s) — l'onglet Accueil montre où tu en es ; chaque onglet explique ses étapes.")
                :format(ADDON_VER, tostring(ADDON_NAME or "?"), tostring(tocVersion())))
            if Cohors_DB.export and showSummary then pcall(showSummary) end
        elseif arg == "collect" then
            buildPanel()
            if ui then ui:Show() end
            if panelShow then pcall(panelShow, "collecter") end
            Cohors_Collect()
        elseif arg == "export" then
            buildPanel()
            if ui and eb and Cohors_DB.export then
                ui:Show()
                if panelShow then pcall(panelShow, "collecter") end
                eb:SetText(Cohors_DB.export)
                eb:HighlightText()
                eb:SetFocus()
            elseif Cohors_DB.export then
                msg("pas de fenêtre — utilise /cohors diag puis envoie le fichier.")
            else
                msg("aucune donnée — onglet Calendrier > « Lire le calendrier » (ou /cohors collect) d'abord.")
            end
        elseif arg == "diag" then
            dumpDiag(true)
        elseif arg == "recettes" then
            Cohors_Recipes()
        elseif arg == "wishlist" or arg == "wl" then
            Cohors_Wishlist()
        elseif arg == "ici" then
            Cohors_WLZoneCheck(true)
        elseif arg == "loot" then
            buildPanel()
            if ui then ui:Show() end
            if panelShow then pcall(panelShow, "loot") end
            Cohors_LCEvening()
        elseif arg == "boss" then
            Cohors_LCBoss(0)
        elseif arg == "reset" then
            Cohors_Reset()
        else
            msg("commandes : /cohors · /cohors collect · /cohors export · /cohors recettes · /cohors wishlist · /cohors ici · /cohors loot · /cohors boss · /cohors diag · /cohors reset")
        end
    end)
    if not okAll then
        msg("ERREUR (/cohors " .. arg .. ") — " .. tostring(errAll))
    end
end
