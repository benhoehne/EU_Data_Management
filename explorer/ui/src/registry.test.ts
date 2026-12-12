// The three lists of commands must be the same: `generate_handler!` in lib.rs (what the backend
// serves), `api.ts` (what the UI calls) and the mock backend (what the tests answer). The mock
// returns `undefined` for an unknown command, which would hide a typo as an empty result.
import { describe, expect, it } from "vitest";
import apiSource from "./lib/api.ts?raw";
import { createBackend } from "./mock/backend";
import mockBackendSource from "./mock/backend.ts?raw";
import mockEditingSource from "./mock/editing.ts?raw";
import browseRs from "../../src-tauri/src/browse.rs?raw";
import commandsRs from "../../src-tauri/src/commands.rs?raw";
import editsRs from "../../src-tauri/src/edits.rs?raw";
import libRs from "../../src-tauri/src/lib.rs?raw";
import updateRs from "../../src-tauri/src/update.rs?raw";
import windowsRs from "../../src-tauri/src/windows.rs?raw";

describe("command registry", () => {
  const lib = libRs;
  const handler = lib.slice(lib.indexOf("generate_handler!["), lib.indexOf("])", lib.indexOf("generate_handler![")));
  const backendCommands = [...handler.matchAll(/(?:\w+)::(\w+)/g)].map((m) => m[1]).sort();
  const apiCommands = [...apiSource.matchAll(/invoke<[^>]*>\("(\w+)"/g)].map((m) => m[1]);

  it("every command the UI calls is served by the backend, and the other way round (minus the ones the UI never calls)", () => {
    // Settings window only; listed in api.ts as well. B14: the team commands are called through
    // lib/record-team.ts until the UI step wires them into api.ts and the mock backend.
    const neverCalledFromTheUi = ["write_test_changeset", "install_update", "assign_team", "record_team_info"];
    for (const name of apiCommands) expect(backendCommands, `api.ts calls ${name}`).toContain(name);
    for (const name of backendCommands) {
      if (neverCalledFromTheUi.includes(name)) continue;
      expect(apiCommands, `lib.rs serves ${name}`).toContain(name);
    }
  });

  it("the mock backend answers every command of api.ts (never undefined for the ones that return data)", () => {
    const src = mockBackendSource + mockEditingSource;
    const silent = ["open_settings", "open_about", "create_subfolder", "pick_folder", "check_update", "install_update", "write_test_changeset"];
    for (const name of apiCommands) {
      if (silent.includes(name)) continue;
      expect(src.includes(`"${name}"`), `mock backend has no case for ${name}`).toBe(true);
    }
    expect(createBackend({ proposals: 3, projects: 1 }).handler("nope", {})).toBeUndefined();
  });

  it("all backend commands are async (blocking dialogs on the main thread freeze macOS)", () => {
    const files: Record<string, string> = { "commands.rs": commandsRs, "browse.rs": browseRs, "edits.rs": editsRs, "windows.rs": windowsRs, "update.rs": updateRs };
    for (const [file, rs] of Object.entries(files)) {
      for (const m of rs.matchAll(/#\[tauri::command\]\s*pub\s+(async\s+)?fn\s+(\w+)/g)) {
        expect(m[1], `${file}: ${m[2]} must be async`).toBeTruthy();
      }
    }
  });
});
