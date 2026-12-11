"""The P0.2 static gate (explorer/scripts/check_bundle_config.py) must catch admin-needing
installer settings. It lives with the explorer but is plain Python, so it is tested here."""
import importlib.util
import json
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[2] / "explorer" / "scripts" / "check_bundle_config.py"
CONFIG = Path(__file__).resolve().parents[2] / "explorer" / "src-tauri" / "tauri.conf.json"

spec = importlib.util.spec_from_file_location("check_bundle_config", SCRIPT)
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


def config():
    return json.loads(CONFIG.read_text(encoding="utf-8"))


def test_committed_config_passes():
    assert gate.problems(config(), CONFIG.parent) == []


def test_per_machine_and_both_are_rejected():
    for mode in ("perMachine", "both", None):
        cfg = config()
        nsis = cfg["bundle"]["windows"]["nsis"]
        if mode is None:
            nsis.pop("installMode")
        else:
            nsis["installMode"] = mode
        assert any("installMode" in p for p in gate.problems(cfg)), mode


def test_msi_and_wrong_webview_mode_are_rejected():
    cfg = config()
    cfg["bundle"]["targets"] = ["nsis", "msi"]
    assert any("msi" in p for p in gate.problems(cfg))
    cfg = config()
    cfg["bundle"]["windows"]["webviewInstallMode"] = {"type": "downloadBootstrapper"}
    assert any("webviewInstallMode" in p for p in gate.problems(cfg))


def test_hig_material_in_the_bundle_is_rejected():
    cfg = config()
    cfg["bundle"]["resources"] = ["../../.design-rules/references/hig/buttons.md"]
    assert any("HIG" in p for p in gate.problems(cfg))


def test_main_returns_nonzero_for_a_bad_file(tmp_path, capsys):
    cfg = config()
    cfg["bundle"]["windows"]["nsis"]["installMode"] = "perMachine"
    bad = tmp_path / "tauri.conf.json"
    bad.write_text(json.dumps(cfg), encoding="utf-8")
    assert gate.main(["x", str(bad)]) == 1
    assert "ERROR" in capsys.readouterr().out
    assert gate.main(["x", str(CONFIG)]) == 0


def test_committed_commands_have_no_blocking_call_on_the_main_thread():
    src = CONFIG.parent / "src"
    for rs in src.glob("*.rs"):
        assert gate.blocking_in_sync_commands(rs.read_text(encoding="utf-8")) == [], rs.name


def test_sync_command_with_blocking_dialog_is_rejected():
    bad = ("#[tauri::command]\npub fn pick_folder(app: AppHandle) -> Option<String> {\n"
           "    app.dialog().file().blocking_pick_folder()\n}\n"
           "#[tauri::command]\npub async fn ok(app: AppHandle) {\n"
           "    app.dialog().file().blocking_pick_folder();\n}\n")
    [issue] = gate.blocking_in_sync_commands(bad)
    assert "pick_folder" in issue


def test_b7_languages_template_and_hooks_are_enforced(tmp_path):
    cfg = config()
    cfg["bundle"]["windows"]["nsis"]["languages"] = ["English", "German"]
    assert any("French" in p for p in gate.problems(cfg, CONFIG.parent))
    cfg = config()
    del cfg["bundle"]["windows"]["nsis"]["template"]
    assert any("template" in p for p in gate.problems(cfg, CONFIG.parent))
    cfg = config()
    del cfg["bundle"]["windows"]["nsis"]["installerHooks"]
    assert any("installerHooks" in p for p in gate.problems(cfg, CONFIG.parent))
    # a hook that touches HKLM (comments are ignored) or loses the silent default is refused
    (tmp_path / "nsis").mkdir()
    template = CONFIG.parent / "nsis" / "installer.nsi"
    (tmp_path / "nsis" / "installer.nsi").write_text(template.read_text(encoding="utf-8"), encoding="utf-8")
    hooks = (CONFIG.parent / "nsis" / "hooks.nsh").read_text(encoding="utf-8-sig")
    (tmp_path / "nsis" / "hooks.nsh").write_text(hooks + "\n; HKLM in a comment is fine\n", encoding="utf-8")
    assert gate.problems(cfg_with_hooks(), tmp_path) == []
    (tmp_path / "nsis" / "hooks.nsh").write_text(hooks + "\nWriteRegStr HKLM a b c\n", encoding="utf-8")
    assert any("HKLM" in p for p in gate.problems(cfg_with_hooks(), tmp_path))
    (tmp_path / "nsis" / "hooks.nsh").write_text(hooks.replace("/SD IDYES", ""), encoding="utf-8")
    assert any("/SD IDYES" in p for p in gate.problems(cfg_with_hooks(), tmp_path))


def cfg_with_hooks():
    return config()
