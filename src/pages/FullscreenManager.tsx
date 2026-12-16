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
import { addEventListener, removeEventListener, toaster } from "@decky/api";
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
  const [userLabel, setUserLabel] = useState<string>("Not connected");
  const [qrSession, setQrSession] = useState<QrPairingSession | null>(null);
  const [qrLoading, setQrLoading] = useState<boolean>(false);
  const [qrError, setQrError] = useState<string>("");
  const [showManualKey, setShowManualKey] = useState<boolean>(false);
  const [pendingFomods, setPendingFomods] = useState<PendingFomodSession[]>([]);
  const [lootSummary, setLootSummary] = useState<string>("");

  const formatError = (err: unknown): string =>
    err instanceof Error ? err.message : String(err);

  const reloadAll = async () => {
    try {
      const [status, detected, fomods] = await Promise.all([
        apiGetStatus(),
        apiScanGames(),
        apiGetPendingFomods(),
      ]);
      setPendingFomods(fomods);
      if (status.has_api_key) {
        setUserLabel(
          `${status.user_name} (${status.is_premium ? "Premium" : "Free Account"})`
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
    } catch (err) {
      setQrError(`Backend error: ${formatError(err)}`);
    }
  };

  const handleStartQr = async () => {
    if (qrLoading) return;
    setQrLoading(true);
    setQrError("");
    try {
      const sess = await apiStartQrPairing();
      setQrSession(sess);
    } catch (err) {
      const msg = formatError(err);
      setQrError(`Failed to start QR Code server: ${msg}`);
      toaster.toast({
        title: "DeckMod: QR Pairing Error",
        body: msg,
      });
    } finally {
      setQrLoading(false);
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
            title: `Free Queue & Collections (${queue.length})`,
            content: (
              <PanelSection title="Guided Download Without Premium Account">
                {selectedGame && (
                  <PanelSectionRow>
                    <TextField
                      label={`Collection Slug (${selectedGame.nexus_domain})`}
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
                        )
                          .then((res) => {
                            toaster.toast({
                              title: "DeckMod: Collection Loaded",
                              body: `${res.queued_count} mod(s) added to queue.`,
                            });
                            return reloadAll();
                          })
                          .catch((err) => {
                            toaster.toast({
                              title: "DeckMod: Collection Error",
                              body: formatError(err),
                            });
                          });
                      }}
                    >
                      Load Collection into Pausable Queue
                    </ButtonItem>
                  </PanelSectionRow>
                )}

                {nextPendingItem ? (
                  <PanelSectionRow>
                    <ButtonItem
                      layout="below"
                      description={`Next in queue: ${nextPendingItem.mod_name}. Click 'Slow Download' in Steam's browser; DeckMod captures the nxm:// link automatically!`}
                      onClick={() => {
                        Navigation.NavigateToExternalWeb(nextPendingItem.web_download_url);
                      }}
                    >
                      Open Official Page (Slow Download)
                    </ButtonItem>
                  </PanelSectionRow>
                ) : (
                  <PanelSectionRow>
                    <div>No mods currently awaiting manual click.</div>
                  </PanelSectionRow>
                )}
              </PanelSection>
            ),
          },
          {
            id: "mods",
            title: `Mods & Priority (${mods.length})`,
            content: (
              <PanelSection title="Controller Priority Order (Lower in list wins file conflicts)">
                {selectedGame && (
                  <PanelSectionRow>
                    <ButtonItem
                      layout="below"
                      description={
                        lootSummary ||
                        "Automatically sorts .esm / .esl / .esp plugins via LOOT/TES4 and writes plugins.txt to Proton prefix"
                      }
                      onClick={() => {
                        void apiSortLoadOrder(selectedGame.app_id).then((res) => {
                          if (!res.supported) {
                            setLootSummary("This game does not use Bethesda Load Order (.esp/.esm).");
                            return;
                          }
                          const missingCount = Object.keys(res.missing_masters).length;
                          setLootSummary(
                            `${res.sorted_plugins.length} plugins sorted (${res.engine})` +
                              (missingCount > 0
                                ? ` • Warning: ${missingCount} plugin(s) missing a required Master!`
                                : " • All required Masters present!")
                          );
                        });
                      }}
                    >
                      Sort Plugins (.esp/.esm) with LOOT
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
                        Up
                      </DialogButton>
                      <DialogButton
                        style={{ width: "64px", minWidth: "64px" }}
                        disabled={idx === mods.length - 1}
                        onClick={() => void movePriority(idx, 1)}
                      >
                        Down
                      </DialogButton>
                    </Focusable>
                  </PanelSectionRow>
                ))}
              </PanelSection>
            ),
          },
          {
            id: "account",
            title: "Nexus Account & Games",
            content: (
              <PanelSection title={`Nexus Mods Status: ${userLabel}`}>
                {qrError && (
                  <PanelSectionRow>
                    <div
                      style={{
                        background: "rgba(220, 53, 69, 0.2)",
                        border: "1px solid #dc3545",
                        color: "#ff9aa2",
                        borderRadius: "10px",
                        padding: "10px 14px",
                        fontSize: "13px",
                        width: "100%",
                      }}
                    >
                      {qrError}
                    </div>
                  </PanelSectionRow>
                )}

                {!qrSession ? (
                  <PanelSectionRow>
                    <ButtonItem
                      layout="below"
                      disabled={qrLoading}
                      description="Scan with your phone camera on the same Wi-Fi to paste your API Key without using the virtual keyboard"
                      onClick={() => {
                        void handleStartQr();
                      }}
                    >
                      {qrLoading
                        ? "Starting Wi-Fi QR Server..."
                        : "Connect via Phone QR Code (Recommended)"}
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
                      <svg
                        viewBox={`0 0 ${qrSession.qr_viewbox_size || 37} ${qrSession.qr_viewbox_size || 37}`}
                        shapeRendering="crispEdges"
                        role="img"
                        aria-label="Wi-Fi Pairing QR Code"
                        style={{
                          width: "176px",
                          height: "176px",
                          borderRadius: "10px",
                          background: "#ffffff",
                          flexShrink: 0,
                        }}
                      >
                        <rect
                          width={qrSession.qr_viewbox_size || 37}
                          height={qrSession.qr_viewbox_size || 37}
                          fill="#ffffff"
                          rx="1.5"
                        />
                        <path d={qrSession.qr_svg_path} fill="#0e141b" />
                      </svg>
                      <div style={{ flex: 1 }}>
                        <div style={{ fontSize: "13px", color: "#8f98a0" }}>
                          PHONE CONFIRMATION PIN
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
                        <div style={{ fontSize: "13px", lineHeight: 1.45, marginBottom: "6px" }}>
                          1. Connect your phone to the same Wi-Fi ({qrSession.lan_ip})<br />
                          2. Point your camera at the QR Code<br />
                          3. Tap Open Nexus, copy your Personal API Key, and submit!
                        </div>
                        <div style={{ fontSize: "11px", color: "#8f98a0", marginBottom: "10px", wordBreak: "break-all" }}>
                          Direct URL: {qrSession.url}
                        </div>
                        <DialogButton
                          style={{ width: "200px" }}
                          onClick={() => {
                            void apiStopQrPairing().then(() => setQrSession(null));
                          }}
                        >
                          Cancel QR Code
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
                      ? "Hide Manual Entry on Steam Deck"
                      : "Alternative: Enter API Key Manually on Deck"}
                  </ButtonItem>
                </PanelSectionRow>

                {showManualKey && (
                  <>
                    <PanelSectionRow>
                      <ButtonItem
                        layout="below"
                        description="Opens the official API Keys page of your free account in Steam's browser"
                        onClick={() =>
                          Navigation.NavigateToExternalWeb(
                            "https://www.nexusmods.com/users/myaccount?tab=api+access"
                          )
                        }
                      >
                        Open Nexus API Key Page
                      </ButtonItem>
                    </PanelSectionRow>
                    <PanelSectionRow>
                      <TextField
                        label="Nexus Mods Personal API Key"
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
                          void apiSaveNexusApiKey(apiKeyInput.trim())
                            .then((user) => {
                              toaster.toast({
                                title: "DeckMod: Nexus Account Saved!",
                                body: `Connected as ${user.name}.`,
                              });
                              return reloadAll();
                            })
                            .catch((err) => {
                              setQrError(`Failed to validate API Key: ${formatError(err)}`);
                            });
                        }}
                      >
                        Validate & Save Free Account
                      </ButtonItem>
                    </PanelSectionRow>
                  </>
                )}

                <PanelSectionRow>
                  <div>
                    Detected games on SteamOS:{" "}
                    {games.map((g) => `${g.name} [${g.storage_medium}]`).join(", ") ||
                      "No supported games detected yet"}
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
