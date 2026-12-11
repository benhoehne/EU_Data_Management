import { mount } from "svelte";
import "./styles/tokens.css";
import "./styles/app.css";
import App from "./App.svelte";

async function boot() {
  // Dev/Playwright only: no Tauri runtime in a plain browser, so install the synthetic mock backend.
  // `import.meta.env.DEV` is false in the production build, so the mock (and its data) is not bundled.
  if (import.meta.env.DEV && !("__TAURI_INTERNALS__" in window)) {
    const { installMockBackend } = await import("./mock/backend");
    const p = new URLSearchParams(location.search);
    installMockBackend({
      peekSeq: p.has("mockPeek") ? Number(p.get("mockPeek")) : undefined,
      proposals: p.has("mockRows") ? Number(p.get("mockRows")) : undefined,
      offline: p.has("mockOffline"),
      settings: {
        ...(p.get("mockRoot") === "none" ? { shared_root: null } : {}),
        ...(p.has("mockUser") ? { user: p.get("mockUser")! } : {}),
        ...(p.has("mockLang") ? { language: p.get("mockLang")! } : {}),
      },
    });
  }
  mount(App, { target: document.getElementById("app")! });
}
void boot();
