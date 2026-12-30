-- Import karty pro Lightroom Classic: přidá do katalogu fotky, které aplikace Import karty
-- zkopírovala z karty (fronta v ~/Library/Application Support/Import karty/lr-fronta).
-- Fotky se přidávají na místě (catalog:addPhoto), nic se nekopíruje ani nepřesouvá.
-- Instalace: lightroom-plugin/install.sh, nebo Soubor > Správce zásuvných modulů > Přidat.
return {
	LrSdkVersion = 14.0,
	LrSdkMinimumVersion = 6.0,
	LrToolkitIdentifier = 'org.importkarty.lrplugin',
	LrPluginName = 'Import karty',
	LrLibraryMenuItems = {
		{ title = 'Import karty: přidat čekající fotky (jinak samo do 10 s)', file = 'FrontaRucne.lua' },
	},
	-- Fronta se hlídá sama od startu Lightroomu.
	LrForceInitPlugin = true,
	LrInitPlugin = 'Init.lua',
	LrShutdownPlugin = 'Konec.lua',
	VERSION = { major = 1, minor = 4, revision = 0 },
}
