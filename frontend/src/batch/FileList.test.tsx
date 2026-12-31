// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import FileList from "./FileList";
import { toEntries } from "./logic";

afterEach(cleanup);
const noop = () => {};

describe("FileList", () => {
  it("shows sizes, removes a file and keeps keyboard focus in the list", () => {
    function Harness() {
      const [paths, setPaths] = useState(["C:\\a.pdf", "C:\\b.pdf"]);
      return <FileList files={toEntries(paths, { "C:\\a.pdf": 2048 })} language="es" onChange={setPaths} onAddFiles={noop} onAddFolder={noop} />;
    }
    render(<Harness />);
    expect(screen.getByText("2.0 KB")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Quitar a.pdf" }));
    expect(screen.queryByText("a.pdf")).toBeNull();
    expect(document.activeElement).toBe(screen.getByRole("button", { name: "Quitar b.pdf" }));
  });
  it("only offers to reorder when the order matters", () => {
    const onChange = vi.fn();
    const props = { files: toEntries(["p10.pdf", "p2.pdf"], {}), language: "es" as const, onChange, onAddFiles: noop, onAddFolder: noop };
    const view = render(<FileList {...props} />);
    expect(screen.queryByRole("button", { name: "Bajar p10.pdf" })).toBeNull();
    view.rerender(<FileList {...props} reorderable />);
    fireEvent.click(screen.getByRole("button", { name: "Subir p10.pdf" }));
    expect(onChange).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Bajar p10.pdf" }));
    expect(onChange).toHaveBeenLastCalledWith(["p2.pdf", "p10.pdf"]);
    fireEvent.click(screen.getByRole("button", { name: "Ordenar por nombre" }));
    expect(onChange).toHaveBeenLastCalledWith(["p2.pdf", "p10.pdf"]);
  });
});
