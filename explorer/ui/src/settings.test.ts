import { render, screen, waitFor } from "@testing-library/svelte";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";
import App from "./App.svelte";
import { resetState, useMock } from "./test/util";

beforeEach(() => resetState());

function open(window: string) {
  history.replaceState(null, "", `/?window=${window}`);
}

describe("Settings window", () => {
  it("holds everything of the former Setup view and no sidebar", async () => {
    open("settings");
    useMock();
    render(App);
    expect(await screen.findByRole("heading", { level: 1, name: "EU Data Explorer Settings" })).toBeInTheDocument();
    for (const name of ["Shared folder", "CSV export", "Snapshot", "Update"]) {
      expect(screen.getByRole("heading", { level: 2, name })).toBeInTheDocument();
    }
    expect(screen.queryByRole("navigation")).not.toBeInTheDocument();
    await waitFor(() => expect(screen.getByText(/you are up to date/)).toBeInTheDocument());
    await waitFor(() => expect(screen.getByText("snapshot-0008.sqlite3")).toBeInTheDocument());
  });

  it("saves the CSV separators immediately; a comma separator selects the decimal point", async () => {
    open("settings");
    const backend = useMock();
    const user = userEvent.setup();
    render(App);
    const separator = await screen.findByRole("combobox", { name: "Field separator" });
    const decimal = screen.getByRole("combobox", { name: "Decimal separator" });
    await waitFor(() => expect(separator).toHaveValue(";"));
    expect(decimal).toHaveValue(",");
    await user.selectOptions(separator, ",");
    await waitFor(() => expect(backend.calls.some((c) => c.cmd === "save_csv_options")).toBe(true));
    const saved = backend.calls.filter((c) => c.cmd === "save_csv_options").at(-1)!;
    expect(saved.args).toEqual({ separator: ",", decimal: "." });
    expect(decimal).toHaveValue(".");
    expect(screen.getByRole("option", { name: /Comma \( , \) - 1234,5/ })).toBeDisabled();
    expect(await screen.findByText(/applies to the next CSV export/)).toBeInTheDocument();
  });

  it("About shows the logo with the university's name and the version", async () => {
    open("about");
    useMock();
    const { container } = render(App);
    const img = await screen.findByRole("img", { name: "Universität Heidelberg" });
    expect(img).toHaveAttribute("width", "240");
    expect(img).toHaveAttribute("height", "126");
    expect(img.getAttribute("srcset")).toMatch(/1x.*2x/);
    const picture = container.querySelector("picture")!;
    expect(picture.querySelector("source")!.getAttribute("media")).toBe("(prefers-color-scheme: dark)");
    expect(picture.querySelector("source")!.getAttribute("srcset")).toContain("negative");
    await screen.findByText("Version 0.0.1");
  });
});
