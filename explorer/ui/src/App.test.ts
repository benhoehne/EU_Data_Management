import { emit } from "@tauri-apps/api/event";
import { render, screen, waitFor, within } from "@testing-library/svelte";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";
import App from "./App.svelte";
import { resetState, useMock } from "./test/util";

beforeEach(() => {
  resetState();
  history.replaceState(null, "", "/");
});

const rowsOf = () => screen.getAllByRole("row").filter((r) => r.id.startsWith("row-"));

describe("main window", () => {
  it("renders the frame landmarks and no Setup entry", async () => {
    useMock();
    render(App);
    expect(screen.getByRole("navigation", { name: "Main" })).toBeInTheDocument();
    expect(screen.getByRole("search")).toBeInTheDocument();
    expect(screen.getByRole("main")).toBeInTheDocument();
    // the inspector is closed (inert) until a row is selected
    expect(screen.getByLabelText("Inspector", { selector: ".inspector" })).not.toHaveClass("open");
    expect(screen.queryByRole("button", { name: /^Setup/ })).not.toBeInTheDocument();
    await screen.findByRole("grid");
  });

  it("shows real counts, the rows and the filter summary", async () => {
    useMock();
    render(App);
    expect(await screen.findByRole("button", { name: /^Proposals\s*, 30/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Projects\s*, 5/ })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Match suggestions\s*, 18/ })).toBeInTheDocument();
    await waitFor(() => expect(rowsOf().length).toBeGreaterThan(5));
    expect(screen.getAllByText("30 of 30 rows").length).toBeGreaterThan(0);
    expect(within(screen.getByRole("region", { name: "Filter summary" })).getByText("No filters")).toBeInTheDocument();
    expect(screen.getByText(/OK: snapshot 8/)).toBeInTheDocument();
    expect(screen.getByRole("grid")).toHaveAttribute("aria-rowcount", "31");
  });

  it("asks for a shared folder when none is configured", async () => {
    const backend = useMock({ proposals: 5, projects: 2, settings: { shared_root: null } });
    const user = userEvent.setup();
    render(App);
    await user.click(await screen.findByRole("button", { name: /Open Settings/ }));
    expect(backend.calls.some((c) => c.cmd === "open_settings")).toBe(true);
    expect(backend.calls.some((c) => c.cmd === "load_snapshot")).toBe(false);
  });

  it("search sends the text to the backend and shows a removable chip", async () => {
    const backend = useMock();
    const user = userEvent.setup();
    render(App);
    await screen.findByRole("grid");
    await user.type(screen.getByRole("searchbox", { name: "Search" }), "quantum{Enter}");
    await waitFor(() => expect(screen.getByRole("button", { name: "Remove filter Search" })).toBeInTheDocument());
    const last = backend.calls.filter((c) => c.cmd === "run_query").at(-1)!;
    expect(last.args.request.search).toBe("quantum");
    expect(last.args.withFacets).toBe(true);
    await user.click(screen.getByRole("button", { name: "Remove filter Search" }));
    await waitFor(() =>
      expect(within(screen.getByRole("region", { name: "Filter summary" })).getByText("No filters")).toBeInTheDocument(),
    );
    expect(screen.getByRole("searchbox", { name: "Search" })).toHaveValue("");
  });

  it("selecting a row opens the inspector with partners, links, history and user fields", async () => {
    const backend = useMock();
    const user = userEvent.setup();
    render(App);
    await waitFor(() => expect(rowsOf().length).toBeGreaterThan(2));
    await user.click(rowsOf()[1]);
    const inspector = screen.getByRole("complementary", { name: "Inspector" });
    await within(inspector).findByRole("heading", { level: 2, name: /-\d+$/ });
    expect(within(inspector).getByRole("heading", { name: "Partners (3)" })).toBeInTheDocument();
    expect(within(inspector).getByText("our organisation")).toBeInTheDocument();
    expect(within(inspector).getByRole("heading", { name: "Linked records" })).toBeInTheDocument();
    expect(within(inspector).getByRole("heading", { name: "Version history" })).toBeInTheDocument();
    expect(within(inspector).getByRole("heading", { name: "Acronym history" })).toBeInTheDocument();
    expect(within(inspector).getByRole("heading", { name: "User fields" })).toBeInTheDocument();
    expect(backend.calls.some((c) => c.cmd === "get_record")).toBe(true);
    await user.click(within(inspector).getByRole("button", { name: "Close inspector" }));
    await waitFor(() => expect(inspector).not.toHaveClass("open")); // closed = inert, hidden from the accessibility tree
  });

  it("export sheet documents the filter and sends the visible columns and the sort", async () => {
    const backend = useMock();
    const user = userEvent.setup();
    render(App);
    await waitFor(() => expect(rowsOf().length).toBeGreaterThan(2));
    await user.click(screen.getByRole("columnheader", { name: /Acronym/ }).querySelector("button")!);
    await user.click(screen.getByRole("button", { name: "Export" }));
    const sheet = await screen.findByRole("dialog", { name: "Export rows" });
    expect(within(sheet).getByText("Filter documented in the file")).toBeInTheDocument();
    expect(within(sheet).getByText(/sorted by Acronym, ascending/)).toBeInTheDocument();
    await user.click(within(sheet).getByRole("radio", { name: /CSV/ }));
    await user.click(within(sheet).getByRole("button", { name: "Export…" }));
    await within(sheet).findByText(/rows saved to/);
    const call = backend.calls.filter((c) => c.cmd === "export_rows").at(-1)!;
    expect(call.args.format).toBe("csv");
    expect(call.args.request.sort).toBe("acronym");
    expect(call.args.request.columns).toContain("title");
  });

  it("menu events run the same commands as the keyboard", async () => {
    const backend = useMock();
    render(App);
    await screen.findByRole("grid");
    await new Promise((r) => setTimeout(r, 20)); // listener registration
    await emit("menu-command", "export");
    expect(await screen.findByRole("dialog", { name: "Export rows" })).toBeInTheDocument();
    await emit("menu-command", "reload");
    await waitFor(() => expect(backend.calls.filter((c) => c.cmd === "load_snapshot").length).toBe(2));
  });

  it("reloading the snapshot keeps the filters and the sort", async () => {
    const backend = useMock();
    const user = userEvent.setup();
    render(App);
    await screen.findByRole("grid");
    await user.type(screen.getByRole("searchbox", { name: "Search" }), "quantum{Enter}");
    await screen.findByRole("button", { name: "Remove filter Search" });
    await new Promise((r) => setTimeout(r, 20));
    await emit("menu-command", "reload");
    await waitFor(() => expect(backend.calls.filter((c) => c.cmd === "load_snapshot").length).toBe(2));
    await waitFor(() => expect(backend.calls.filter((c) => c.cmd === "view_columns").length).toBe(2));
    expect(screen.getByRole("button", { name: "Remove filter Search" })).toBeInTheDocument();
    const last = backend.calls.filter((c) => c.cmd === "run_query").at(-1)!;
    expect(last.args.request.search).toBe("quantum");
  });

  it("backend errors are shown as text with an Error prefix and keep the rows", async () => {
    const backend = useMock();
    const user = userEvent.setup();
    render(App);
    await waitFor(() => expect(rowsOf().length).toBeGreaterThan(2));
    const before = rowsOf().length;
    backend.state.settings = { ...backend.state.settings };
    // make the next query fail
    const original = backend.handler;
    const failing = (cmd: string, args: any) => {
      if (cmd === "run_query" && args.request.search === "boom") throw "database error: boom";
      return original(cmd, args);
    };
    const { mockIPC } = await import("@tauri-apps/api/mocks");
    mockIPC(failing as never, { shouldMockEvents: true });
    await user.type(screen.getByRole("searchbox", { name: "Search" }), "boom{Enter}");
    expect(await screen.findByText(/database error: boom/)).toBeInTheDocument();
    expect(screen.getByText("Error:")).toBeInTheDocument();
    expect(rowsOf().length).toBe(before);
  });
});
