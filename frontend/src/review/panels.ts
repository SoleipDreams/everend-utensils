import type { ComponentType } from "react";
import type { Language } from "../i18n";
import RenamePanel from "./rename/RenamePanel";
import SeriesPanel from "./series/SeriesPanel";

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
  fill_series: SeriesPanel,
  rename_by_content: RenamePanel,
};
