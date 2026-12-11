import { render, screen, waitFor } from "@testing-library/svelte";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import App from "./App.svelte";
import { app, UPDATE_CHECK_MS } from "./lib/app-state.svelte";
import { resetState, useMock } from "./test/util";

beforeEach(() => {
  resetState();
  history.replaceState(null, "", "/");
});
afterEach(() => vi.useRealTimers());

const checks = (backend: ReturnType<typeof useMock>) => backend.calls.filter((c) => c.cmd === "check_update").length;

describe("automatic update check (B7)", () => {
  it("checks at start and shows a non-modal notice that opens Settings", async () => {
    const backend = useMock({ proposals: 30, projects: 5, updateOffer: "0.0.9" });
    const user = userEvent.setup();
    render(App);
    const notice = await screen.findByText(/Update available: version 0\.0\.9/);
    expect(notice.closest("[role=status]")).not.toBeNull();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(checks(backend)).toBe(1);
    await user.click(screen.getByRole("button", { name: "Install…" }));
    expect(backend.calls.some((c) => c.cmd === "open_settings")).toBe(true);
  });

  it("'Later' hides the notice; there is no notice when up to date", async () => {
    useMock({ proposals: 30, projects: 5, updateOffer: "0.0.9" });
    const user = userEvent.setup();
    render(App);
    await screen.findByText(/Update available/);
    await user.click(screen.getByRole("button", { name: "Later" }));
    expect(screen.queryByText(/Update available: version/)).not.toBeInTheDocument();
  });

  it("an empty live region takes no space when there is no update", async () => {
    useMock({ proposals: 30, projects: 5 });
    const { container } = render(App);
    await waitFor(() => expect(app.startupChecked).toBe(true));
    const region = container.querySelector(".update-notice")!;
    expect(region.getAttribute("role")).toBe("status");
    expect(region.classList.contains("shown")).toBe(false);
    expect((region.textContent ?? "").trim()).toBe("");
  });

  it("does nothing when the setting is off", async () => {
    const backend = useMock({ proposals: 30, projects: 5, updateOffer: "0.0.9", settings: { auto_update_check: false } });
    render(App);
    await waitFor(() => expect(backend.calls.some((c) => c.cmd === "load_snapshot")).toBe(true));
    await app.checkUpdateQuietly();
    expect(checks(backend)).toBe(0);
    expect(screen.queryByText(/Update available: version/)).not.toBeInTheDocument();
  });

  it("repeats after 24 hours, not before", async () => {
    const backend = useMock({ proposals: 30, projects: 5 });
    await app.init();
    const start = Date.now();
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(start);
    await app.checkUpdateQuietly();
    expect(checks(backend)).toBe(1);
    vi.setSystemTime(start + UPDATE_CHECK_MS - 1000);
    await app.checkUpdateQuietly();
    expect(checks(backend)).toBe(1);
    vi.setSystemTime(start + UPDATE_CHECK_MS + 1000);
    await app.checkUpdateQuietly();
    expect(checks(backend)).toBe(2);
  });

  it("the Settings window has the checkbox, default on, and saves it", async () => {
    history.replaceState(null, "", "/?window=settings");
    const backend = useMock();
    const user = userEvent.setup();
    render(App);
    const box = await screen.findByRole("checkbox", { name: "Check for updates automatically" });
    await waitFor(() => expect(box).toBeChecked());
    await user.click(box);
    await waitFor(() => expect(backend.calls.some((c) => c.cmd === "save_auto_update_check")).toBe(true));
    expect(backend.calls.filter((c) => c.cmd === "save_auto_update_check").at(-1)!.args).toEqual({ enabled: false });
  });
});
