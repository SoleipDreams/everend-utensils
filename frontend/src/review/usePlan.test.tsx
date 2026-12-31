// @vitest-environment jsdom
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { act, cleanup, renderHook, waitFor } from "@testing-library/react";
import { usePlan } from "./usePlan";

const bridge = vi.hoisted(() => ({ emit: (_payload: unknown) => {}, requestPlan: vi.fn(), cancelOperation: vi.fn() }));
vi.mock("@tauri-apps/api/event", () => ({ listen: async (_name: string, handler: (event: unknown) => void) => { bridge.emit = (payload) => handler({ payload }); return () => {}; } }));
vi.mock("../bridge", () => ({ createRequestId: () => `plan-${bridge.requestPlan.mock.calls.length + 1}`, requestPlan: bridge.requestPlan, cancelOperation: bridge.cancelOperation }));

beforeEach(() => { bridge.requestPlan.mockReset().mockResolvedValue({ ok: true }); bridge.cancelOperation.mockReset().mockResolvedValue({ ok: true }); });
afterEach(cleanup);

it("keeps the proposal only while the files and settings are the same", async () => {
  const { result, rerender } = renderHook(({ files }) => usePlan<{ found: number }>("tool", files, ""), { initialProps: { files: ["a.pdf"] } });
  await act(async () => { await result.current.start({ x: 1 }); });
  expect(bridge.requestPlan).toHaveBeenCalledWith("plan-1", "tool", ["a.pdf"], { x: 1 });
  act(() => bridge.emit({ id: "plan-1", type: "progress", value: 40 }));
  expect(result.current).toMatchObject({ running: true, progress: 40 });
  act(() => bridge.emit({ id: "plan-1", type: "result", ok: true, plan: { found: 3 } }));
  expect(result.current).toMatchObject({ running: false, plan: { found: 3 } });
  rerender({ files: ["a.pdf"] });
  expect(result.current.plan).toEqual({ found: 3 });
  rerender({ files: ["b.pdf"] });
  await waitFor(() => expect(result.current.plan).toBeNull());
});

it("cancels the analysis in progress and ignores its late answer", async () => {
  const { result, rerender } = renderHook(({ key }) => usePlan("tool", ["a.pdf"], key), { initialProps: { key: "1" } });
  await act(async () => { await result.current.start(); });
  rerender({ key: "2" });
  expect(bridge.cancelOperation).toHaveBeenCalledWith("plan-1");
  act(() => bridge.emit({ id: "plan-1", type: "result", ok: true, plan: {} }));
  expect(result.current).toMatchObject({ running: false, plan: null });
});
