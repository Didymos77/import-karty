-- Spouští se při načtení pluginu (start Lightroomu, LrForceInitPlugin):
-- smyčka na pozadí, která každých 10 s podívá do fronty aplikace Import karty (Fronta.lua).
-- Zastaví ji Konec.lua (vypnutí nebo znovunačtení pluginu, ukončení Lightroomu).
local LrTasks = import 'LrTasks'
local F = require 'Fronta'

_G.importKartyFrontaBezi = true
F.log('plugin Import karty načten, hlídám frontu')
LrTasks.startAsyncTask(function()
	LrTasks.sleep(5)   -- ať se katalog po startu nejdřív otevře
	while _G.importKartyFrontaBezi do
		F.projdi()
		LrTasks.sleep(10)
	end
	F.log('hlídání fronty zastaveno')
end)
