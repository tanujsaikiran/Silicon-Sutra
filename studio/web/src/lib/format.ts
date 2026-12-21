export type Tone = "cyan" | "blue" | "yellow" | "green" | "red" | "muted" | "violet" | "orange";

export const STATUS_META: Record<string, { label: string; tone: Tone }> = {
  draft: { label: "Draft", tone: "muted" },
  researching: { label: "Researching", tone: "blue" },
  researched: { label: "Researched", tone: "cyan" },
  scripting: { label: "Writing script", tone: "blue" },
  script_ready: { label: "Script ready", tone: "cyan" },
  auditing: { label: "Fact-checking", tone: "blue" },
  searching: { label: "Searching visuals", tone: "blue" },
  storyboard_ready: { label: "Storyboard review", tone: "cyan" },
  approved: { label: "Approved", tone: "yellow" },
  voicing: { label: "Synthesizing voice", tone: "blue" },
  timeline_ready: { label: "Timeline ready", tone: "cyan" },
  rendering: { label: "Rendering", tone: "blue" },
  qa_pending: { label: "QA pending", tone: "muted" },
  qa: { label: "Running QA", tone: "blue" },
  ready: { label: "Ready", tone: "green" },
  qa_failed: { label: "Needs attention", tone: "red" },
  failed: { label: "Failed", tone: "red" },
  stopped: { label: "Stopped", tone: "muted" },
};

export const ACTIVE_STATUSES = new Set([
  "researching",
  "scripting",
  "auditing",
  "searching",
  "voicing",
  "rendering",
  "qa",
  "qa_pending",
]);

export const QA_TONE: Record<string, Tone> = {
  pass: "green",
  warn: "yellow",
  fail: "red",
  skip: "muted",
  pending: "muted",
};

export const PROVIDER_LABEL: Record<string, string> = {
  pixabay: "Pixabay",
  pexels: "Pexels",
  local: "Local library",
  silicon_sutra: "Silicon Sutra original",
  gemini: "Gemini AI",
};

export const VISUAL_TYPES: Record<string, string> = {
  stock_video: "Stock video",
  photograph: "Photograph",
  chart: "Chart",
  map: "Map",
  illustration: "Illustration",
  motion_graphic: "Motion graphic",
  split_screen: "Split screen",
};

export const CAMERA_MOTIONS = [
  ["slow_push", "Slow push in"],
  ["slow_pull", "Slow pull out"],
  ["pan_left", "Pan left"],
  ["pan_right", "Pan right"],
  ["tilt_up", "Tilt up"],
  ["tilt_down", "Tilt down"],
  ["static", "Static (subtle)"],
] as const;

export const TRANSITIONS = [
  ["fade", "Fade"],
  ["slide", "Slide"],
  ["none", "Hard cut"],
] as const;

export const PLATFORM_LABEL: Record<string, string> = {
  instagram: "Instagram",
  youtube: "YouTube",
  rumble: "Rumble",
  tiktok: "TikTok",
};

export function clock(seconds?: number | null): string {
  const value = Math.max(0, Number(seconds || 0));
  const total = Math.floor(value);
  const m = Math.floor(total / 60);
  const s = total % 60;
  const tenths = Math.floor((value - total) * 10);
  if (m > 0) return `${m}:${String(s).padStart(2, "0")}`;
  return `${s}.${tenths}s`;
}

export function secondsText(seconds?: number | null, digits = 1): string {
  if (seconds === null || seconds === undefined || Number.isNaN(Number(seconds))) return "—";
  return `${Number(seconds).toFixed(digits)}s`;
}

export function fmtBytes(bytes?: number | null): string {
  const value = Number(bytes || 0);
  if (!value) return "0 MB";
  if (value >= 1e9) return `${(value / 1e9).toFixed(2)} GB`;
  if (value >= 1e6) return `${(value / 1e6).toFixed(1)} MB`;
  if (value >= 1e3) return `${(value / 1e3).toFixed(0)} KB`;
  return `${value} B`;
}

export function timeAgo(value?: string | number | null): string {
  if (!value) return "—";
  const ms = typeof value === "number" ? (value > 1e12 ? value : value * 1000) : Date.parse(value);
  if (!ms || Number.isNaN(ms)) return "—";
  const diff = Math.max(0, Date.now() - ms);
  const mins = Math.floor(diff / 60000);
  if (mins < 1) return "just now";
  if (mins < 60) return `${mins}m ago`;
  const hours = Math.floor(mins / 60);
  if (hours < 24) return `${hours}h ago`;
  const days = Math.floor(hours / 24);
  if (days < 30) return `${days}d ago`;
  return new Date(ms).toLocaleDateString();
}

