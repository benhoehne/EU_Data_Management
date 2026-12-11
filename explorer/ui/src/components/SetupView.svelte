<script lang="ts">
  // The P0 prototype functions (shared folder, snapshot, test changeset, update) in the new shell.
  import { api, errorText } from "../lib/api";
  import { app } from "../lib/app-state.svelte";
  import type { StatusMessage, UpdateOffer } from "../lib/types";
  import Status from "./Status.svelte";

  const SOURCE_NAMES: Record<string, string> = {
    github: "GitHub Releases",
    "shared-folder": "the shared folder",
  };

  let user = $state("");
  let folderStatus = $state<StatusMessage | null>(null);
  let canCreate = $state(false);
  let changesetStatus = $state<StatusMessage | null>(null);
  let updateStatus = $state<StatusMessage | null>(null);
  let offer = $state<UpdateOffer | null>(null);

  $effect(() => {
    if (app.settings) user = app.settings.user;
  });

  async function describeFolder(path: string) {
    const check = await api.checkFolder(path);
    canCreate = false;
    if (!check.exists) folderStatus = { kind: "error", text: "this folder does not exist." };
    else if (check.has_manifest)
      folderStatus = { kind: "ok", text: "EU-Data-Explorer found with a manifest." };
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

  async function writeChangeset() {
    try {
      const written = await api.writeTestChangeset(app.snapshot?.seq ?? 0);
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

  async function install() {
    if (!offer) return;
    try {
      const started = await api.installUpdate(offer);
      updateStatus = { kind: "ok", text: started.message };
    } catch (e) {
      updateStatus = { kind: "error", text: errorText(e) };
    }
  }

  // On start: describe the saved folder and look for an update (GitHub, needs no shared folder).
  $effect(() => {
    const root = app.settings?.shared_root;
    if (root) describeFolder(root).catch((e) => (folderStatus = { kind: "error", text: errorText(e) }));
  });
  if (!app.startupChecked) {
    app.startupChecked = true;
    void checkForUpdate();
  }
</script>

<div class="view setup">
  <h1>Setup</h1>
  <p class="muted">
    Prototype functions: test installation, shared-folder access and updates. No real data is shown.
  </p>

  <section aria-labelledby="h-folder">
    <h2 id="h-folder">Shared folder</h2>
    <p>Folder: <code>{app.settings?.shared_root ?? "not set"}</code></p>
    <div class="row">
      <button type="button" onclick={pick}>Choose folder…</button>
      <label>
        Your name
        <input type="text" autocomplete="off" bind:value={user} onchange={saveUser} />
      </label>
    </div>
    <Status status={folderStatus} />
    {#if canCreate}
      <button type="button" onclick={create}>Create the EU-Data-Explorer folder here</button>
    {/if}
  </section>

  <section aria-labelledby="h-snapshot">
    <h2 id="h-snapshot">Snapshot</h2>
    <div class="row"><button type="button" onclick={() => app.loadSnapshot()}>Load snapshot</button></div>
    <Status status={app.snapshotStatus} />
    {#if app.snapshot}
      <dl>
        <dt>Sequence</dt><dd>{app.snapshot.seq}</dd>
        <dt>Snapshot</dt><dd>{app.snapshot.snapshot}</dd>
        <dt>Published</dt><dd>{app.snapshot.published_at}</dd>
        <dt>Proposals</dt><dd>{app.snapshot.counts.proposals}</dd>
        <dt>Projects</dt><dd>{app.snapshot.counts.projects}</dd>
        <dt>Opened from</dt><dd><code>{app.snapshot.path}</code></dd>
      </dl>
    {/if}
  </section>

  <section aria-labelledby="h-changeset">
    <h2 id="h-changeset">Test changeset</h2>
    <div class="row"><button type="button" onclick={writeChangeset}>Write test changeset</button></div>
    <Status status={changesetStatus} />
  </section>

  <section aria-labelledby="h-update">
    <h2 id="h-update">Update</h2>
    <div class="row">
      <button type="button" onclick={checkForUpdate}>Check for update</button>
      {#if offer}<button type="button" onclick={install}>Install update</button>{/if}
    </div>
    <Status status={updateStatus} />
  </section>

  {#if app.settings}
    <p class="muted paths">
      Settings: <code>{app.settings.config_dir}</code> · Cache: <code>{app.settings.cache_dir}</code>
    </p>
  {/if}
</div>
