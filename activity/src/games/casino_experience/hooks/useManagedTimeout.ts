import { useCallback, useEffect, useRef } from "react";

/** setTimeout that is cancelled when the component unmounts.
 *
 *  The casino HUD fires a lot of "clear this notice in 3s" timers from event
 *  handlers and socket callbacks, none of which sit in a useEffect with a
 *  cleanup. Bare window.setTimeout there keeps the component's closure — and
 *  through it sceneRef and the whole disposed CasinoScene — reachable until the
 *  timer fires, and then calls setState on an unmounted tree. React 18 dropped
 *  the warning for that, which makes it quiet rather than harmless.
 *
 *  Returns a stable scheduler, so it's safe in dependency arrays. The returned
 *  id can be passed to window.clearTimeout for timers that need cancelling
 *  early (the zone-alarm end timer does this). */
export function useManagedTimeout(): (fn: () => void, ms: number) => number {
  const ids = useRef<Set<number>>(new Set());

  useEffect(() => () => {
    for (const id of ids.current) window.clearTimeout(id);
    ids.current.clear();
  }, []);

  return useCallback((fn: () => void, ms: number) => {
    const id = window.setTimeout(() => {
      ids.current.delete(id);
      fn();
    }, ms);
    ids.current.add(id);
    return id;
  }, []);
}