export function fmtDateTime(value?: string | number | null): string {
  if (!value) return "—";
  const ms = typeof value === "number" ? (value > 1e12 ? value : value * 1000) : Date.parse(value);
  if (!ms || Number.isNaN(ms)) return "—";
  return new Date(ms).toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function fmtDim(width?: number | null, height?: number | null): string {
  if (!width || !height) return "—";
  return `${width}×${height}`;
}

export function aspectFor(width?: number | null, height?: number | null): string {
  if (!width || !height) return "—";
  const ratio = width / height;
  if (ratio < 0.7) return "9:16";
  if (ratio > 1.3) return "16:9";
  if (Math.abs(ratio - 1) < 0.06) return "1:1";
  return `${ratio.toFixed(2)}:1`;
}

export function shortUrl(url?: string | null, max = 46): string {
  if (!url) return "";
  try {
    const parsed = new URL(url);
    const text = parsed.hostname.replace(/^www\./, "") + parsed.pathname;
    return text.length > max ? `${text.slice(0, max - 1)}…` : text;
  } catch {
    return url.length > max ? `${url.slice(0, max - 1)}…` : url;
  }
}

export function titleCase(value?: string | null): string {
  return String(value || "")
    .replace(/[_-]+/g, " ")
    .replace(/\b\w/g, (c) => c.toUpperCase());
}

// --- Pipeline ---------------------------------------------------------------------

export type StepState = "done" | "current" | "pending" | "failed";

export const PIPELINE: { id: string; label: string; screen: string; detail: string }[] = [
  { id: "research", label: "Research", screen: "script", detail: "Sources + factual brief" },
  { id: "script", label: "Script", screen: "script", detail: "Narration + scene plan" },
  { id: "visuals", label: "Visuals", screen: "storyboard", detail: "Search, score & select" },
  { id: "approve", label: "Approve", screen: "storyboard", detail: "Storyboard review gate" },
  { id: "voice", label: "Voice", screen: "voice", detail: "Locked clone + word timing" },
  { id: "timeline", label: "Timeline", screen: "timeline", detail: "Scene timing & tracks" },
  { id: "render", label: "Render", screen: "render", detail: "FFmpeg composition" },
  { id: "qa", label: "QA", screen: "render", detail: "Automated checks + repair" },
  { id: "export", label: "Export", screen: "export", detail: "Publishing pack" },
];

export function hasSelectedVisual(scene: any): boolean {
  return Boolean(scene?.visual?.selected?.asset_id);
}

export function isVoiced(scene: any): boolean {
  if (!scene) return false;
  if (typeof scene.has_voice === "boolean") return scene.has_voice;
  return Boolean(scene.voice?.path || scene.voice?.duration);
}

export function stepStates(project: any): Record<string, StepState> {
  const scenes: any[] = project?.scenes || [];
  const done: Record<string, boolean> = {
    research: Boolean(project?.research),
    script: Boolean(project?.script) && scenes.length > 0,
    visuals: scenes.length > 0 && scenes.every(hasSelectedVisual),
    approve: Boolean(project?.approval?.approved),
    voice: scenes.length > 0 && scenes.every(isVoiced),
    timeline: Boolean(project?.timeline) && scenes.length > 0 && scenes.every(isVoiced),
    render: Boolean(project?.render),
    qa: Boolean(project?.qa),
    export: Boolean(project?.export),
  };
  const failed = project?.qa?.status === "fail";
  const states: Record<string, StepState> = {};
  let currentAssigned = false;
  for (const step of PIPELINE) {
    if (step.id === "qa" && failed) {
      states[step.id] = "failed";
      continue;
    }
    if (step.id === "export" && failed) {
      states[step.id] = "pending";
      continue;
    }
    if (done[step.id]) {
      states[step.id] = "done";
    } else if (!currentAssigned) {
      states[step.id] = "current";
      currentAssigned = true;
    } else {
      states[step.id] = "pending";
    }
  }
  return states;
}

export function nextStep(project: any): { id: string; label: string; screen: string } | null {
  const states = stepStates(project);
  const labels: Record<string, string> = {
    research: "Run research",
    script: "Write the script",
    visuals: "Search visuals",
    approve: "Review storyboard",
    voice: "Synthesize voice",
    timeline: "Review timeline",
    render: "Render video",
    qa: "Review QA report",
    export: "Prepare export",
  };
  for (const step of PIPELINE) {
    if (states[step.id] === "current" || states[step.id] === "failed") {
      return { id: step.id, label: labels[step.id] || step.label, screen: step.screen };
    }
  }
  return null;
}

export function qaScoreTone(score?: number | null): Tone {
  if (score === null || score === undefined) return "muted";
  if (score >= 85) return "green";
  if (score >= 65) return "yellow";
  return "red";
}

export function stageProgress(project: any): number {
  const value = Number(project?.progress);
  if (!Number.isFinite(value)) return 0;
  return Math.max(0, Math.min(100, value));
}
