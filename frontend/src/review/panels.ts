import { lazy, type ComponentType } from "react";
import type { Language } from "../i18n";

export type ReviewPanelProps = {
  files: string[];
  parameters: Record<string, unknown>;
  language: Language;
  /** Only the given parameters change. */
  onParameters: (changes: Record<string, unknown>) => void;
  /** The tool can run: there is a proposal for the current files and settings, and something confirmed. */
  onReady: (ready: boolean) => void;
};

/** Tools that show a proposal in place of the usual settings. */
export const reviewPanels: Record<string, ComponentType<ReviewPanelProps> | undefined> = {
  redact_personal_data: lazy(() => import("./privacy/PrivacyPanel")),
};
