import { useEffect, useRef, useState } from "react";
import { usePlan } from "./usePlan";

/** Keeps a proposal up to date while the person changes the settings. The last one stays on screen until the new one arrives. */
export function useProposal<Plan>(operationId: string, files: string[], parameters: Record<string, unknown> | null) {
  const { plan, running, progress, error, start } = usePlan<Plan>(operationId, files, "");
  const scope = files.join("\n");
  const wanted = JSON.stringify([scope, parameters]);
  const asked = useRef({ scope: "", wanted: "" });
  const [shown, setShown] = useState<{ scope: string; wanted: string; plan: Plan } | null>(null);

  useEffect(() => {
    if (!parameters || !files.length) return;
    const timer = window.setTimeout(() => { asked.current = { scope, wanted }; void start(parameters); }, asked.current.wanted ? 350 : 50);
    return () => window.clearTimeout(timer);
  // `wanted` stands for the files and settings, which may be new objects with the same contents.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [wanted, start]);
  useEffect(() => { if (plan) setShown({ ...asked.current, plan }); }, [plan]);

  const settled = asked.current.wanted === wanted && !running;
  return {
    plan: parameters && shown?.scope === scope ? shown.plan : null,
    /** The proposal on screen is the one for the current files and settings. */
    current: settled && !error && shown?.wanted === wanted,
    waiting: Boolean(parameters) && !settled,
    progress, error: settled ? error : null,
  };
}
