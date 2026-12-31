// @vitest-environment jsdom
// @ts-expect-error The project does not include the types of Node.
import { readFileSync } from "node:fs";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";

const mocks = vi.hoisted(() => ({ request: vi.fn(), open: vi.fn() }));
vi.mock("../bridge", () => ({ requestBridge: mocks.request }));
vi.mock("@tauri-apps/plugin-dialog", () => ({ open: mocks.open }));
import { languageOptions, localizeError } from "../i18n";
import { reviewPanels } from "../review/panels";
import SignPanel, { signDefaults } from "./SignPanel";
import { SignatureResult } from "./SignatureList";
import { localizeSigningError, signingCopy, type SigningCopy } from "./signingCopy";
import type { WindowsCertificate } from "./WindowsCertificates";
const engine: string = readFileSync("../src/processors/windows_certificates.py", "utf8");
const signature: string = readFileSync("../src/processors/pdf_signature.py", "utf8");
const service: string = readFileSync("../src/core/operation_service.py", "utf8");

const languages = languageOptions.map((option) => option.value);
const certificate = (id: string, changes: Partial<WindowsCertificate> = {}): WindowsCertificate => ({
  id, name: `Persona ${id}`, issuer: "Entidad de prueba", valid_from: "2026-01-01T12:00:00+00:00", valid_to: "2030-06-15T12:00:00+00:00", status: "valid", purpose: "signature", key_place: "computer", ...changes,
});
const answer = (certificates: WindowsCertificate[], reason: string | null = null) => ({ ok: true, certificate_list: { available: !reason, reason, certificates } });

let latest: Record<string, unknown>;
const ready = vi.fn();
function Harness({ initial }: { initial?: Record<string, unknown> }) {
  const [parameters, setParameters] = useState<Record<string, unknown>>({ ...signDefaults("es"), ...initial });
  latest = parameters;
  return <SignPanel files={["a.pdf", "b.pdf"]} parameters={parameters} language="es" onParameters={(values) => setParameters((current) => ({ ...current, ...values }))} onReady={ready} />;
}
const isReady = () => ready.mock.calls[ready.mock.calls.length - 1][0];
const chooseWindows = () => fireEvent.click(screen.getByRole("radio", { name: "Certificado de Windows, DNIe o token" }));

beforeEach(() => { mocks.request.mockReset(); mocks.open.mockReset(); ready.mockReset(); });
afterEach(cleanup);

describe("sign PDF panel", () => {
  it("is the panel of the tool, with the timestamp off", () => {
    expect(reviewPanels.sign_pdf).toBe(SignPanel);
    render(<Harness />);
    expect(latest.tsa_url).toBe("");
    expect(screen.queryByLabelText(/Dirección del servidor/)).toBeNull();
    expect(isReady()).toBe(false);
    expect(mocks.request).not.toHaveBeenCalled();
  });

  it("signs with a certificate file", async () => {
    mocks.open.mockResolvedValue("C:\\certs\\mio.p12");
    render(<Harness />);
    fireEvent.click(screen.getByRole("button", { name: "Elegir archivo de certificado" }));
    await screen.findByRole("button", { name: "mio.p12" });
    fireEvent.change(screen.getByLabelText(/Contraseña del certificado/), { target: { value: "cl4ve" } });
    expect(latest).toMatchObject({ certificate_source: "file", certificate_path: "C:\\certs\\mio.p12", certificate_password: "cl4ve" });
    expect(isReady()).toBe(true);
    // Changing the source forgets what was typed.
    mocks.request.mockResolvedValue(answer([]));
    chooseWindows();
    expect(latest.certificate_password).toBe("");
    await screen.findByText("No aparece ningún certificado para firmar.");
  });

  it("places the stamp and adds the optional details", () => {
    render(<Harness initial={{ certificate_path: "a.p12" }} />);
    fireEvent.change(screen.getByLabelText("Página"), { target: { value: "number" } });
    fireEvent.change(screen.getByLabelText("Número de página"), { target: { value: "4" } });
    fireEvent.change(screen.getByLabelText("Esquina"), { target: { value: "top_left" } });
    fireEvent.change(screen.getByLabelText("Motivo"), { target: { value: "Conforme" } });
    fireEvent.change(screen.getByLabelText("Lugar"), { target: { value: "Lima" } });
    expect(latest).toMatchObject({ stamp_page: 4, stamp_corner: "top_left", signature_reason: "Conforme", signature_location: "Lima" });
    expect(isReady()).toBe(true);
    fireEvent.change(screen.getByLabelText("Número de página"), { target: { value: "" } });
    expect(isReady()).toBe(false);
    fireEvent.click(screen.getByRole("checkbox", { name: /Mostrar un sello visible/ }));
    expect(screen.queryByLabelText("Esquina")).toBeNull();
    expect(isReady()).toBe(true);
  });

  it("needs an address typed by the person to add a timestamp", () => {
    render(<Harness initial={{ certificate_path: "a.p12" }} />);
    const toggle = screen.getByRole("checkbox", { name: /Añadir un sello de tiempo/ });
    fireEvent.click(toggle);
    screen.getByText(/Usa Internet/);
    const address = screen.getByLabelText(/Dirección del servidor/) as HTMLInputElement;
    expect(address.value).toBe("");
    expect(isReady()).toBe(false);
    fireEvent.change(address, { target: { value: "http://tsa.example" } });
    expect(isReady()).toBe(true);
    screen.getByRole("note");
    fireEvent.change(address, { target: { value: "https://tsa.example" } });
    expect(screen.queryByRole("note")).toBeNull();
    fireEvent.click(toggle);
    expect(latest.tsa_url).toBe("");
  });
});

