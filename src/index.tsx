import { definePlugin, routerHook, toaster, addEventListener, removeEventListener } from "@decky/api";
import { staticClasses } from "@decky/ui";
import { FaBoxOpen } from "react-icons/fa";
import { FULLSCREEN_ROUTE } from "./api";
import { QuickAccessPanel } from "./components/QuickAccessPanel";
import { FullscreenManager } from "./pages/FullscreenManager";

export default definePlugin(() => {
  routerHook.addRoute(FULLSCREEN_ROUTE, FullscreenManager, {
    exact: true,
  });

  const onNxmCaptured = (payload: { domain: string; mod_id: number; file_id: number }) => {
    toaster.toast({
      title: "DeckMod: Download Iniciado!",
      body: `Link nxm:// capturado (${payload.domain} #${payload.mod_id}). Extraindo em segundo plano...`,
    });
  };

  const onAuthCompleted = (user: { name: string; is_premium: boolean }) => {
    toaster.toast({
      title: "DeckMod: Conta Nexus Conectada!",
      body: `Autenticado via celular como ${user.name} (${user.is_premium ? "Premium" : "Conta Gratuita"}).`,
    });
  };

  addEventListener("nxm_captured", onNxmCaptured);
  addEventListener("auth_completed", onAuthCompleted);

  return {
    name: "DeckMod",
    titleView: <div className={staticClasses.Title}>DeckMod</div>,
    content: <QuickAccessPanel />,
    icon: <FaBoxOpen />,
    onDismount() {
      routerHook.removeRoute(FULLSCREEN_ROUTE);
      removeEventListener("nxm_captured", onNxmCaptured);
      removeEventListener("auth_completed", onAuthCompleted);
    },
  };
});
