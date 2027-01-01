-- Fronta z aplikace Import karty.
-- Po úspěšné kopii karty zapíše po-kopii.py do složky fronty soubor <běh>.fronta se seznamem
-- nově zkopírovaných souborů. Plugin ho tu najde (smyčka z Init.lua, každých 10 s, nebo
-- položka menu 5), soubory přidá do katalogu NA MÍSTĚ (catalog:addPhoto, nic nekopíruje,
-- nic nepřesouvá) a vedle zapíše <běh>.vysledek s jednou větou pro aplikaci.
-- Hotová fronta se přejmenuje na .zpracovano (nic se nemaže).
-- Fronta čeká dál, když: je otevřený jiný katalog, cílový disk není připojený, katalog je
-- zaneprázdněný (zápis se nepovedl). Barvu složky SDK neumí (LrFolder nemá žádnou metodu
-- na štítek), tu řeší po-kopii.py mimo Lr (volitelné).
local LrApplication = import 'LrApplication'
local LrFileUtils = import 'LrFileUtils'
local LrPathUtils = import 'LrPathUtils'
local LrTasks = import 'LrTasks'
local LrDate = import 'LrDate'

local F = {}
F.SLOZKA = LrPathUtils.getStandardFilePath('home') .. '/Library/Application Support/Import karty/lr-fronta'
F.DAVKA = 100
F.bezi = false

local function ted()
	return LrDate.timeToUserFormat(LrDate.currentTime(), '%Y-%m-%d %H:%M:%S')
end

function F.log(zprava)
	LrFileUtils.createAllDirectories(F.SLOZKA)
	local f = io.open(F.SLOZKA .. '/plugin.log', 'a')
	if f then
		f:write(ted() .. ' ' .. zprava .. '\n')
		f:close()
	end
end

local function soubory(n)
	return n .. (n == 1 and ' soubor' or ((n >= 2 and n <= 4) and ' soubory' or ' souborů'))
end

local function jmeno(cesta)
	return LrPathUtils.leafName(cesta or '')
end

function F.nacti(cesta)
	local f = io.open(cesta, 'r')
	if not f then return nil end
	local q = { soubory = {} }
	for radek in f:lines() do
		local k, v = string.match(radek, '^([%w_]+)=(.*)$')
		if k == 'soubor' then
			table.insert(q.soubory, v)
		elseif k then
			q[k] = v
		end
	end
	f:close()
	return q
end

-- 2.0: .vysledek nese i čísla (celkem, pridano, uz_bylo, chybi, chyby), aby auto-import.py
-- ověřil počet přidaných proti zkopírovaným strojově, ne čtením věty. Věta zůstává stejná.
local function zapisVysledek(fronta, stav, veta, pocty)
	local cil = string.gsub(fronta, '%.fronta$', '.vysledek')
	local f = io.open(cil .. '.tmp', 'w')
	if not f then return end
	f:write('stav=' .. stav .. '\nveta=' .. veta .. '\ncas=' .. ted() .. '\n')
	if pocty then
		for _, k in ipairs({ 'celkem', 'pridano', 'uz_bylo', 'chybi', 'chyby' }) do
			f:write(k .. '=' .. tostring(pocty[k] or 0) .. '\n')
		end
	end
	f:close()
	-- Lightroom os.rename nemá: přes LrFileUtils.
	-- move neumí přepsat existující cíl, proto starý výsledek nejdřív smazat.
	if LrFileUtils.exists(cil) then LrFileUtils.delete(cil) end
	LrFileUtils.move(cil .. '.tmp', cil)
end

