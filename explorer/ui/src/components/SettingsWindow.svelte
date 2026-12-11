<script lang="ts">
  // HIG settings.md > Desktop (macOS): a separate window (opened with Cmd/Ctrl+, or the menu), changes
  // apply at once (no Save button), title "<App> Settings" because there is a single pane. Holds
  // everything of the former Setup view: shared folder, name, CSV options, snapshot, update check.
  import { onMount } from "svelte";
  import { api, errorText } from "../lib/api";
  import { app } from "../lib/app-state.svelte";
  import { brussels } from "../lib/format";
  import type { SnapshotInfo, StatusMessage, UpdateOffer } from "../lib/types";
  import Status from "./Status.svelte";

  const SOURCE_NAMES: Record<string, string> = {
    github: "GitHub Releases",
    "shared-folder": "the shared folder",
  };

  let user = $state("");
  let folderStatus = $state<StatusMessage | null>(null);
  let canCreate = $state(false);
  let csvStatus = $state<StatusMessage | null>(null);
  let changesetStatus = $state<StatusMessage | null>(null);
  let updateStatus = $state<StatusMessage | null>(null);
  let installing = $state(false);
  let offer = $state<UpdateOffer | null>(null);
  let info = $state<SnapshotInfo | null>(null);
  let separator = $state(";");
  let decimal = $state(",");

  $effect(() => {
    if (app.settings) {
      user = app.settings.user;
      separator = app.settings.csv_separator;
      decimal = app.settings.csv_decimal;
    }
  });

  async function describeFolder(path: string) {
    const check = await api.checkFolder(path);
    canCreate = false;
    if (!check.exists) folderStatus = { kind: "error", text: "this folder does not exist." };
    else if (check.has_manifest) folderStatus = { kind: "ok", text: "EU-Data-Explorer found with a manifest." };
    else if (check.has_subfolder)
      folderStatus = { kind: "warning", text: "EU-Data-Explorer exists but has no manifest yet." };
    else {
      folderStatus = { kind: "warning", text: "no EU-Data-Explorer folder here." };
      canCreate = true;
    }
  }

  async function save(path: string | null) {
    app.settings = await api.saveSettings(path, user);
  }

  async function pick() {
    try {
      const path = await api.pickFolder();
      if (!path) return;
      await save(path);
      await describeFolder(path);
    } catch (e) {
      folderStatus = { kind: "error", text: errorText(e) };
    }
  }

  async function saveUser() {
    try {
      await save(app.settings?.shared_root ?? null);
    } catch (e) {
      folderStatus = { kind: "error", text: errorText(e) };
    }
  }

  async function create() {
    const root = app.settings?.shared_root;
    if (!root) return;
    try {
      await api.createSubfolder(root);
      await describeFolder(root);
    } catch (e) {
      folderStatus = { kind: "error", text: errorText(e) };
    }
  }

  async function saveCsv(changed: "separator" | "decimal") {
    // a decimal comma next to a comma separator would be ambiguous: choosing "," as separator selects the point
    if (changed === "separator" && separator === "," && decimal === ",") decimal = ".";
    try {
      app.settings = await api.saveCsvOptions(separator, decimal);
      csvStatus = { kind: "ok", text: "saved; applies to the next CSV export." };
    } catch (e) {
      csvStatus = { kind: "error", text: errorText(e) };
      if (app.settings) {
        separator = app.settings.csv_separator;
        decimal = app.settings.csv_decimal;
      }
    }
  }

  async function refreshInfo() {
    try {
      info = await api.snapshotInfo();
    } catch {
      info = null;
    }
  }

  async function reloadSnapshot() {
    await app.loadSnapshotOnly();
    await refreshInfo();
  }

  async function writeChangeset() {
    try {
      const written = await api.writeTestChangeset(info?.seq ?? 0);
      changesetStatus = { kind: "ok", text: `written ${written.path}` };
    } catch (e) {
      changesetStatus = { kind: "error", text: errorText(e) };
    }
  }

  async function checkForUpdate() {
    offer = null;
    updateStatus = { kind: "info", text: "checking for updates…" };
    try {
      const result = await api.checkUpdate();
      offer = result.offer;
      if (!offer) {
        updateStatus = { kind: "ok", text: "you are up to date." };
        return;
      }
      const from = SOURCE_NAMES[offer.source] ?? offer.source;
      let text = `version ${offer.version} is available from ${from} (signature verified).`;
      if (result.github_unreachable) {
        text += ` GitHub could not be reached, so the shared folder was used (${result.github_unreachable}).`;
      }
      updateStatus = { kind: result.github_unreachable ? "warning" : "ok", text };
    } catch (e) {
      updateStatus = { kind: "error", text: errorText(e) };
    }
  }

  async function saveAutoUpdate(event: Event) {
    const enabled = (event.currentTarget as HTMLInputElement).checked;
    try {
      app.settings = await api.saveAutoUpdateCheck(enabled);
    } catch (e) {
      updateStatus = { kind: "error", text: errorText(e) };
    }
  }

  async function install() {
    if (!offer || installing) return;
    installing = true;
    updateStatus = { kind: "info", text: "Downloading and installing the update…" };
    try {
      updateStatus = { kind: "ok", text: (await api.installUpdate(offer)).message };
      // On success the app restarts: keep the buttons disabled until it exits.
    } catch (e) {
      updateStatus = { kind: "error", text: errorText(e) };
      installing = false;
    }
  }

  onMount(() => {
    void (async () => {
      await app.init();
      await refreshInfo();
      const root = app.settings?.shared_root;
      if (root) await describeFolder(root).catch((e) => (folderStatus = { kind: "error", text: errorText(e) }));
      await checkForUpdate();
    })();
  });
