import {
  Toast,
  ToastBody,
  ToastTitle,
  useToastController,
} from "@fluentui/react-components";
import { createContext, useCallback, useContext, useEffect, useRef, useState } from "react";
import type { LiveStatus, Me } from "../contracts";
import { errorMessage, type StudioConfig } from "./api";

export const TOASTER_ID = "studio-toaster";

export interface Session {
  me: Me | null;
  config: StudioConfig | null;
  live: LiveStatus | null;
  liveError: string | null;
  refreshLive: () => void;
  isOperator: boolean;
}

export const SessionContext = createContext<Session>({
  me: null,
  config: null,
  live: null,
  liveError: null,
  refreshLive: () => undefined,
  isOperator: false,
});

export const useSession = () => useContext(SessionContext);

/** True while a featured or live day is open (or waiting for a human approval). */
export function dayIsOpen(live: LiveStatus | null): boolean {
  return !!live?.date && (live.status === "open" || live.status === "awaiting_approval");
}

/** Poll `fn` every `ms` (no overlapping calls); pass `ms = 0` to load once. */
export function usePoll<T>(fn: () => Promise<T>, ms: number, deps: unknown[] = []) {
  const [data, setData] = useState<T | undefined>(undefined);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [nonce, setNonce] = useState(0);
  const fnRef = useRef(fn);
  fnRef.current = fn;

  useEffect(() => {
    let alive = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const tick = async () => {
      try {
        const value = await fnRef.current();
        if (!alive) return;
        setData(value);
        setError(null);
      } catch (e) {
        if (alive) setError(errorMessage(e));
      } finally {
        if (alive) {
          setLoading(false);
          if (ms > 0) timer = setTimeout(tick, document.hidden ? ms * 4 : ms);
        }
      }
    };
    setLoading(true);
    void tick();
    return () => {
      alive = false;
      if (timer) clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ms, nonce, ...deps]);

  const reload = useCallback(() => setNonce((n) => n + 1), []);
  return { data, error, loading, reload, setData };
}

export function useNotify() {
  const { dispatchToast } = useToastController(TOASTER_ID);
  return {
    ok: (title: string, body?: string) =>
      dispatchToast(
        <Toast>
          <ToastTitle>{title}</ToastTitle>
          {body && <ToastBody>{body}</ToastBody>}
        </Toast>,
        { intent: "success", timeout: 4000 },
      ),
    fail: (title: string, e: unknown) =>
      dispatchToast(
        <Toast>
          <ToastTitle>{title}</ToastTitle>
          <ToastBody>{errorMessage(e)}</ToastBody>
        </Toast>,
        { intent: "error", timeout: 8000 },
      ),
  };
}

/** Run an API action with a busy flag and success/error toasts. Resolves to undefined on failure. */
export function useAction() {
  const notify = useNotify();
  const [busy, setBusy] = useState<string | null>(null);
  const run = useCallback(
    async <T,>(key: string, fn: () => Promise<T>, success?: string | ((r: T) => string)): Promise<T | undefined> => {
      setBusy(key);
      try {
        const r = await fn();
        if (success) notify.ok(typeof success === "function" ? success(r) : success);
        return r;
      } catch (e) {
        notify.fail(`${key} failed`, e);
        return undefined;
      } finally {
        setBusy(null);
      }
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [],
  );
  return { busy, run };
}
