import {
  ButtonItem,
  DialogButton,
  DropdownItem,
  Field,
  Focusable,
  Navigation,
  PanelSection,
  PanelSectionRow,
  Tabs,
  TextField,
} from "@decky/ui";
import { addEventListener, removeEventListener, toaster } from "@decky/api";
import { FC, useEffect, useRef, useState } from "react";
import {
  DetectedGame,
  InstalledMod,
  NexusCollectionSearchItem,
  NexusModFileItem,
  NexusModSearchItem,
  PendingFomodSession,
  QrPairingSession,
  QueueItem,
  apiEnqueueCollection,
  apiEnqueueSingleMod,
  apiGetDownloadQueue,
  apiGetMods,
  apiGetNexusModFiles,
  apiGetPendingFomods,
  apiGetStatus,
  apiSaveNexusApiKey,
  apiScanGames,
  apiSearchNexusCollections,
  apiSearchNexusMods,
  apiSortLoadOrder,
  apiStartQrPairing,
  apiStopQrPairing,
  apiUpdateModPriority,
  applySteamLaunchOptions,
} from "../api";
import { FomodWizardModal } from "../components/FomodWizardModal";
import { NexusThumbnail } from "../components/NexusThumbnail";

function formatCompactCount(num: number): string {
  if (num >= 1_000_000) return `${(num / 1_000_000).toFixed(1)}M`;
  if (num >= 1_000) return `${(num / 1_000).toFixed(1)}k`;
  return String(num);
}

function formatFileSizeKb(kb: number): string {
  if (!kb || kb <= 0) return "Size N/A";
  if (kb >= 1024 * 1024) return `${(kb / (1024 * 1024)).toFixed(2)} GB`;
  if (kb >= 1024) return `${(kb / 1024).toFixed(1)} MB`;
  return `${kb} KB`;
}

const MODS_PAGE_SIZE = 15;
const COLLECTIONS_PAGE_SIZE = 8;

