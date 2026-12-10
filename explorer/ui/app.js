// Prototype P0 UI: plain JavaScript on purpose (no Node/Vite needed for the prototype).
// The Svelte + TypeScript frontend (decision D3b) starts with step B1.
"use strict";

const { invoke } = window.__TAURI__.core;
const $ = (id) => document.getElementById(id);
let current = { seq: 0 };
let offer = null;

function say(id, kind, text) {
  // The prefix word keeps status readable without colour (accessibility rule of the plan).
  $(id).textContent = text ? `${kind}: ${text}` : "";
}

function showSettings(s) {
  $("folder").textContent = s.shared_root || "not set";
  $("user").value = s.user;
  $("version").textContent = `Version ${s.app_version}`;
  $("config-dir").textContent = s.config_dir;
  $("cache-dir").textContent = s.cache_dir;
}

async function describeFolder(path) {
  const check = await invoke("check_folder", { path });
  $("create-offer").hidden = true;
  if (!check.exists) return say("folder-status", "Error", "this folder does not exist.");
  if (check.has_manifest) return say("folder-status", "OK", "EU-Data-Explorer found with a manifest.");
  if (check.has_subfolder) return say("folder-status", "Warning", "EU-Data-Explorer exists but has no manifest yet.");
  say("folder-status", "Warning", "no EU-Data-Explorer folder here.");
  $("create-offer").hidden = false;
}

async function save(path) {
  const s = await invoke("save_settings", { sharedRoot: path, userName: $("user").value });
  showSettings(s);
  return s;
}

$("pick").addEventListener("click", async () => {
  const path = await invoke("pick_folder");
  if (!path) return;
  await save(path);
  await describeFolder(path);
});

$("user").addEventListener("change", async () => {
  const s = await invoke("get_settings");
  await save(s.shared_root);
});

$("create").addEventListener("click", async () => {
  const s = await invoke("get_settings");
  try {
    await invoke("create_subfolder", { path: s.shared_root });
    await describeFolder(s.shared_root);
  } catch (e) {
    say("folder-status", "Error", String(e));
  }
});

function renderSnapshot(snap) {
  const rows = [
    ["Sequence", snap.seq],
    ["Snapshot", snap.snapshot],
    ["Published", snap.published_at],
    ["Proposals", snap.counts.proposals],
    ["Projects", snap.counts.projects],
    ["Opened from", snap.path],
  ];
  const dl = $("snapshot");
  dl.replaceChildren();
  for (const [k, v] of rows) {
    const dt = document.createElement("dt");
    const dd = document.createElement("dd");
    dt.textContent = k;
    dd.textContent = String(v);
    dl.append(dt, dd);
  }
  dl.hidden = false;
}

$("load").addEventListener("click", async () => {
  $("snapshot").hidden = true;
  try {
    const snap = await invoke("load_snapshot");
    current = snap;
    renderSnapshot(snap);
    if (snap.source.kind === "cached") {
      say("snapshot-status", "Warning", `showing the last good local copy - ${snap.source.reason}`);
    } else {
      say("snapshot-status", "OK", "signature and checksum verified; local copy opened read-only.");
    }
  } catch (e) {
    say("snapshot-status", "Error", String(e));
  }
});

$("write").addEventListener("click", async () => {
  try {
    const written = await invoke("write_test_changeset", { baseSnapshotSeq: current.seq || 0 });
    say("changeset-status", "OK", `written ${written.path}`);
  } catch (e) {
    say("changeset-status", "Error", String(e));
  }
});

const SOURCE_NAMES = { github: "GitHub Releases", "shared-folder": "the shared folder" };

async function checkForUpdate() {
  $("install").hidden = true;
  say("update-status", "Info", "checking for updates…");
  try {
    const result = await invoke("check_update");
    offer = result.offer;
    if (!offer) return say("update-status", "OK", "you are up to date.");
    const from = SOURCE_NAMES[offer.source] || offer.source;
    let text = `version ${offer.version} is available from ${from} (signature verified).`;
    if (result.github_unreachable) {
      text += ` GitHub could not be reached, so the shared folder was used (${result.github_unreachable}).`;
    }
    say("update-status", result.github_unreachable ? "Warning" : "OK", text);
    $("install").hidden = false;
  } catch (e) {
    say("update-status", "Error", String(e));
  }
}

$("check").addEventListener("click", checkForUpdate);

$("install").addEventListener("click", async () => {
  try {
    const started = await invoke("install_update", { offer });
    say("update-status", "OK", started.message);
  } catch (e) {
    say("update-status", "Error", String(e));
  }
});

(async () => {
  const s = await invoke("get_settings");
  showSettings(s);
  if (s.shared_root) await describeFolder(s.shared_root);
  // Updates come from GitHub Releases, so check on every start (does not need the shared folder).
  checkForUpdate();
})();