</script>

<main class="settings">
  <h1>EU Data Explorer Settings</h1>

  <section aria-labelledby="h-folder">
    <h2 id="h-folder">Shared folder</h2>
    <p>Folder: <code>{app.settings?.shared_root ?? "not set"}</code></p>
    <div class="row">
      <button type="button" class="primary" onclick={pick}>Choose folder…</button>
      <label>
        Your name
        <input type="text" autocomplete="off" bind:value={user} onchange={saveUser} />
      </label>
    </div>
    <Status status={folderStatus} />
    {#if canCreate}
      <button type="button" class="primary" onclick={create}>Create the EU-Data-Explorer folder here</button>
    {/if}
  </section>

  <section aria-labelledby="h-csv">
    <h2 id="h-csv">CSV export</h2>
    <div class="row">
      <label>
        Field separator
        <select bind:value={separator} onchange={() => saveCsv("separator")}>
          <option value=";">Semicolon ( ; ) - German Excel</option>
          <option value=",">Comma ( , )</option>
          <option value={"\t"}>Tab</option>
          <option value="|">Bar ( | )</option>
        </select>
      </label>
      <label>
        Decimal separator
        <select bind:value={decimal} onchange={() => saveCsv("decimal")}>
          <option value="," disabled={separator === ","}>Comma ( , ) - 1234,5</option>
          <option value=".">Point ( . ) - 1234.5</option>
        </select>
      </label>
    </div>
    <p class="muted small">Excel (.xlsx) exports always contain real numbers and dates.</p>
    <Status status={csvStatus} />
  </section>

  <section aria-labelledby="h-snapshot">
    <h2 id="h-snapshot">Snapshot</h2>
    <div class="row"><button type="button" class="primary" onclick={reloadSnapshot}>Reload snapshot</button></div>
    <Status status={app.snapshotStatus} />
    {#if info}
      <dl>
        <dt>Sequence</dt><dd>{info.seq}</dd>
        <dt>Snapshot</dt><dd>{info.snapshot}</dd>
        <dt>Published</dt><dd>{brussels(info.published_at)} (Europe/Brussels)</dd>
        <dt>Opened from</dt><dd><code>{info.path}</code></dd>
      </dl>
    {:else}
      <p class="muted">No snapshot loaded in the main window yet.</p>
    {/if}
  </section>

  <section aria-labelledby="h-update">
    <h2 id="h-update">Update</h2>
    <p class="muted small">Version {app.settings?.app_version ?? ""}</p>
    <div class="row">
      <button type="button" class="primary" onclick={checkForUpdate} disabled={installing}>Check for update</button>
      {#if offer}<button type="button" class="primary" onclick={install} disabled={installing}>Install update</button>{/if}
    </div>
    <label class="check">
      <input type="checkbox" checked={app.settings?.auto_update_check ?? true} onchange={saveAutoUpdate} />
      Check for updates automatically
    </label>
    <Status status={updateStatus} />
  </section>

  <details class="advanced">
    <summary>Advanced</summary>
    <section aria-labelledby="h-changeset">
      <h2 id="h-changeset">Test changeset</h2>
      <p class="muted small">Writes one harmless test file into your inbox folder (installation check).</p>
      <div class="row"><button type="button" class="primary" onclick={writeChangeset}>Write test changeset</button></div>
      <Status status={changesetStatus} />
    </section>
    {#if app.settings}
      <p class="muted small paths">
        Settings: <code>{app.settings.config_dir}</code> · Cache: <code>{app.settings.cache_dir}</code>
      </p>
    {/if}
  </details>
</main>
