// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { getToolCopy, languageOptions } from "../i18n";
import type { Tool } from "../types";
import DocumentParameter from "./DocumentParameter";
import DocumentSummary from "./DocumentSummary";
import { documentCopy, documentToolCatalog } from "./documentTools";

afterEach(cleanup);

describe("document tools", () => {
  it.each(languageOptions.map((option) => option.value))("has complete texts (%s)", (language) => {
    expect(Object.keys(documentCopy(language)).sort()).toEqual(Object.keys(documentCopy("en")).sort());
    for (const text of Object.values(documentCopy(language))) expect(text.trim()).not.toBe("");
    for (const id of Object.keys(documentToolCatalog)) {
      const copy = getToolCopy({ operation_id: id, label: "", description: "", category: "PDF", dependency_hint: null } as Tool, language);
      expect(copy.label).not.toBe(""); expect(copy.description).not.toBe("");
    }
  });

  it("hides the password until the person asks to see it", () => {
    const change = vi.fn();
    render(<DocumentParameter name="password" operation="protect_pdf" value="abc" language="es" onChange={change} />);
    const input = screen.getByLabelText("Contraseña para abrir la copia") as HTMLInputElement;
    expect(input.type).toBe("password");
    fireEvent.click(screen.getByRole("button", { name: "Mostrar contraseña" }));
    expect(input.type).toBe("text");
    fireEvent.change(input, { target: { value: " con espacios " } });
    expect(change).toHaveBeenCalledWith(" con espacios ");
  });

  it("sums up a comparison without empty rows", () => {
    const base = { identical: false, modified: 2, added: 0, removed: 0, visual_pages: 0, added_pages: [3, 4], removed_pages: [] };
    const { rerender } = render(<DocumentSummary comparison={base} language="es" />);
    screen.getByText("Textos modificados"); screen.getByText("3, 4");
    expect(screen.queryByText("Textos eliminados")).toBeNull();
    rerender(<DocumentSummary comparison={{ ...base, identical: true }} language="es" />);
    screen.getByText("Los dos documentos son iguales.");
  });
});
