import { callable } from "@decky/api";

export interface DetectedGame {
  app_id: number;
  nexus_domain: string;
  name: string;
  install_path: string;
  mod_target_path: string;
  compatdata_path: string | null;
  staging_path: string;
  storage_medium: "ssd" | "microsd";
  vanilla_mode: boolean;
  profile_type?: "verified" | "auto";
}

export interface InstalledMod {
  id: number;
  app_id: number;
  name: string;
  version: string;
  priority: number;
  enabled: number;
  archive_deleted: number;
}

export interface QueueItem {
  id: number;
  app_id: number;
  nexus_domain: string;
  collection_slug: string | null;
  mod_id: number;
  file_id: number;
  mod_name: string;
  web_download_url: string;
  status: "awaiting_user_click" | "downloading" | "installed" | "failed";
  error_message: string | null;
}

export interface DeployResult {
  deployed_files?: number;
  vanilla_mode: boolean;
  recommended_launch_options: string;
}

export interface QrPairingSession {
  url: string;
  pin: string;
  qr_svg_data_uri: string;
  qr_svg_path: string;
  qr_viewbox_size: number;
  expires_in_seconds: number;
  lan_ip: string;
  port: number;
}

export interface FomodOption {
  name: string;
  description: string;
  image_path: string | null;
  type_name: "Required" | "Recommended" | "Optional" | "NotUsable" | string;
}

export interface FomodGroup {
  name: string;
  group_type:
    | "SelectExactlyOne"
    | "SelectAtMostOne"
    | "SelectAny"
    | "SelectAll"
    | "SelectAtLeastOne"
    | string;
  options: FomodOption[];
}

export interface FomodStep {
  name: string;
  groups: FomodGroup[];
}

export interface PendingFomodSession {
  session_id: string;
  app_id: number;
  mod_id: number;
  file_id: number;
  mod_name: string;
  config: {
    module_name: string;
    steps: FomodStep[];
  };
}

export interface LootSortResult {
  supported: boolean;
  sorted_plugins: string[];
  missing_masters: Record<string, string[]>;
  engine?: string;
  plugins_txt_path?: string | null;
}

export interface NexusModSearchItem {
  mod_id: number;
  name: string;
  summary: string;
  version: string;
  author: string;
  downloads: number;
  endorsements: number;
  thumbnail_url: string | null;
  web_url?: string;
}

export interface NexusModRequirement {
  mod_id: number;
  name: string;
  notes: string;
  is_external: boolean;
}

export interface NexusModDetails extends NexusModSearchItem {
  description_text: string;
  picture_url: string | null;
  web_url: string;
  requirements: NexusModRequirement[];
}

export interface NexusModSearchResult {
  total_count: number;
  items: NexusModSearchItem[];
}

export interface NexusCollectionSearchResult {
  total_count: number;
  items: NexusCollectionSearchItem[];
}

export interface NexusModFileItem {
  file_id: number;
  name: string;
  version: string;
  category_name: string;
  is_primary: boolean;
  size_kb: number;
  description: string;
  web_download_url: string;
}

export interface NexusCollectionSearchItem {
  slug: string;
  name: string;
  summary: string;
  endorsements: number;
  total_downloads: number;
  author: string;
  thumbnail_url?: string | null;
  web_url?: string;
}

export const FULLSCREEN_ROUTE = "/deckmod-manager";

export const apiStartQrPairing = callable<[], QrPairingSession>("start_qr_pairing");
export const apiStopQrPairing = callable<[], { stopped: boolean }>("stop_qr_pairing");

export const apiGetPendingFomods = callable<[], PendingFomodSession[]>("get_pending_fomods");
export const apiGetFomodImageDataUri = callable<
  [session_id: string, image_rel_path: string],
  string | null
>("get_fomod_image_data_uri");
export const apiCompleteFomodInstall = callable<
  [session_id: string, selected_options: Record<string, Record<string, string[]>>],
  { copied_files: number; deploy: DeployResult }
>("complete_fomod_install");
export const apiCancelFomodInstall = callable<
  [session_id: string],
  { cancelled: boolean }
>("cancel_fomod_install");
export const apiSortLoadOrder = callable<[app_id: number], LootSortResult>("sort_load_order");

export const apiGetStatus = callable<
  [],
  {
    has_api_key: boolean;
    user_name: string;
    is_premium: boolean;
    economy_delete_archives: boolean;
  }
>("get_status");

export const apiSaveNexusApiKey = callable<
  [api_key: string],
  { user_id: number; name: string; is_premium: boolean }
>("save_nexus_api_key");

export const apiScanGames = callable<[], DetectedGame[]>("scan_games");

export const apiGetMods = callable<[app_id: number], InstalledMod[]>("get_mods");

export const apiToggleMod = callable<
  [app_id: number, mod_id: number, enabled: boolean],
  DeployResult
>("toggle_mod");

export const apiUpdateModPriority = callable<
  [app_id: number, ordered_mod_ids: number[]],
  DeployResult
>("update_mod_priority");

export const apiSetVanillaOnlineMode = callable<
  [app_id: number, vanilla_enabled: boolean, current_launch_options: string],
  DeployResult
>("set_vanilla_online_mode");

export const apiEnqueueCollection = callable<
  [app_id: number, domain_name: string, collection_slug: string],
  { queued_count: number; collection_slug: string }
>("enqueue_collection");

export const apiEnqueueSingleMod = callable<
  [app_id: number, domain_name: string, mod_id: number, file_id: number, mod_name: string],
  { queue_id: number; web_download_url: string }
>("enqueue_single_mod");

export const apiSearchNexusMods = callable<
  [domain_name: string, query_text?: string, sort_by?: string, count?: number, offset?: number],
  NexusModSearchResult
>("search_nexus_mods");

export const apiGetNexusModDetails = callable<
  [domain_name: string, mod_id: number],
  NexusModDetails | null
>("get_nexus_mod_details");

export const apiGetNexusModFiles = callable<
  [domain_name: string, mod_id: number],
  NexusModFileItem[]
>("get_nexus_mod_files");

export const apiSearchNexusCollections = callable<
  [domain_name: string, query_text?: string, count?: number, offset?: number],
  NexusCollectionSearchResult
>("search_nexus_collections");

export const apiGetNexusThumbnailDataUri = callable<
  [image_url: string],
  string | null
>("get_nexus_thumbnail_data_uri");

export const apiGetDownloadQueue = callable<
  [app_id?: number],
  QueueItem[]
>("get_download_queue");

/**
 * Applies WINEDLLOVERRIDES or clears launch options directly via SteamClient
 * in real time (without restarting Steam in Gaming Mode).
 */
export function applySteamLaunchOptions(appId: number, launchOptions: string): void {
  const steamClient = (window as unknown as {
    SteamClient?: {
      Apps?: { SetAppLaunchOptions?: (id: number, opts: string) => void };
    };
  }).SteamClient;

  if (steamClient?.Apps?.SetAppLaunchOptions) {
    steamClient.Apps.SetAppLaunchOptions(appId, launchOptions);
  }
}
