<script lang="ts">
  // HIG settings.md > Desktop (macOS): a separate window (opened with Cmd/Ctrl+, or the menu), changes
  // apply at once (no Save button), title "<App> Settings" because there is a single pane. Holds
  // everything of the former Setup view: shared folder, name, CSV options, snapshot, update check.
  import { onMount } from "svelte";
  import { api, errorText } from "../lib/api";
  import { app } from "../lib/app-state.svelte";
  import { brussels } from "../lib/format";
  import {
    isLanguagePref,
    LANGUAGE_PREFS,
    msg,
    NATIVE_NAMES,
    t,
    type Locale,
  } from "../lib/i18n/index.svelte";
  import { memberChoices, nameKey, teamsOfName } from "../lib/teams";
  import { teams } from "../lib/teams.svelte";
  import type { SnapshotInfo, StatusMessage, UpdateOffer } from "../lib/types";
  import Status from "./Status.svelte";

  const sourceName = (source: string) =>
    source === "github" ? t("settings.sourceGithub") : source === "shared-folder" ? t("settings.sourceFolder") : source;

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
  let language = $state("system");

  $effect(() => {
    if (app.settings) {
      user = app.settings.user;
      separator = app.settings.csv_separator;
      decimal = app.settings.csv_decimal;
      language = app.settings.language;
    }
  });

  async function describeFolder(path: string) {
    const check = await api.checkFolder(path);
    canCreate = false;
    if (!check.exists) folderStatus = msg("error", "settings.folderMissing");
    else if (check.has_manifest) folderStatus = msg("ok", "settings.folderOk");
    else if (check.has_subfolder)
      folderStatus = msg("warning", "settings.folderNoManifest");
    else {
      folderStatus = msg("warning", "settings.folderNone");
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

  // B9: the name is picked from the published member list; "Other…" keeps a free text for people in no team
  const OTHER = "__other__";
  let forceOther = $state(false);
  const choices = $derived(memberChoices(teams.all));
  const matched = $derived(choices.find((c) => nameKey(c.name) === nameKey(user)));
  const picked = $derived(forceOther || !matched ? OTHER : matched.name);
  const userTeams = $derived(teamsOfName(teams.all, user));

  async function pickName(value: string) {
    if (value === OTHER) {
      forceOther = true;
      return;
    }
    forceOther = false;
    user = value;
    await saveUser();
  }

  async function saveUser() {
    try {
      await save(app.settings?.shared_root ?? null);
      await teams.load();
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
      csvStatus = msg("ok", "settings.csvSaved");
    } catch (e) {
      csvStatus = { kind: "error", text: errorText(e) };
      if (app.settings) {
        separator = app.settings.csv_separator;
        decimal = app.settings.csv_decimal;
      }
    }
  }

  async function saveLanguage() {
    if (!isLanguagePref(language)) return;
    try {
      app.settings = await api.saveLanguage(language);
      app.applyLanguage();
    } catch (e) {
      folderStatus = { kind: "error", text: errorText(e) };
      if (app.settings) language = app.settings.language;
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
      changesetStatus = msg("ok", "settings.testWritten", { path: written.path });
    } catch (e) {
      changesetStatus = { kind: "error", text: errorText(e) };
    }
  }

  async function checkForUpdate() {
    offer = null;
    updateStatus = msg("info", "settings.checking");
    try {
      const result = await api.checkUpdate();
      offer = result.offer;
      if (!offer) {
        updateStatus = msg("ok", "settings.upToDate");
        return;
      }
      const params = { version: offer.version, source: sourceName(offer.source), reason: result.github_unreachable ?? "" };
      updateStatus = result.github_unreachable
        ? msg("warning", "settings.availableFallback", params)
        : msg("ok", "settings.available", params);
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
    updateStatus = msg("info", "settings.installing");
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
      await teams.load();
      const root = app.settings?.shared_root;
      if (root) await describeFolder(root).catch((e) => (folderStatus = { kind: "error", text: errorText(e) }));
      await checkForUpdate();
    })();
    let stop: (() => void) | undefined;
    app.listenSettings().then((off) => (stop = off));
    return () => stop?.();
  });
</script>