describe("certificates of Windows", () => {
  it("explains what to do when nothing appears, and refreshes", async () => {
    mocks.request.mockResolvedValueOnce(answer([]));
    render(<Harness />);
    chooseWindows();
    await screen.findByText("No aparece ningún certificado para firmar.");
    screen.getByText(/Inserta la tarjeta/); screen.getByText(/Instala el controlador/);
    mocks.request.mockResolvedValueOnce(answer([certificate("a", { key_place: "card" })]));
    fireEvent.click(screen.getByRole("button", { name: "Actualizar" }));
    await screen.findByText("Persona a");
    screen.getByText(/En una tarjeta o token/);
    await waitFor(() => expect(latest.certificate_id).toBe("a"));
    expect(isReady()).toBe(true);
    expect(mocks.request.mock.calls).toEqual([["list_certificates"], ["list_certificates"]]);
  });

  it("disables the expired ones with a reason and prefers the one for signing", async () => {
    mocks.request.mockResolvedValue(answer([certificate("firma"), certificate("entrar", { purpose: "authentication" }), certificate("viejo", { status: "expired", valid_to: "2020-06-15T12:00:00+00:00" }), certificate("futuro", { status: "not_yet_valid", valid_from: "2040-06-15T12:00:00+00:00" })]));
    render(<Harness />);
    chooseWindows();
    await waitFor(() => expect(latest.certificate_id).toBe("firma"));
    const old = screen.getByRole("radio", { name: /Persona viejo.*Caducó el.*2020/ }) as HTMLInputElement;
    const future = screen.getByRole("radio", { name: /Persona futuro.*No es válido hasta el.*2040/ }) as HTMLInputElement;
    expect([old.disabled, future.disabled]).toEqual([true, true]);
    fireEvent.click(screen.getByRole("radio", { name: /Persona entrar.*Sirve para identificarte/ }));
    expect(latest.certificate_id).toBe("entrar");
  });

  it("does not choose for the person when there are several, or only one to identify them", async () => {
    mocks.request.mockResolvedValueOnce(answer([certificate("a"), certificate("b")]));
    render(<Harness />);
    chooseWindows();
    await screen.findByText("Persona b");
    expect(latest.certificate_id).toBe("");
    expect(isReady()).toBe(false);
    mocks.request.mockResolvedValueOnce(answer([certificate("c", { purpose: "authentication" })]));
    fireEvent.click(screen.getByRole("button", { name: "Actualizar" }));
    await screen.findByText("Persona c");
    expect(latest.certificate_id).toBe("");
  });

  it("forgets a certificate that is no longer there", async () => {
    mocks.request.mockResolvedValue(answer([certificate("a"), certificate("b")]));
    render(<Harness initial={{ certificate_source: "windows", certificate_id: "retirada" }} />);
    await waitFor(() => expect(latest.certificate_id).toBe(""));
  });

  it("says why there is no list", async () => {
    mocks.request.mockResolvedValueOnce(answer([], "Los certificados instalados solo se pueden usar en Windows."));
    render(<Harness />);
    chooseWindows();
    expect((await screen.findByRole("alert")).textContent).toContain("solo se pueden usar en Windows");
    expect(screen.queryByText(/Inserta la tarjeta/)).toBeNull();
  });
});

