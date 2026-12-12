<script lang="ts">
  import { onMount } from "svelte";
  import AboutWindow from "./components/AboutWindow.svelte";
  import AddChoiceSheet from "./components/AddChoiceSheet.svelte";
  import AddFieldSheet from "./components/AddFieldSheet.svelte";
  import CollectionView from "./components/CollectionView.svelte";
  import ExportSheet from "./components/ExportSheet.svelte";
  import Inspector from "./components/Inspector.svelte";
  import MatchWithSheet from "./components/MatchWithSheet.svelte";
  import PendingSheet from "./components/PendingSheet.svelte";
  import PiSheet from "./components/PiSheet.svelte";
  import TeamSheet from "./components/TeamSheet.svelte";
  import SettingsWindow from "./components/SettingsWindow.svelte";
  import Sidebar from "./components/Sidebar.svelte";
  import UpdateNotice from "./components/UpdateNotice.svelte";
  import StatusLine from "./components/StatusLine.svelte";
  import Toolbar from "./components/Toolbar.svelte";
  import { app } from "./lib/app-state.svelte";
  import { installCommands } from "./lib/commands";
  import { ui, watchLayout } from "./lib/ui.svelte";

  // One bundle, three windows: the Tauri backend opens Settings and About with `?window=...`.
  const kind = new URLSearchParams(location.search).get("window") ?? "main";

  onMount(() => {
    if (kind !== "main") return;
    void app.start();
    const stopLayout = watchLayout();
    const stopCommands = installCommands();
    const stopPolling = app.startPolling();
    let stopBackend: (() => void) | undefined;
    app.listenBackend().then((off) => (stopBackend = off));
    return () => {
      stopLayout();
      stopCommands();
      stopPolling();
      stopBackend?.();
    };
  });
</script>

{#if kind === "settings"}
  <SettingsWindow />
{:else if kind === "about"}
  <AboutWindow />
{:else}
  <div class="frame" class:inspector-open={ui.inspectorOpen} class:resizing={ui.resizingInspector} style:--inspector-w="{ui.inspectorRem}rem">
    <Sidebar />
    <div class="content">
      <Toolbar />
      <UpdateNotice />
      <main><CollectionView /></main>
      <StatusLine />
    </div>
    <Inspector />
  </div>
  <ExportSheet />
  <PendingSheet />
  <AddFieldSheet />
  <AddChoiceSheet />
  <PiSheet />
  <TeamSheet />
  <MatchWithSheet />
{/if}
