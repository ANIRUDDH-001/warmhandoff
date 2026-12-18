import { useCallback, useEffect, useRef } from "react";

/** The loader returns the next interval. All refreshes share one in-flight request. */
export function usePolling(load: (signal: AbortSignal) => Promise<number>, enabled = true, key?: string) {
  const refresh = useRef<() => void>(() => {});
  const latest = useRef(load);
  latest.current = load;
  useEffect(() => {
    if (!enabled) return;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let controller: AbortController | undefined;
    let stopped = false;
    let failures = 0;
    let pending = false;
    const run = async () => {
      clearTimeout(timer);
      if (stopped || document.hidden || !navigator.onLine) return;
      if (controller) { pending = true; return; }
      controller = new AbortController();
      let interval = 4000;
      try {
        interval = await latest.current(controller.signal);
        failures = 0;
      } catch {
        failures++;
        interval = Math.min(60000, 2000 * 2 ** Math.min(failures, 5)) + Math.random() * 500;
      } finally {
        controller = undefined;
        if (!stopped) {
          timer = setTimeout(run, pending ? 0 : interval);
          pending = false;
        }
      }
    };
    refresh.current = () => { void run(); };
    const resume = () => { if (!document.hidden && navigator.onLine) void run(); };
    document.addEventListener("visibilitychange", resume);
    window.addEventListener("focus", resume);
    window.addEventListener("online", resume);
    void run();
    return () => {
      stopped = true;
      clearTimeout(timer);
      controller?.abort();
      refresh.current = () => {};
      document.removeEventListener("visibilitychange", resume);
      window.removeEventListener("focus", resume);
      window.removeEventListener("online", resume);
    };
  }, [enabled, key]);
  return useCallback(() => refresh.current(), []);
}
