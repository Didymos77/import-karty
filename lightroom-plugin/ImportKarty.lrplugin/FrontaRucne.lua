-- Položka menu: projde frontu z aplikace Import karty hned (jinak to dělá smyčka každých 10 s).
local LrDialogs = import 'LrDialogs'
local LrTasks = import 'LrTasks'
local F = require 'Fronta'

LrTasks.startAsyncTask(function()
	local hotovo, ceka = F.projdi()
	if hotovo == 0 and ceka == 0 then
		LrDialogs.message('Import karty', 'Ve frontě nic nečeká. Všechno z aplikace Import karty už je v katalogu.', 'info')
	else
		LrDialogs.message('Import karty', 'Hotové fronty: ' .. hotovo .. ', čekající: ' .. ceka
			.. '.\nPodrobnosti ukazuje aplikace Import karty pod výslednou větou.', 'info')
	end
end)
