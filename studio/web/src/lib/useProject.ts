import { useCallback, useEffect, useState } from "react";
import { errorMessage, get } from "./api";

export function useProject(projectId?: string) {
  const [project, setProject] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    if (!projectId) return;
    try {
      const data = await get(`/api/projects/${projectId}`);
      setProject(data.project);
      setError(null);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  useEffect(() => {
    setProject(null);
    setLoading(true);
    setError(null);
    refresh();
    const timer = window.setInterval(() => {
      if (!document.hidden && projectId) refresh();
    }, 1500);
    return () => window.clearInterval(timer);
  }, [projectId, refresh]);

  return { project, loading, error, refresh, setProject };
}

export function usePoll(fn: () => void | Promise<void>, intervalMs: number, active = true) {
  useEffect(() => {
    if (!active) return;
    fn();
    const timer = window.setInterval(() => {
      if (!document.hidden) fn();
    }, intervalMs);
    return () => window.clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active, intervalMs, fn]);
}
