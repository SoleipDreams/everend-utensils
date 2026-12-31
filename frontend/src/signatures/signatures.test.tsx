// @vitest-environment jsdom
import { afterEach, describe, expect, it } from "vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { languageOptions } from "../i18n";
import { emptyResultText } from "../batch/DocumentSummary";
import { signatureCopy } from "./copy";
import { SignatureResult } from "./SignatureList";

afterEach(cleanup);

describe("signature review", () => {
  it.each(languageOptions.map((option) => option.value))("has complete texts (%s)", (language) => {
    const copy = signatureCopy(language);
    expect(Object.keys(copy).sort()).toEqual(Object.keys(signatureCopy("en")).sort());
    for (const [key, text] of Object.entries(copy)) {
      expect(text.trim()).not.toBe("");
      if (language !== "en" && !["page"].includes(key)) expect(text).not.toBe(signatureCopy("en")[key as keyof typeof copy]);
    }
  });

  it("tells who signed, what happened later and what was not checked", () => {
    render(<SignatureResult language="es" details={{ signatures: [{ field_name: "F", page: 2, signer: "Ana", signed_at: "2026-03-05T10:00:00+00:00", status: "altered", certification: "fill_forms" }, { field_name: "G", status: "unreadable" }], empty_signature_fields: [{ name: "Cliente", page: 1 }] }} />);
    screen.getByText("Ana"); screen.getByText("Cambió después de firmarse"); screen.getByText("Certificado: solo admite rellenar y firmar");
    screen.getByText("Firmante desconocido"); screen.getByText("Sin fecha"); screen.getByText(/Cliente \(Página 1\)/);
    screen.getByText(/ni la validez legal/);
  });

  it("tells which signatures a tool removed and stays quiet when there were none", () => {
    const { container, rerender } = render(<SignatureResult language="es" details={{}} />);
    expect(container.textContent).toBe("");
    rerender(<SignatureResult language="es" details={{ removed_signatures: [{ field_name: "F", signer: "Ana" }] }} />);
    screen.getByText(/Firmas quitadas de la copia/); screen.getByText("Ana");
    rerender(<SignatureResult language="es" details={{ signatures: [] }} />);
    screen.getByText("Este PDF no tiene firmas digitales.");
    expect(emptyResultText("review_signatures", "es")).toContain("No se creó ningún archivo");
  });
});