describe("texts", () => {
  const paths = (value: object, prefix = ""): Array<[string, string]> => Object.entries(value).flatMap(([key, item]) => typeof item === "string" ? [[prefix + key, item] as [string, string]] : paths(item as object, `${prefix}${key}.`));

  it.each(languages)("are complete and do not speak of legal validity (%s)", (language) => {
    const texts = paths(signingCopy(language) as SigningCopy), english = paths(signingCopy("en"));
    expect(texts.map(([key]) => key).sort()).toEqual(english.map(([key]) => key).sort());
    const reference = Object.fromEntries(english);
    for (const [key, text] of texts) {
      expect(text.trim()).not.toBe("");
      expect((text.match(/\{\w+\}/g) ?? []).sort(), key).toEqual((reference[key].match(/\{\w+\}/g) ?? []).sort());
      expect(text).not.toMatch(/\blegal|juríd|rechtlich|rechtsg|giurid|юрид|法的|法律|법적/i);
    }
  });

  it("translates every sentence of the engine", () => {
    const block = /MESSAGES = \{([\s\S]*?)\r?\n\}/.exec(engine)![1];
    const sentences = [...block.matchAll(/"(\w+)": "([^"]+)"/g)].map((match) => [match[1], match[2].replace("{code}", "0x80091234")]);
    expect(sentences.length).toBe(10);
    for (const language of languages) for (const [kind, sentence] of sentences) {
      const expected = signingCopy(language).errors[kind as keyof SigningCopy["errors"]].replace("{1}", "0x80091234");
      expect(localizeError(sentence, language)).toBe(expected);
    }
    for (const [source, sentence, id] of [
      [signature, "Este documento está certificado y no admite ningún cambio, ni siquiera otra firma.", "certified"],
      [signature, "Este documento está certificado y no admite una firma visible nueva. Desactiva «Firma visible» o firma en un campo vacío que ya tenga.", "certified_stamp"],
      [signature, "No se pudo abrir el certificado. Comprueba el archivo y la contrasena.", "file"],
      [service, "Este PDF tiene contraseña. Ábrelo en el editor PDF para firmarlo.", "password"],
    ] as const) {
      expect(source).toContain(sentence);
      expect(localizeSigningError(sentence, "en")).toBe(signingCopy("en").errors[id]);
    }
    expect(signature).toContain("El servidor de sello de tiempo no dio una respuesta válida, así que no se guardó la firma.");
  });

  it("keeps the file names of a batch and the details", () => {
    expect(localizeSigningError("a.pdf: Se canceló la petición del PIN, así que no se firmó.\nb.pdf: El documento no tiene la página 9: tiene 3.", "en"))
      .toBe("a.pdf: The PIN request was cancelled, so nothing was signed.\nb.pdf: The document has no page 9: it has 3.");
    expect(localizeSigningError("El certificado de Ana Peña caducó el 05/03/2020. Usa uno vigente.", "fr")).toContain("Ana Peña a expiré le 05/03/2020");
    expect(localizeSigningError("Otra cosa", "en")).toBe("Otra cosa");
  });

  it("shows the warnings of a signed copy", () => {
    render(<SignatureResult details={{ signing: { timestamped: true, warnings: ["key_usage", "tsa_unencrypted"] } }} language="es" />);
    screen.getByText("Firmado, con sello de tiempo.");
    expect(screen.getByRole("status").querySelectorAll("p")).toHaveLength(2);
  });
});
