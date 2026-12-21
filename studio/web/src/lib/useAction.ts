import { useCallback, useState } from "react";
import { errorMessage, get } from "./api";
import { useStudio } from "../state/StudioContext";

/** Runs a short user-triggered request, surfaces failures as toasts and tracks a busy key. */
export function useAction() {
  const { toast } = useStudio();
  const [busy, setBusy] = useState<string | null>(null);

  const run = useCallback(
    async <T,>(key: string, task: () => Promise<T>, success?: string): Promise<T | null> => {
      setBusy(key);
      try {
        const result = await task();
        if (success) toast(success, "success");
        return result;
      } catch (err) {
        toast(errorMessage(err), "error");
        return null;
      } finally {
        setBusy((current) => (current === key ? null : current));
      }
    },
    [toast],
  );

  return { busy, run, isBusy: (key: string) => busy === key };
}

/** Polls a background job until it finishes; resolves with the final job or rejects on failure. */
export async function waitForJob(jobId: string, onTick?: (job: any) => void, timeoutMs = 15 * 60 * 1000): Promise<any> {
  const started = Date.now();
  for (;;) {
    const data = await get(`/api/jobs/${jobId}`);
    const job = data.job;
    onTick?.(job);
    if (job.status === "done") return job;
    if (job.status === "cancelled") throw new Error("Job stopped by user");
    if (job.status === "failed") throw new Error(job.error || "Background job failed");
    if (Date.now() - started > timeoutMs) throw new Error("Timed out waiting for the background job");
    await new Promise((resolve) => window.setTimeout(resolve, 900));
  }
}
