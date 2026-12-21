import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";
import { get } from "../lib/api";

export interface ToastItem {
  id: number;
  kind: "success" | "error" | "info";
  message: string;
}

interface StudioContextValue {
  config: any;
  settings: any;
  metaLoading: boolean;
  refreshMeta: () => Promise<void>;
  applySettings: (settings: any) => void;
  toasts: ToastItem[];
  toast: (message: string, kind?: ToastItem["kind"]) => void;
  dismissToast: (id: number) => void;
  lastProjectId: string;
  rememberProject: (id: string) => void;
}

const StudioContext = createContext<StudioContextValue | null>(null);

export function StudioProvider({ children }: { children: ReactNode }) {
  const [config, setConfig] = useState<any>({ channel: "Silicon Sutra", version: "2.0.0", providers: {} });
  const [settings, setSettings] = useState<any>({});
  const [metaLoading, setMetaLoading] = useState(true);
  const [toasts, setToasts] = useState<ToastItem[]>([]);
  const [lastProjectId, setLastProjectId] = useState<string>(() => {
    try {
      return localStorage.getItem("sutra.lastProject") || "";
    } catch {
      return "";
    }
  });
  const toastId = useRef(1);
  const timers = useRef<Record<number, number>>({});

  const dismissToast = useCallback((id: number) => {
    setToasts((items) => items.filter((item) => item.id !== id));
    const timer = timers.current[id];
    if (timer) {
      window.clearTimeout(timer);
      delete timers.current[id];
    }
  }, []);

  const toast = useCallback(
    (message: string, kind: ToastItem["kind"] = "info") => {
      const id = toastId.current++;
      setToasts((items) => [...items.slice(-3), { id, kind, message }]);
      timers.current[id] = window.setTimeout(() => {
        setToasts((items) => items.filter((item) => item.id !== id));
        delete timers.current[id];
      }, kind === "error" ? 7000 : 4200);
    },
    [],
  );

  const refreshMeta = useCallback(async () => {
    try {
      const [cfg, st] = await Promise.all([get("/api/config"), get("/api/settings")]);
      setConfig(cfg);
      setSettings(st.settings || {});
    } catch {
      // The shell still renders; pages surface their own connection errors.
    } finally {
      setMetaLoading(false);
    }
  }, []);

  useEffect(() => {
    refreshMeta();
    return () => {
      Object.values(timers.current).forEach((timer) => window.clearTimeout(timer));
    };
  }, [refreshMeta]);

  const applySettings = useCallback((next: any) => setSettings(next || {}), []);

  const rememberProject = useCallback((id: string) => {
    if (!id) return;
    setLastProjectId(id);
    try {
      localStorage.setItem("sutra.lastProject", id);
    } catch {
      // ignore storage failures
    }
  }, []);

  const value = useMemo(
    () => ({
      config,
      settings,
      metaLoading,
      refreshMeta,
      applySettings,
      toasts,
      toast,
      dismissToast,
      lastProjectId,
      rememberProject,
    }),
    [config, settings, metaLoading, refreshMeta, applySettings, toasts, toast, dismissToast, lastProjectId, rememberProject],
  );

  return <StudioContext.Provider value={value}>{children}</StudioContext.Provider>;
}

export function useStudio(): StudioContextValue {
  const context = useContext(StudioContext);
  if (!context) throw new Error("useStudio must be used inside StudioProvider");
  return context;
}
