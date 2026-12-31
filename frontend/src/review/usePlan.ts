import { useCallback, useEffect, useRef, useState } from "react";
import { listen } from "@tauri-apps/api/event";
import { cancelOperation, createRequestId, requestPlan } from "../bridge";
import type { BridgeEvent } from "../types";

type State<Plan> = { plan: Plan | null; running: boolean; progress: number; error: string | null };
const IDLE = { plan: null, running: false, progress: 0, error: null };

/** Asks the engine what a tool would do. The proposal is dropped as soon as the files or settings in `key` change. */
export function usePlan<Plan>(operationId: string, files: string[], key: string) {
  const [state, setState] = useState<State<Plan>>(IDLE);
  const active = useRef<string | null>(null);

  const stop = useCallback(() => {
    if (active.current) void cancelOperation(active.current).catch(() => undefined);
    active.current = null;
  }, []);

  useEffect(() => {
    let disposed = false;
    let unlisten: (() => void) | undefined;
    void listen<BridgeEvent>("bridge-event", ({ payload }) => {
      if (!active.current || payload.id !== active.current) return;
      if (payload.type === "progress") setState((current) => ({ ...current, progress: Number(payload.value || 0) }));
      if (payload.type === "result" && payload.ok) {
        active.current = null;
        setState({ plan: payload.plan as Plan, running: false, progress: 100, error: null });
      }
      if (payload.type === "error") {
        active.current = null;
        setState({ ...IDLE, error: String(payload.reason || "") });
      }
    }).then((cleanup) => { if (disposed) cleanup(); else unlisten = cleanup; });
    return () => { disposed = true; unlisten?.(); stop(); };
  }, [stop]);

  const scope = `${operationId}\n${files.join("\n")}\n${key}`;
  useEffect(() => { stop(); setState(IDLE); }, [scope, stop]);

  const start = useCallback(async (parameters: Record<string, unknown> = {}) => {
    stop();
    const id = createRequestId("plan");
    active.current = id;
    setState({ ...IDLE, running: true });
    try {
      await requestPlan(id, operationId, files, parameters);
    } catch (reason) {
      if (active.current !== id) return;
      active.current = null;
      setState({ ...IDLE, error: reason instanceof Error ? reason.message : String(reason) });
    }
  // `scope` stands for the files, whose array may be a new one with the same contents.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [scope, stop]);

  const cancel = useCallback(() => { stop(); setState(IDLE); }, [stop]);
  return { ...state, start, cancel };
}