export const FullscreenManager: FC = () => {
  const scrollContainerRef = useRef<HTMLDivElement | null>(null);
  const [activeTab, setActiveTab] = useState<string>("browse");
  const [games, setGames] = useState<DetectedGame[]>([]);
  const [selectedGame, setSelectedGame] = useState<DetectedGame | null>(null);
  const [queue, setQueue] = useState<QueueItem[]>([]);
  const [mods, setMods] = useState<InstalledMod[]>([]);

  // Browse & Search Mods state
  const [searchQuery, setSearchQuery] = useState<string>("");
  const [sortBy, setSortBy] = useState<string>("endorsements");
  const [searchPage, setSearchPage] = useState<number>(0);
  const [searchResults, setSearchResults] = useState<NexusModSearchItem[]>([]);
  const [searchTotal, setSearchTotal] = useState<number>(0);
  const [searchLoading, setSearchLoading] = useState<boolean>(false);
  const [expandedModId, setExpandedModId] = useState<number | null>(null);
  const [modFilesMap, setModFilesMap] = useState<Record<number, NexusModFileItem[]>>({});
  const [loadingFilesModId, setLoadingFilesModId] = useState<number | null>(null);

  // Collections state
  const [collectionSlug, setCollectionSlug] = useState<string>("");
  const [collectionQuery, setCollectionQuery] = useState<string>("");
  const [collectionsPage, setCollectionsPage] = useState<number>(0);
  const [collectionsList, setCollectionsList] = useState<NexusCollectionSearchItem[]>([]);
  const [collectionsTotal, setCollectionsTotal] = useState<number>(0);
  const [collectionsLoading, setCollectionsLoading] = useState<boolean>(false);

  // Account & QR state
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

  const scrollToTop = () => {
    if (scrollContainerRef.current) {
      scrollContainerRef.current.scrollTo({ top: 0, behavior: "smooth" });
    }
  };

  const runModSearch = async (
    game: DetectedGame,
    queryText: string,
    sortField: string,
    pageIndex: number = 0,
    shouldScrollTop: boolean = false
  ) => {
    setSearchLoading(true);
    setExpandedModId(null);
    setSearchPage(pageIndex);
    try {
      const res = await apiSearchNexusMods(
        game.nexus_domain,
        queryText,
        sortField,
        MODS_PAGE_SIZE,
        pageIndex * MODS_PAGE_SIZE
      );
      setSearchResults(res.items);
      setSearchTotal(res.total_count);
      if (shouldScrollTop) {
        scrollToTop();
      }
    } catch (err) {
      toaster.toast({
        title: "DeckMod: Search Error",
        body: formatError(err),
      });
    } finally {
      setSearchLoading(false);
    }
  };

  const runCollectionSearch = async (
    game: DetectedGame,
    queryText: string,
    pageIndex: number = 0,
    shouldScrollTop: boolean = false
  ) => {
    setCollectionsLoading(true);
    setCollectionsPage(pageIndex);
    try {
      const res = await apiSearchNexusCollections(
        game.nexus_domain,
        queryText,
        COLLECTIONS_PAGE_SIZE,
        pageIndex * COLLECTIONS_PAGE_SIZE
      );
      setCollectionsList(res.items);
      setCollectionsTotal(res.total_count);
      if (shouldScrollTop) {
        scrollToTop();
      }
    } catch (err) {
      toaster.toast({
        title: "DeckMod: Collections Error",
        body: formatError(err),
      });
    } finally {
      setCollectionsLoading(false);
    }
  };

  const reloadAll = async (preferredAppId?: number) => {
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
      const targetId = preferredAppId ?? selectedGame?.app_id;
      const active =
        detected.find((g) => g.app_id === targetId) ?? detected[0] ?? null;
      setSelectedGame(active);
      if (active) {
        const [q, m] = await Promise.all([
          apiGetDownloadQueue(active.app_id),
          apiGetMods(active.app_id),
        ]);
        setQueue(q);
        setMods(m);
        if (searchResults.length === 0 || preferredAppId !== undefined) {
          void runModSearch(active, searchQuery, sortBy, 0);
          if (preferredAppId !== undefined) {
            setCollectionsList([]);
            setCollectionsPage(0);
          }
        }
      }
    } catch (err) {
      setQrError(`Backend error: ${formatError(err)}`);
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

  const handleToggleModFiles = async (mod: NexusModSearchItem) => {
    if (!selectedGame) return;
    if (expandedModId === mod.mod_id) {
      setExpandedModId(null);
      return;
    }
    setExpandedModId(mod.mod_id);
    if (modFilesMap[mod.mod_id]) return;

    setLoadingFilesModId(mod.mod_id);
    try {
      const files = await apiGetNexusModFiles(selectedGame.nexus_domain, mod.mod_id);
      setModFilesMap((prev) => ({ ...prev, [mod.mod_id]: files }));
    } catch (err) {
      toaster.toast({
        title: "DeckMod: Could Not Load Files",
        body: formatError(err),
      });
    } finally {
      setLoadingFilesModId(null);
    }
  };

  const handleDownloadModFile = async (mod: NexusModSearchItem, file: NexusModFileItem) => {
    if (!selectedGame) return;
    try {
      const displayName =
        file.name && file.name.toLowerCase() !== mod.name.toLowerCase()
          ? `${mod.name} (${file.name})`
          : mod.name;
      const res = await apiEnqueueSingleMod(
        selectedGame.app_id,
        selectedGame.nexus_domain,
        mod.mod_id,
        file.file_id,
        displayName
      );
      await reloadAll(selectedGame.app_id);
      Navigation.NavigateToExternalWeb(res.web_download_url);
    } catch (err) {
      toaster.toast({
        title: "DeckMod: Queue Error",
        body: formatError(err),
      });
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

  const totalModPages = Math.max(1, Math.ceil(searchTotal / MODS_PAGE_SIZE));
  const hasPrevModPage = searchPage > 0;
  const hasNextModPage = (searchPage + 1) * MODS_PAGE_SIZE < searchTotal;
  const modStartIdx = searchTotal === 0 ? 0 : searchPage * MODS_PAGE_SIZE + 1;
  const modEndIdx = Math.min(searchTotal, searchPage * MODS_PAGE_SIZE + searchResults.length);

  const totalColPages = Math.max(1, Math.ceil(collectionsTotal / COLLECTIONS_PAGE_SIZE));
  const hasPrevColPage = collectionsPage > 0;
  const hasNextColPage = (collectionsPage + 1) * COLLECTIONS_PAGE_SIZE < collectionsTotal;

  return (
    <div
      ref={scrollContainerRef}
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

      {games.length > 0 && (
        <PanelSection>
          <PanelSectionRow>
            <DropdownItem
              label="Active Game"
              rgOptions={games.map((g) => ({
                label: `${g.name} [${g.storage_medium.toUpperCase()}${
                  g.profile_type === "auto" ? " • Auto" : ""
                }]`,
                data: g.app_id,
              }))}
              selectedOption={selectedGame?.app_id ?? games[0].app_id}
              onChange={(opt) => {
                const nextId = Number(opt.data);
                void reloadAll(nextId);
              }}
            />
          </PanelSectionRow>
        </PanelSection>
      )}

      <Tabs
        activeTab={activeTab}
        onShowTab={(tabId: string) => {
          setActiveTab(tabId);
          if (tabId === "queue" && selectedGame && collectionsList.length === 0) {
            void runCollectionSearch(selectedGame, collectionQuery);
          }
        }}
        tabs={[
          {
            id: "browse",
            title: "Browse & Search",
            content: (
              <PanelSection
                title={
                  selectedGame
                    ? `Nexus Mods Catalog — ${selectedGame.name}`
                    : "No Installed Moddable Game Detected"
                }
              >
                {!selectedGame ? (
                  <PanelSectionRow>
                    <div>
                      Install a supported Steam game on internal SSD or MicroSD, then tap
                      Rescan Games in the Account tab.
                    </div>
                  </PanelSectionRow>
                ) : (
                  <>
                    <PanelSectionRow>
                      <TextField
                        label="Search Mod Name or Mod ID (leave blank for Top Mods)"
                        value={searchQuery}
                        onChange={(e) => setSearchQuery(e.target.value)}
                      />
                    </PanelSectionRow>

                    <PanelSectionRow>
                      <DropdownItem
                        label="Sort By"
                        rgOptions={[
                          { label: "Most Endorsed", data: "endorsements" },
                          { label: "Most Downloaded", data: "downloads" },
                          { label: "Recently Updated", data: "updatedAt" },
                          { label: "Newest Releases", data: "createdAt" },
                        ]}
                        selectedOption={sortBy}
                        onChange={(opt) => {
                          const nextSort = String(opt.data);
                          setSortBy(nextSort);
                          void runModSearch(selectedGame, searchQuery, nextSort, 0);
                        }}
                      />
                    </PanelSectionRow>

                    <PanelSectionRow>
                      <ButtonItem
                        layout="below"
                        disabled={searchLoading}
                        onClick={() => {
                          void runModSearch(selectedGame, searchQuery, sortBy, 0);
                        }}
                      >
                        {searchLoading
                          ? "Searching Nexus Mods..."
                          : searchQuery.trim()
                          ? `Search "${searchQuery.trim()}"`
                          : "Show Top Mods"}
                      </ButtonItem>
                    </PanelSectionRow>

                    <PanelSectionRow>
                      <div style={{ fontSize: "12px", color: "#8f98a0" }}>
                        {searchLoading
                          ? "Loading catalog..."
                          : `Page ${searchPage + 1} of ${formatCompactCount(
                              totalModPages
                            )} • Showing ${modStartIdx}–${modEndIdx} of ${formatCompactCount(
                              searchTotal
                            )} mods`}
                      </div>
                    </PanelSectionRow>

                    {searchResults.map((mod) => {
                      const isExpanded = expandedModId === mod.mod_id;
                      const files = modFilesMap[mod.mod_id] ?? [];
                      const isLoadingFiles = loadingFilesModId === mod.mod_id;

                      return (
                        <PanelSectionRow key={mod.mod_id}>
                          <Field
                            childrenLayout="below"
                            childrenContainerWidth="max"
                            bottomSeparator="none"
                          >
                            <div
                              style={{
                                boxSizing: "border-box",
                                background: "#16202d",
                                borderRadius: "10px",
                                padding: "14px",
                                width: "100%",
                                border: isExpanded
                                  ? "1px solid #1a9fff"
                                  : "1px solid rgba(255, 255, 255, 0.06)",
                              }}
                            >
                              <Focusable
                                style={{
                                  display: "flex",
                                  justifyContent: "space-between",
                                  alignItems: "center",
                                  gap: "14px",
                                }}
                              >
                                <NexusThumbnail url={mod.thumbnail_url} alt={mod.name} />
                                <div style={{ flex: 1, minWidth: 0 }}>
                                  <div style={{ fontSize: "16px", fontWeight: 700, color: "#fff" }}>
                                    {mod.name}{" "}
                                    <span style={{ fontSize: "12px", color: "#66c0f4" }}>
                                      v{mod.version}
                                    </span>
                                  </div>
                                  <div
                                    style={{
                                      fontSize: "12px",
                                      color: "#8f98a0",
                                      margin: "3px 0 6px 0",
                                    }}
                                  >
                                    by {mod.author} &bull; {formatCompactCount(mod.endorsements)}{" "}
                                    endorsements &bull; {formatCompactCount(mod.downloads)} downloads
                                  </div>
                                  {mod.summary && (
                                    <div
                                      style={{
                                        fontSize: "13px",
                                        color: "#c7d5e0",
                                        lineHeight: 1.35,
                                      }}
                                    >
                                      {mod.summary}
                                    </div>
                                  )}
                                </div>

                                <div style={{ display: "flex", gap: "8px", flexShrink: 0 }}>
                                  <DialogButton
                                    style={{ width: "120px", minWidth: "120px" }}
                                    onClick={() =>
                                      Navigation.NavigateToExternalWeb(
                                        mod.web_url ||
                                          `https://www.nexusmods.com/${selectedGame.nexus_domain}/mods/${mod.mod_id}`
                                      )
                                    }
                                  >
                                    Web Page
                                  </DialogButton>
                                  <DialogButton
                                    style={{ width: "135px", minWidth: "135px" }}
                                    onClick={() => void handleToggleModFiles(mod)}
                                  >
                                    {isExpanded ? "Hide Files" : "Select File"}
                                  </DialogButton>
                                </div>
                              </Focusable>

                              {isExpanded && (
                                <div
                                  style={{
                                    marginTop: "12px",
                                    paddingTop: "10px",
                                    borderTop: "1px solid #2a475e",
                                  }}
                                >
                                  {isLoadingFiles ? (
                                    <div style={{ fontSize: "13px", color: "#66c0f4" }}>
                                      Fetching downloadable files from Nexus...
                                    </div>
                                  ) : files.length === 0 ? (
                                    <div style={{ fontSize: "13px", color: "#8f98a0" }}>
                                      No active files found for this mod.
                                    </div>
                                  ) : (
                                    files.slice(0, 6).map((f) => (
                                      <Focusable
                                        key={f.file_id}
                                        style={{
                                          boxSizing: "border-box",
                                          display: "flex",
                                          justifyContent: "space-between",
                                          alignItems: "center",
                                          gap: "12px",
                                          background: "#0e141b",
                                          borderRadius: "8px",
                                          padding: "10px 12px",
                                          marginBottom: "8px",
                                          width: "100%",
                                        }}
                                      >
                                        <div style={{ flex: 1, minWidth: 0 }}>
                                          <div style={{ fontSize: "14px", fontWeight: 600 }}>
                                            [{f.category_name}] {f.name} (v{f.version})
                                          </div>
                                          <div style={{ fontSize: "12px", color: "#8f98a0" }}>
                                            {formatFileSizeKb(f.size_kb)}
                                            {f.description ? ` • ${f.description.slice(0, 80)}` : ""}
                                          </div>
                                        </div>
                                        <DialogButton
                                          style={{
                                            width: "180px",
                                            minWidth: "180px",
                                            background: "#1a9fff",
                                            color: "#fff",
                                          }}
                                          onClick={() => void handleDownloadModFile(mod, f)}
                                        >
                                          Slow Download
                                        </DialogButton>
                                      </Focusable>
                                    ))
                                  )}
                                </div>
                              )}
                            </div>
                          </Field>
                        </PanelSectionRow>
                      );
                    })}

                    {searchTotal > MODS_PAGE_SIZE && (
                      <PanelSectionRow>
                        <Field
                          childrenLayout="below"
                          childrenContainerWidth="max"
                          bottomSeparator="none"
                        >
                          <Focusable
                            style={{
                              boxSizing: "border-box",
                              display: "flex",
                              justifyContent: "space-between",
                              alignItems: "center",
                              gap: "14px",
                              background: "#16202d",
                              borderRadius: "10px",
                              padding: "12px 14px",
                              width: "100%",
                              border: "1px solid rgba(255, 255, 255, 0.08)",
                            }}
                          >
                            <DialogButton
                              style={{ width: "170px", minWidth: "170px" }}
                              disabled={!hasPrevModPage || searchLoading}
                              onClick={() =>
                                void runModSearch(
                                  selectedGame,
                                  searchQuery,
                                  sortBy,
                                  searchPage - 1,
                                  true
                                )
                              }
                            >
                              &larr; Previous Page
                            </DialogButton>

                            <div
                              style={{
                                fontSize: "13px",
                                fontWeight: 700,
                                color: "#dce4ec",
                                textAlign: "center",
                              }}
                            >
                              Page {searchPage + 1} of {formatCompactCount(totalModPages)}
                            </div>

                            <DialogButton
                              style={{ width: "170px", minWidth: "170px" }}
                              disabled={!hasNextModPage || searchLoading}
                              onClick={() =>
                                void runModSearch(
                                  selectedGame,
                                  searchQuery,
                                  sortBy,
                                  searchPage + 1,
                                  true
                                )
                              }
                            >
                              Next Page &rarr;
                            </DialogButton>
                          </Focusable>
                        </Field>
                      </PanelSectionRow>
                    )}
                  </>
                )}
              </PanelSection>
            ),
          },
          {
            id: "queue",
            title: `Queue & Collections (${queue.length})`,
            content: (
              <>
                <PanelSection title="Free-Account Guided Download Queue">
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

                {selectedGame && (
                  <PanelSection title={`Browse Collections — ${selectedGame.name}`}>
                    <PanelSectionRow>
                      <TextField
                        label="Search Collections by Name (or leave blank for Top Collections)"
                        value={collectionQuery}
                        onChange={(e) => setCollectionQuery(e.target.value)}
                      />
                    </PanelSectionRow>
                    <PanelSectionRow>
                      <ButtonItem
                        layout="below"
                        disabled={collectionsLoading}
                        onClick={() => void runCollectionSearch(selectedGame, collectionQuery, 0)}
                      >
                        {collectionsLoading ? "Loading Collections..." : "Search Collections"}
                      </ButtonItem>
                    </PanelSectionRow>

                    {collectionsList.map((col) => (
                      <PanelSectionRow key={col.slug}>
                        <Field
                          childrenLayout="below"
                          childrenContainerWidth="max"
                          bottomSeparator="none"
                        >
                          <Focusable
                            style={{
                              boxSizing: "border-box",
                              display: "flex",
                              justifyContent: "space-between",
                              alignItems: "center",
                              gap: "14px",
                              background: "#16202d",
                              borderRadius: "10px",
                              padding: "14px",
                              width: "100%",
                              border: "1px solid rgba(255, 255, 255, 0.06)",
                            }}
                          >
                            <NexusThumbnail
                              url={col.thumbnail_url}
                              alt={col.name}
                              width={112}
                              height={76}
                            />
                            <div style={{ flex: 1, minWidth: 0 }}>
                              <div style={{ fontSize: "15px", fontWeight: 700 }}>{col.name}</div>
                              <div style={{ fontSize: "12px", color: "#8f98a0", margin: "2px 0 4px 0" }}>
                                by {col.author} &bull; {formatCompactCount(col.endorsements)}{" "}
                                endorsements &bull; slug: {col.slug}
                              </div>
                              {col.summary && (
                                <div style={{ fontSize: "12px", color: "#c7d5e0" }}>
                                  {col.summary.slice(0, 140)}
                                </div>
                              )}
                            </div>
                            <div style={{ display: "flex", gap: "8px", flexShrink: 0 }}>
                              <DialogButton
                                style={{ width: "120px", minWidth: "120px" }}
                                onClick={() =>
                                  Navigation.NavigateToExternalWeb(
                                    col.web_url ||
                                      `https://www.nexusmods.com/games/${selectedGame.nexus_domain}/collections/${col.slug}`
                                  )
                                }
                              >
                                Web Page
                              </DialogButton>
                              <DialogButton
                                style={{ width: "160px", minWidth: "160px" }}
                                onClick={() => {
                                  void apiEnqueueCollection(
                                    selectedGame.app_id,
                                    selectedGame.nexus_domain,
                                    col.slug
                                  )
                                    .then((res) => {
                                      toaster.toast({
                                        title: "DeckMod: Collection Queued",
                                        body: `${res.queued_count} mod(s) added to pausable queue.`,
                                      });
                                      return reloadAll(selectedGame.app_id);
                                    })
                                    .catch((err) => {
                                      toaster.toast({
                                        title: "DeckMod: Collection Error",
                                        body: formatError(err),
                                      });
                                    });
                                }}
                              >
                                Queue Collection
                              </DialogButton>
                            </div>
                          </Focusable>
                        </Field>
                      </PanelSectionRow>
                    ))}

                    {collectionsTotal > COLLECTIONS_PAGE_SIZE && (
                      <PanelSectionRow>
                        <Field
                          childrenLayout="below"
                          childrenContainerWidth="max"
                          bottomSeparator="none"
                        >
                          <Focusable
                            style={{
                              boxSizing: "border-box",
                              display: "flex",
                              justifyContent: "space-between",
                              alignItems: "center",
                              gap: "14px",
                              background: "#16202d",
                              borderRadius: "10px",
                              padding: "12px 14px",
                              width: "100%",
                              border: "1px solid rgba(255, 255, 255, 0.08)",
                            }}
                          >
                            <DialogButton
                              style={{ width: "170px", minWidth: "170px" }}
                              disabled={!hasPrevColPage || collectionsLoading}
                              onClick={() =>
                                void runCollectionSearch(
                                  selectedGame,
                                  collectionQuery,
                                  collectionsPage - 1,
                                  true
                                )
                              }
                            >
                              &larr; Previous Page
                            </DialogButton>

                            <div
                              style={{
                                fontSize: "13px",
                                fontWeight: 700,
                                color: "#dce4ec",
                                textAlign: "center",
                              }}
                            >
                              Page {collectionsPage + 1} of {formatCompactCount(totalColPages)}
                            </div>

                            <DialogButton
                              style={{ width: "170px", minWidth: "170px" }}
                              disabled={!hasNextColPage || collectionsLoading}
                              onClick={() =>
                                void runCollectionSearch(
                                  selectedGame,
                                  collectionQuery,
                                  collectionsPage + 1,
                                  true
                                )
                              }
                            >
                              Next Page &rarr;
                            </DialogButton>
                          </Focusable>
                        </Field>
                      </PanelSectionRow>
                    )}

                    <PanelSectionRow>
                      <TextField
                        label={`Or Enter Collection Slug Directly (${selectedGame.nexus_domain})`}
                        value={collectionSlug}
                        onChange={(e) => setCollectionSlug(e.target.value)}
                      />
                    </PanelSectionRow>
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
                              return reloadAll(selectedGame.app_id);
                            })
                            .catch((err) => {
                              toaster.toast({
                                title: "DeckMod: Collection Error",
                                body: formatError(err),
                              });
                            });
                        }}
                      >
                        Load Collection by Slug
                      </ButtonItem>
                    </PanelSectionRow>
                  </PanelSection>
                )}
              </>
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
            title: "Account & Games",
            content: (
              <PanelSection title={`Nexus Mods Status: ${userLabel}`}>
                {qrError && (
                  <PanelSectionRow>
                    <Field
                      childrenLayout="below"
                      childrenContainerWidth="max"
                      bottomSeparator="none"
                    >
                      <div
                        style={{
                          boxSizing: "border-box",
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
                    </Field>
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
                    <Field
                      childrenLayout="below"
                      childrenContainerWidth="max"
                      bottomSeparator="none"
                    >
                      <div
                        style={{
                          boxSizing: "border-box",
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
                        viewBox={`0 0 ${qrSession.qr_viewbox_size || 37} ${
                          qrSession.qr_viewbox_size || 37
                        }`}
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
                          1. Connect your phone to the same Wi-Fi ({qrSession.lan_ip})
                          <br />
                          2. Point your camera at the QR Code
                          <br />
                          3. Tap Open Nexus, copy your Personal API Key, and submit!
                        </div>
                        <div
                          style={{
                            fontSize: "11px",
                            color: "#8f98a0",
                            marginBottom: "10px",
                            wordBreak: "break-all",
                          }}
                        >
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
                    </Field>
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
                  <ButtonItem layout="below" onClick={() => void reloadAll()}>
                    Rescan Installed SteamOS Games
                  </ButtonItem>
                </PanelSectionRow>

                <PanelSectionRow>
                  <div>
                    Detected games on SteamOS ({games.length}):{" "}
                    {games.map((g) => `${g.name} [${g.storage_medium}]`).join(", ") ||
                      "No moddable Steam games detected yet"}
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
