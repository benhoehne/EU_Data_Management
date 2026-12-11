// The three lists of commands must be the same: `generate_handler!` in lib.rs (what the backend
// serves), `api.ts` (what the UI calls) and the mock backend (what the tests answer). The mock
// returns `undefined` for an unknown command, which would hide a typo as an empty result.
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { createBackend } from "./mock/backend";

const read = (p: string) => readFileSync(resolve(__dirname, p), "utf8");

describe("command registry", () => {
  const lib = read("../../src-tauri/src/lib.rs");
  const handler = lib.slice(lib.indexOf("generate_handler!["), lib.indexOf("])", lib.indexOf("generate_handler![")));
  const backendCommands = [...handler.matchAll(/(?:\w+)::(\w+)/g)].map((m) => m[1]).sort();
  const apiCommands = [...read("lib/api.ts").matchAll(/invoke<[^>]*>\("(\w+)"/g)].map((m) => m[1]);

  it("every command the UI calls is served by the backend, and the other way round (minus the ones the UI never calls)", () => {
    const neverCalledFromTheUi = ["write_test_changeset", "install_update"]; // Settings window only; listed in api.ts as well
    for (const name of apiCommands) expect(backendCommands, `api.ts calls ${name}`).toContain(name);
    for (const name of backendCommands) {
      if (neverCalledFromTheUi.includes(name)) continue;
      expect(apiCommands, `lib.rs serves ${name}`).toContain(name);
    }
  });

  it("the mock backend answers every command of api.ts (never undefined for the ones that return data)", () => {
    const src = read("mock/backend.ts") + read("mock/editing.ts");
    const silent = ["open_settings", "open_about", "create_subfolder", "pick_folder", "check_update", "install_update", "write_test_changeset"];
    for (const name of apiCommands) {
      if (silent.includes(name)) continue;
      expect(src.includes(`"${name}"`), `mock backend has no case for ${name}`).toBe(true);
    }
    expect(createBackend({ proposals: 3, projects: 1 }).handler("nope", {})).toBeUndefined();
  });

  it("all backend commands are async (blocking dialogs on the main thread freeze macOS)", () => {
    for (const file of ["commands.rs", "browse.rs", "edits.rs", "windows.rs", "update.rs"]) {
      const rs = read(`../../src-tauri/src/${file}`);
      for (const m of rs.matchAll(/#\[tauri::command\]\s*pub\s+(async\s+)?fn\s+(\w+)/g)) {
        expect(m[1], `${file}: ${m[2]} must be async`).toBeTruthy();
      }
    }
  });
});
