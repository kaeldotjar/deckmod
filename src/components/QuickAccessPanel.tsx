import {
  ButtonItem,
  DropdownItem,
  PanelSection,
  PanelSectionRow,
  Navigation,
  ToggleField,
} from "@decky/ui";
import { FC, useEffect, useState } from "react";
import {
  DetectedGame,
  FULLSCREEN_ROUTE,
  InstalledMod,
  QueueItem,
  apiGetDownloadQueue,
  apiGetMods,
  apiScanGames,
  apiSetVanillaOnlineMode,
  apiToggleMod,
  applySteamLaunchOptions,
} from "../api";

export const QuickAccessPanel: FC = () => {
  const [games, setGames] = useState<DetectedGame[]>([]);
  const [selectedAppId, setSelectedAppId] = useState<number | null>(null);
  const [mods, setMods] = useState<InstalledMod[]>([]);
  const [queue, setQueue] = useState<QueueItem[]>([]);
  const [busy, setBusy] = useState<boolean>(false);

  const selectedGame = games.find((g) => g.app_id === selectedAppId) ?? null;

  const refreshData = async (targetAppId?: number) => {
    const foundGames = await apiScanGames();
    setGames(foundGames);
    const activeId = targetAppId ?? selectedAppId ?? foundGames[0]?.app_id ?? null;
    setSelectedAppId(activeId);
    if (activeId !== null) {
      const [gameMods, dlQueue] = await Promise.all([
        apiGetMods(activeId),
        apiGetDownloadQueue(activeId),
      ]);
      setMods(gameMods);
      setQueue(dlQueue);
    }
  };

  useEffect(() => {
    void refreshData();
  }, []);

  const handleVanillaToggle = async (vanillaEnabled: boolean) => {
    if (!selectedGame || busy) return;
    setBusy(true);
    try {
      const res = await apiSetVanillaOnlineMode(selectedGame.app_id, vanillaEnabled, "");
      applySteamLaunchOptions(selectedGame.app_id, res.recommended_launch_options);
      await refreshData(selectedGame.app_id);
    } finally {
      setBusy(false);
    }
  };

  const handleModToggle = async (mod: InstalledMod, enabled: boolean) => {
    if (!selectedGame || busy) return;
    setBusy(true);
    try {
      const res = await apiToggleMod(selectedGame.app_id, mod.id, enabled);
      applySteamLaunchOptions(selectedGame.app_id, res.recommended_launch_options);
      await refreshData(selectedGame.app_id);
    } finally {
      setBusy(false);
    }
  };

  const pendingClicks = queue.filter((q) => q.status === "awaiting_user_click").length;

  return (
    <>
      <PanelSection title="DeckMod - Acoes Rapidas">
        <PanelSectionRow>
          <ButtonItem
            layout="below"
            onClick={() => {
              Navigation.CloseSideMenus();
              Navigation.Navigate(FULLSCREEN_ROUTE);
            }}
          >
            Abrir Gerenciador em Tela Cheia
          </ButtonItem>
        </PanelSectionRow>

        {games.length > 0 && (
          <PanelSectionRow>
            <DropdownItem
              label="Jogo Ativo"
              rgOptions={games.map((g) => ({
                label: `${g.name} (${g.storage_medium.toUpperCase()})`,
                data: g.app_id,
              }))}
              selectedOption={selectedAppId}
              onChange={(opt) => {
                const nextId = Number(opt.data);
                setSelectedAppId(nextId);
                void refreshData(nextId);
              }}
            />
          </PanelSectionRow>
        )}

        {selectedGame && (
          <PanelSectionRow>
            <ToggleField
              label="Modo Vanilla / Online Seguro"
              description="Remove hardlinks e limpa DLL overrides para jogar online sem risco"
              checked={selectedGame.vanilla_mode}
              disabled={busy}
              onChange={(val) => void handleVanillaToggle(val)}
            />
          </PanelSectionRow>
        )}

        {pendingClicks > 0 && (
          <PanelSectionRow>
            <ButtonItem
              layout="below"
              description={`${pendingClicks} mod(s) aguardando clique em Slow Download`}
              onClick={() => {
                Navigation.CloseSideMenus();
                Navigation.Navigate(FULLSCREEN_ROUTE);
              }}
            >
              Continuar Fila Gratuita ({pendingClicks})
            </ButtonItem>
          </PanelSectionRow>
        )}
      </PanelSection>

      {selectedGame && !selectedGame.vanilla_mode && (
        <PanelSection title={`Mods Instalados (${mods.length})`}>
          {mods.slice(0, 8).map((mod) => (
            <PanelSectionRow key={mod.id}>
              <ToggleField
                label={mod.name}
                description={`Prioridade #${mod.priority + 1}`}
                checked={Boolean(mod.enabled)}
                disabled={busy}
                onChange={(val) => void handleModToggle(mod, val)}
              />
            </PanelSectionRow>
          ))}
        </PanelSection>
      )}
    </>
  );
};