-- Zpracuje jednu frontu. Vrací true, když je hotová (přejmenuje ji na .zpracovano).
function F.zpracujJednu(fronta)
	local q = F.nacti(fronta)
	if not q or #q.soubory == 0 then
		zapisVysledek(fronta, 'hotovo', 'Lightroom: ve frontě nebyly žádné soubory.',
			{ celkem = 0, pridano = 0, uz_bylo = 0, chybi = 0, chyby = 0 })
		LrFileUtils.move(fronta, string.gsub(fronta, '%.fronta$', '.zpracovano'))
		return true
	end
	local katalog = LrApplication.activeCatalog()
	local otevreny = katalog:getPath()
	if q.katalog and q.katalog ~= '' and otevreny ~= q.katalog then
		zapisVysledek(fronta, 'ceka', 'Lightroom má otevřený jiný katalog (' .. jmeno(otevreny)
			.. '). Fotky čekají na katalog ' .. jmeno(q.katalog) .. ', přidám je, až ho otevřeš.')
		return false
	end

	local cekaji, uzBylo, chybi = {}, 0, 0
	for _, p in ipairs(q.soubory) do
		if not LrFileUtils.exists(p) then
			chybi = chybi + 1
		elseif katalog:findPhotoByPath(p) then
			uzBylo = uzBylo + 1
		else
			table.insert(cekaji, p)
		end
	end
	if chybi == #q.soubory then
		zapisVysledek(fronta, 'ceka', 'Lightroom: soubory na disku nevidím (je cílový disk připojený?). '
			.. 'Fronta čeká, přidám je, až disk bude připojený.')
		return false
	end

	local pridano, chyby, prvniChyba = 0, 0, nil
	local i = 1
	while i <= #cekaji do
		local davka = {}
		for j = i, math.min(i + F.DAVKA - 1, #cekaji) do
			davka[#davka + 1] = cekaji[j]
		end
		local stav = katalog:withWriteAccessDo('Import karty', function()
			for _, p in ipairs(davka) do
				-- LrTasks.pcall: obyčejný pcall neumí přes yield uvnitř SDK
				local ok, chyba = LrTasks.pcall(function() return katalog:addPhoto(p) end)
				if ok then
					pridano = pridano + 1
				else
					chyby = chyby + 1
					prvniChyba = prvniChyba or (jmeno(p) .. ': ' .. tostring(chyba))
				end
			end
		end, { timeout = 60 })
		if stav ~= 'executed' then
			zapisVysledek(fronta, 'ceka', 'Lightroom byl zaneprázdněný, zatím přidáno ' .. pridano
				.. ' z ' .. #cekaji .. '. Zbytek zkusím za chvíli sám.')
			F.log('zápis do katalogu se nepovedl (' .. tostring(stav) .. '), ' .. jmeno(fronta) .. ' čeká')
			return false
		end
		i = i + F.DAVKA
	end

	local veta = 'V Lightroomu (katalog ' .. jmeno(otevreny) .. '): přidáno ' .. pridano
	if uzBylo > 0 then veta = veta .. ', ' .. uzBylo .. ' už tam bylo' end
	veta = veta .. ' (bez kopírování).'
	if chybi > 0 then veta = veta .. ' Na disku chybí ' .. soubory(chybi) .. '.' end
	if chyby > 0 then veta = veta .. ' Lightroom nevzal ' .. soubory(chyby) .. ', první: ' .. prvniChyba end
	zapisVysledek(fronta, (chyby > 0 or chybi > 0) and 'chyba' or 'hotovo', veta,
		{ celkem = #q.soubory, pridano = pridano, uz_bylo = uzBylo, chybi = chybi, chyby = chyby })
	LrFileUtils.move(fronta, string.gsub(fronta, '%.fronta$', '.zpracovano'))
	F.log(jmeno(fronta) .. ': ' .. veta)
	return true
end

-- Projde všechny čekající fronty. Vrací počet hotových a počet čekajících.
function F.projdi()
	if F.bezi then return 0, 0 end
	if not LrFileUtils.exists(F.SLOZKA) then return 0, 0 end
	F.bezi = true
	local hotovo, ceka = 0, 0
	local fronty = {}
	for cesta in LrFileUtils.files(F.SLOZKA) do
		if string.match(cesta, '%.fronta$') then table.insert(fronty, cesta) end
	end
	table.sort(fronty)
	for _, cesta in ipairs(fronty) do
		local ok, vysledek = LrTasks.pcall(F.zpracujJednu, cesta)
		if not ok then
			F.log('chyba u ' .. jmeno(cesta) .. ': ' .. tostring(vysledek))
			zapisVysledek(cesta, 'ceka', 'Lightroom: přidání spadlo (' .. tostring(vysledek)
				.. '). Fronta zůstává, zkusím znovu.')
			ceka = ceka + 1
		elseif vysledek then
			hotovo = hotovo + 1
		else
			ceka = ceka + 1
		end
	end
	F.bezi = false
	return hotovo, ceka
end

return F
