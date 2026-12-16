import {
  ButtonItem,
  DialogButton,
  Focusable,
  Navigation,
  PanelSection,
  PanelSectionRow,
  Tabs,
  TextField,
} from "@decky/ui";
import { addEventListener, removeEventListener } from "@decky/api";
import { FC, useEffect, useState } from "react";
import {
  DetectedGame,
  InstalledMod,
  PendingFomodSession,
  QrPairingSession,
  QueueItem,
  apiEnqueueCollection,
  apiGetDownloadQueue,
  apiGetMods,
  apiGetPendingFomods,
  apiGetStatus,
  apiSaveNexusApiKey,
  apiScanGames,
  apiSortLoadOrder,
  apiStartQrPairing,
  apiStopQrPairing,
  apiUpdateModPriority,
  applySteamLaunchOptions,
} from "../api";
import { FomodWizardModal } from "../components/FomodWizardModal";

export const FullscreenManager: FC = () => {
  const [activeTab, setActiveTab] = useState<string>("queue");
  const [games, setGames] = useState<DetectedGame[]>([]);
  const [selectedGame, setSelectedGame] = useState<DetectedGame | null>(null);
  const [queue, setQueue] = useState<QueueItem[]>([]);
  const [mods, setMods] = useState<InstalledMod[]>([]);
  const [collectionSlug, setCollectionSlug] = useState<string>("");
  const [apiKeyInput, setApiKeyInput] = useState<string>("");
  const [userLabel, setUserLabel] = useState<string>("Nao conectado");
  const [qrSession, setQrSession] = useState<QrPairingSession | null>(null);
  const [showManualKey, setShowManualKey] = useState<boolean>(false);
  const [pendingFomods, setPendingFomods] = useState<PendingFomodSession[]>([]);
  const [lootSummary, setLootSummary] = useState<string>("");

  const reloadAll = async () => {
    const [status, detected, fomods] = await Promise.all([
      apiGetStatus(),
      apiScanGames(),
      apiGetPendingFomods(),
    ]);
    setPendingFomods(fomods);
    if (status.has_api_key) {
      setUserLabel(
        `${status.user_name} (${status.is_premium ? "Premium" : "Conta Gratuita"})`
      );
    }
    setGames(detected);
    const active = selectedGame ?? detected[0] ?? null;
    setSelectedGame(active);
    if (active) {
      const [q, m] = await Promise.all([
        apiGetDownloadQueue(active.app_id),
        apiGetMods(active.app_id),
      ]);
      setQueue(q);
      setMods(m);
    }
  };

  useEffect(() => {
    void reloadAll();
    const onQueueUpdate = () => {
      void reloadAll();
    };
    const onAuthDone = () => {
      setQrSession(null);
      void reloadAll();
    };
    const onFomodReq = () => {
      void reloadAll();
    };
    addEventListener("queue_updated", onQueueUpdate);
    addEventListener("auth_completed", onAuthDone);
    addEventListener("fomod_required", onFomodReq);
    return () => {
      removeEventListener("queue_updated", onQueueUpdate);
      removeEventListener("auth_completed", onAuthDone);
      removeEventListener("fomod_required", onFomodReq);
      void apiStopQrPairing();
    };
  }, []);

  const nextPendingItem = queue.find((q) => q.status === "awaiting_user_click") ?? null;

  const movePriority = async (index: number, delta: -1 | 1) => {
    if (!selectedGame) return;
    const targetIndex = index + delta;
    if (targetIndex < 0 || targetIndex >= mods.length) return;

    const copy = [...mods];
    const [moved] = copy.splice(index, 1);
    copy.splice(targetIndex, 0, moved);
    setMods(copy);

    const res = await apiUpdateModPriority(
      selectedGame.app_id,
      copy.map((m) => m.id)
    );
    applySteamLaunchOptions(selectedGame.app_id, res.recommended_launch_options);
  };

  return (
    <div
      style={{
        marginTop: "40px",
        height: "calc(100% - 40px)",
        padding: "16px 24px",
        overflowY: "auto",
      }}
    >
      {pendingFomods[0] && (
        <FomodWizardModal
          session={pendingFomods[0]}
          onFinished={() => void reloadAll()}
        />
      )}

      <Tabs
        activeTab={activeTab}
        onShowTab={(tabId: string) => setActiveTab(tabId)}
        tabs={[
          {
            id: "queue",
            title: `Fila Gratuita & Collections (${queue.length})`,
            content: (
              <PanelSection title="Download Assistido Sem Conta Premium">
                {selectedGame && (
                  <PanelSectionRow>
                    <TextField
                      label={`Slug da Collection (${selectedGame.nexus_domain})`}
                      value={collectionSlug}
                      onChange={(e) => setCollectionSlug(e.target.value)}
                    />
                  </PanelSectionRow>
                )}

                {selectedGame && (
                  <PanelSectionRow>
                    <ButtonItem
                      layout="below"
                      onClick={() => {
                        if (!collectionSlug.trim()) return;
                        void apiEnqueueCollection(
                          selectedGame.app_id,
                          selectedGame.nexus_domain,
                          collectionSlug.trim()
                        ).then(() => reloadAll());
                      }}
                    >
                      Carregar Collection na Fila Pausavel
                    </ButtonItem>
                  </PanelSectionRow>
                )}

                {nextPendingItem ? (
                  <PanelSectionRow>
                    <ButtonItem
                      layout="below"
                      description={`Proximo da fila: ${nextPendingItem.mod_name}. Clique em 'Slow Download' no navegador do Steam; o DeckMod captura o nxm:// sozinho!`}
                      onClick={() => {
                        Navigation.NavigateToExternalWeb(nextPendingItem.web_download_url);
                      }}
                    >
                      Abrir Pagina Oficial (Slow Download)
                    </ButtonItem>
                  </PanelSectionRow>
                ) : (
                  <PanelSectionRow>
                    <div>Nenhum mod aguardando clique manual no momento.</div>
                  </PanelSectionRow>
                )}
              </PanelSection>
            ),
          },
          {
            id: "mods",
            title: `Mods & Prioridade (${mods.length})`,
            content: (
              <PanelSection title="Ordem de Prioridade no Controle (Quem esta mais embaixo vence)">
                {selectedGame && (
                  <PanelSectionRow>
                    <ButtonItem
                      layout="below"
                      description={
                        lootSummary ||
                        "Ordena automaticamente plugins .esm / .esl / .esp via LOOT/TES4 e grava plugins.txt no prefixo Proton"
                      }
                      onClick={() => {
                        void apiSortLoadOrder(selectedGame.app_id).then((res) => {
                          if (!res.supported) {
                            setLootSummary("Este jogo nao utiliza Load Order Bethesda (.esp/.esm).");
                            return;
                          }
                          const missingCount = Object.keys(res.missing_masters).length;
                          setLootSummary(
                            `${res.sorted_plugins.length} plugins ordenados (${res.engine})` +
                              (missingCount > 0
                                ? ` • Atencao: ${missingCount} plugin(s) com Master ausente!`
                                : " • Todos os Masters presentes!")
                          );
                        });
                      }}
                    >
                      Ordenar Plugins (.esp/.esm) com LOOT
                    </ButtonItem>
                  </PanelSectionRow>
                )}

                {mods.map((mod, idx) => (
                  <PanelSectionRow key={mod.id}>
                    <Focusable
                      style={{
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "space-between",
                        gap: "8px",
                        width: "100%",
                      }}
                    >
                      <div style={{ flex: 1 }}>
                        <strong>#{idx + 1}</strong> {mod.name} (v{mod.version})
                      </div>
                      <DialogButton
                        style={{ width: "64px", minWidth: "64px" }}
                        disabled={idx === 0}
                        onClick={() => void movePriority(idx, -1)}
                      >
                        Subir
                      </DialogButton>
                      <DialogButton
                        style={{ width: "64px", minWidth: "64px" }}
                        disabled={idx === mods.length - 1}
                        onClick={() => void movePriority(idx, 1)}
                      >
                        Descer
                      </DialogButton>
                    </Focusable>
                  </PanelSectionRow>
                ))}
              </PanelSection>
            ),
          },
          {
            id: "account",
            title: "Conta Nexus & Jogos",
            content: (
              <PanelSection title={`Status Nexus Mods: ${userLabel}`}>
                {!qrSession ? (
                  <PanelSectionRow>
                    <ButtonItem
                      layout="below"
                      description="Escaneie com a camera do celular no mesmo Wi-Fi para colar sua API Key sem usar o teclado virtual"
                      onClick={() => {
                        void apiStartQrPairing().then((sess) => setQrSession(sess));
                      }}
                    >
                      Conectar pelo Celular via QR Code (Recomendado)
                    </ButtonItem>
                  </PanelSectionRow>
                ) : (
                  <PanelSectionRow>
                    <div
                      style={{
                        display: "flex",
                        alignItems: "center",
                        gap: "24px",
                        background: "#16202d",
                        borderRadius: "12px",
                        padding: "16px",
                        width: "100%",
                      }}
                    >
                      <img
                        src={qrSession.qr_svg_data_uri}
                        alt="QR Code de Pareamento Wi-Fi"
                        style={{
                          width: "176px",
                          height: "176px",
                          borderRadius: "10px",
                          background: "#ffffff",
                          flexShrink: 0,
                        }}
                      />
                      <div style={{ flex: 1 }}>
                        <div style={{ fontSize: "13px", color: "#8f98a0" }}>
                          PIN DE CONFIRMACAO NO CELULAR
                        </div>
                        <div
                          style={{
                            fontSize: "30px",
                            fontWeight: 800,
                            letterSpacing: "0.2em",
                            color: "#a4d007",
                            margin: "4px 0 10px 0",
                          }}
                        >
                          {qrSession.pin}
                        </div>
                        <div style={{ fontSize: "13px", lineHeight: 1.45, marginBottom: "10px" }}>
                          1. Conecte o celular no mesmo Wi-Fi ({qrSession.lan_ip})<br />
                          2. Aponte a camera para o QR Code ao lado<br />
                          3. Toque em abrir Nexus, copie sua Personal API Key e envie!
                        </div>
                        <DialogButton
                          style={{ width: "200px" }}
                          onClick={() => {
                            void apiStopQrPairing().then(() => setQrSession(null));
                          }}
                        >
                          Cancelar QR Code
                        </DialogButton>
                      </div>
                    </div>
                  </PanelSectionRow>
                )}

                <PanelSectionRow>
                  <ButtonItem
                    layout="below"
                    onClick={() => setShowManualKey((prev) => !prev)}
                  >
                    {showManualKey
                      ? "Ocultar Digitacao Manual no Steam Deck"
                      : "Alternativa: Digitar API Key Manualmente no Deck"}
                  </ButtonItem>
                </PanelSectionRow>

                {showManualKey && (
                  <>
                    <PanelSectionRow>
                      <ButtonItem
                        layout="below"
                        description="Abre a pagina oficial de chaves da sua conta gratuita no browser do Steam"
                        onClick={() =>
                          Navigation.NavigateToExternalWeb(
                            "https://www.nexusmods.com/users/myaccount?tab=api+access"
                          )
                        }
                      >
                        Abrir Pagina de API Key no Nexus
                      </ButtonItem>
                    </PanelSectionRow>
                    <PanelSectionRow>
                      <TextField
                        label="Personal API Key do Nexus Mods"
                        bIsPassword
                        value={apiKeyInput}
                        onChange={(e) => setApiKeyInput(e.target.value)}
                      />
                    </PanelSectionRow>
                    <PanelSectionRow>
                      <ButtonItem
                        layout="below"
                        onClick={() => {
                          if (!apiKeyInput.trim()) return;
                          void apiSaveNexusApiKey(apiKeyInput.trim()).then(() => reloadAll());
                        }}
                      >
                        Validar e Salvar Conta Gratuita
                      </ButtonItem>
                    </PanelSectionRow>
                  </>
                )}

                <PanelSectionRow>
                  <div>
                    Jogos detectados no SteamOS:{" "}
                    {games.map((g) => `${g.name} [${g.storage_medium}]`).join(", ") ||
                      "Nenhum dos jogos iniciais encontrado"}
                  </div>
                </PanelSectionRow>
              </PanelSection>
            ),
          },
        ]}
      />
    </div>
  );
};