<main class="settings">
  <h1>{t("settings.title")}</h1>

  <section aria-labelledby="h-general">
    <h2 id="h-general">{t("settings.general")}</h2>
    <div class="row">
      <label>
        {t("settings.language")}
        <select bind:value={language} onchange={saveLanguage}>
          {#each LANGUAGE_PREFS as pref (pref)}
            <option value={pref}>{pref === "system" ? t("settings.languageSystem") : NATIVE_NAMES[pref as Locale]}</option>
          {/each}
        </select>
      </label>
    </div>
    <p class="muted small">{t("settings.languageHint")}</p>
  </section>

  <section aria-labelledby="h-folder">
    <h2 id="h-folder">{t("settings.folder")}</h2>
    <p>{t("settings.folderLabel")} <code>{app.settings?.shared_root ?? t("settings.notSet")}</code></p>
    <div class="row">
      <button type="button" class="primary" onclick={pick}>{t("settings.choose")}</button>
      {#if choices.length}
        <label>
          {t("settings.yourName")}
          <select value={picked} onchange={(e) => pickName(e.currentTarget.value)} aria-describedby="name-hint">
            {#each choices as c (c.name)}
              <option value={c.name}>{t("settings.nameMember", { name: c.name, teams: c.teams.map((x) => x.label).join(", ") })}</option>
            {/each}
            <option value={OTHER}>{t("settings.nameOther")}</option>
          </select>
        </label>
        {#if picked === OTHER}
          <label>
            {t("settings.nameOtherLabel")}
            <input type="text" autocomplete="off" bind:value={user} onchange={saveUser} aria-describedby="name-hint" />
          </label>
        {/if}
      {:else}
        <label>
          {t("settings.yourName")}
          <input type="text" autocomplete="off" bind:value={user} onchange={saveUser} aria-describedby="name-hint" />
        </label>
      {/if}
    </div>
    <p id="name-hint" class="muted small">{t("settings.nameHint")}</p>
    {#if teams.all.length}
      <p class="small" role="status">
        {userTeams.length ? t("settings.nameTeams", { teams: userTeams.map((x) => x.label).join(", ") }) : t("settings.nameNoTeam")}
      </p>
    {/if}
    <Status status={folderStatus} />
    {#if canCreate}
      <button type="button" class="primary" onclick={create}>{t("settings.create")}</button>
    {/if}
  </section>

  <section aria-labelledby="h-csv">
    <h2 id="h-csv">{t("settings.csv")}</h2>
    <div class="row">
      <label>
        {t("settings.separator")}
        <select bind:value={separator} onchange={() => saveCsv("separator")}>
          <option value=";">{t("settings.sepSemicolon")}</option>
          <option value=",">{t("settings.sepComma")}</option>
          <option value={"\t"}>{t("settings.sepTab")}</option>
          <option value="|">{t("settings.sepBar")}</option>
        </select>
      </label>
      <label>
        {t("settings.decimal")}
        <select bind:value={decimal} onchange={() => saveCsv("decimal")}>
          <option value="," disabled={separator === ","}>{t("settings.decComma")}</option>
          <option value=".">{t("settings.decPoint")}</option>
        </select>
      </label>
    </div>
    <p class="muted small">{t("settings.xlsxNote")}</p>
    <Status status={csvStatus} />
  </section>

  <section aria-labelledby="h-snapshot">
    <h2 id="h-snapshot">{t("settings.snapshot")}</h2>
    <div class="row"><button type="button" class="primary" onclick={reloadSnapshot}>{t("settings.reload")}</button></div>
    <Status status={app.snapshotStatus} />
    {#if info}
      <dl>
        <dt>{t("settings.sequence")}</dt><dd>{info.seq}</dd>
        <dt>{t("settings.snapshotName")}</dt><dd>{info.snapshot}</dd>
        <dt>{t("settings.published")}</dt><dd>{t("settings.publishedValue", { when: brussels(info.published_at) })}</dd>
        <dt>{t("settings.openedFrom")}</dt><dd><code>{info.path}</code></dd>
      </dl>
    {:else}
      <p class="muted">{t("settings.noSnapshot")}</p>
    {/if}
  </section>

  <section aria-labelledby="h-update">
    <h2 id="h-update">{t("settings.update")}</h2>
    <p class="muted small">{t("common.version", { version: app.settings?.app_version ?? "" })}</p>
    <div class="row">
      <button type="button" class="primary" onclick={checkForUpdate} disabled={installing}>{t("settings.check")}</button>
      {#if offer}<button type="button" class="primary" onclick={install} disabled={installing}>{t("settings.install")}</button>{/if}
    </div>
    <label class="check">
      <input type="checkbox" checked={app.settings?.auto_update_check ?? true} onchange={saveAutoUpdate} />
      {t("settings.autoUpdate")}
    </label>
    <Status status={updateStatus} />
  </section>

  <details class="advanced">
    <summary>{t("settings.advanced")}</summary>
    <section aria-labelledby="h-changeset">
      <h2 id="h-changeset">{t("settings.testChangeset")}</h2>
      <p class="muted small">{t("settings.testHint")}</p>
      <div class="row"><button type="button" class="primary" onclick={writeChangeset}>{t("settings.testWrite")}</button></div>
      <Status status={changesetStatus} />
    </section>
    {#if app.settings}
      <p class="muted small paths">
        {t("settings.paths", { config: app.settings.config_dir, cache: app.settings.cache_dir })}
      </p>
    {/if}
  </details>
</main>
