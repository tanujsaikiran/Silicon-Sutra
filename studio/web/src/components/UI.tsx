import { useEffect, useState } from "react";
import type { ButtonHTMLAttributes, HTMLAttributes, ReactNode } from "react";
import { createPortal } from "react-dom";
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  Copy,
  Info,
  Loader2,
  X,
  XCircle,
} from "lucide-react";
import { ACTIVE_STATUSES, QA_TONE, STATUS_META, stageProgress } from "../lib/format";
import { errorMessage, post } from "../lib/api";
import { useStudio } from "../state/StudioContext";

// --- Button -------------------------------------------------------------------------

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "ghost" | "soft" | "yellow" | "danger" | "outline";
  size?: "sm" | "md" | "lg";
  loading?: boolean;
  icon?: ReactNode;
  block?: boolean;
};

export function Button({
  variant = "ghost",
  size = "md",
  loading = false,
  icon,
  block = false,
  className = "",
  children,
  disabled,
  ...rest
}: ButtonProps) {
  const classes = ["btn", `btn-${variant}`, size !== "md" ? `btn-${size}` : "", block ? "btn-block" : "", className]
    .filter(Boolean)
    .join(" ");
  return (
    <button className={classes} disabled={disabled || loading} {...rest}>
      {loading ? <Loader2 size={16} className="spin" /> : icon}
      {children !== undefined && children !== null && <span>{children}</span>}
    </button>
  );
}

// --- Pills / badges -----------------------------------------------------------------

export function Pill({
  tone = "muted",
  children,
  icon,
  className = "",
  title,
}: {
  tone?: string;
  children: ReactNode;
  icon?: ReactNode;
  className?: string;
  title?: string;
}) {
  return (
    <span className={`pill pill-${tone} ${className}`} title={title}>
      {icon}
      {children}
    </span>
  );
}

export function StatusPill({ status, label }: { status?: string | null; label?: string }) {
  const meta = STATUS_META[status || ""] || { label: status || "Unknown", tone: "muted" as const };
  return (
    <Pill tone={meta.tone}>
      <span className="pill-dot" />
      {label || meta.label}
    </Pill>
  );
}

export function QaPill({ status }: { status?: string | null }) {
  const key = status || "pending";
  const labels: Record<string, string> = {
    pass: "QA passed",
    warn: "QA warnings",
    fail: "QA failed",
    pending: "QA pending",
    skip: "Skipped",
    not_run: "QA not run",
  };
  return (
    <Pill tone={QA_TONE[key] || "muted"}>
      {key === "pass" ? <CheckCircle2 size={12} /> : key === "fail" ? <XCircle size={12} /> : key === "warn" ? <AlertTriangle size={12} /> : null}
      {labels[key] || key}
    </Pill>
  );
}

// --- Surfaces -------------------------------------------------------------------------

export function Card({
  children,
  className = "",
  ...rest
}: { children: ReactNode; className?: string } & HTMLAttributes<HTMLDivElement>) {
  return (
    <div className={`card ${className}`} {...rest}>
      {children}
    </div>
  );
}

export function CardHead({
  title,
  sub,
  icon,
  right,
}: {
  title: ReactNode;
  sub?: ReactNode;
  icon?: ReactNode;
  right?: ReactNode;
}) {
  return (
    <div className="card-head">
      <div className="card-head-left">
        {icon && <span className="card-head-icon">{icon}</span>}
        <div>
          <div className="card-title">{title}</div>
          {sub && <div className="card-sub">{sub}</div>}
        </div>
      </div>
      {right && <div className="card-head-right">{right}</div>}
    </div>
  );
}

export function SectionTitle({
  eyebrow,
  title,
  sub,
  right,
}: {
  eyebrow?: string;
  title: string;
  sub?: ReactNode;
  right?: ReactNode;
}) {
  return (
    <div className="page-head">
      <div>
        {eyebrow && <div className="eyebrow">{eyebrow}</div>}
        <h1 className="page-title">{title}</h1>
        {sub && <div className="page-sub">{sub}</div>}
      </div>
      {right && <div className="page-head-actions">{right}</div>}
    </div>
  );
}

export function Spinner({ size = 16 }: { size?: number }) {
  return <Loader2 size={size} className="spin" />;
}

export function LoadingBlock({ label = "Loading…" }: { label?: string }) {
  return (
    <div className="loading-block">
      <Spinner size={20} />
      <span>{label}</span>
    </div>
  );
}

export function ErrorBlock({ message, title = "Something went wrong", action }: { message: string; title?: string; action?: ReactNode }) {
  return (
    <div className="error-block card">
      <div className="error-icon">
        <AlertTriangle size={20} />
      </div>
      <div>
        <div className="error-title">{title}</div>
        <div className="error-text">{message}</div>
        {action && <div className="error-action">{action}</div>}
      </div>
    </div>
  );
}

export function EmptyState({
  icon,
  title,
  text,
  action,
}: {
  icon?: ReactNode;
  title: string;
  text?: ReactNode;
  action?: ReactNode;
}) {
  return (
    <div className="empty-state">
      {icon && <div className="empty-icon">{icon}</div>}
      <div className="empty-title">{title}</div>
      {text && <div className="empty-text">{text}</div>}
      {action && <div className="empty-action">{action}</div>}
    </div>
  );
}

// --- Progress -------------------------------------------------------------------------

export function Progress({ value, tone = "cyan" }: { value: number; tone?: string }) {
  const pct = Math.max(0, Math.min(100, Number(value) || 0));
  return (
    <div className="progress" role="progressbar" aria-valuenow={pct} aria-valuemin={0} aria-valuemax={100}>
      <div className={`progress-fill progress-${tone}`} style={{ width: `${pct}%` }} />
    </div>
  );
}

export function StageBanner({ project, message }: { project: any; message?: string }) {
  const status = project?.status;
  const pendingJob = (project?.jobs || []).find((job: any) => job.status === "queued" || job.status === "running");
  const active = ACTIVE_STATUSES.has(status) || Boolean(pendingJob);
  const [stopRequested, setStopRequested] = useState(false);
  const { toast } = useStudio();

  useEffect(() => {
    if (!active) setStopRequested(false);
  }, [active]);

  if (!active) return null;
  const meta = STATUS_META[status] || { label: status, tone: "blue" };
  const pct = ACTIVE_STATUSES.has(status) ? stageProgress(project) : Number(pendingJob?.progress || 0);
  const title = ACTIVE_STATUSES.has(status)
    ? message || meta.label
    : pendingJob?.status === "queued"
      ? "Queued for production"
      : "Starting production";
  const stop = async () => {
    setStopRequested(true);
    try {
      await post(`/api/projects/${project.id}/stop`, {});
      toast("Stop requested — the current operation will finish before the project stops", "info");
    } catch (error) {
      setStopRequested(false);
      toast(errorMessage(error), "error");
    }
  };

  return (
    <div className="stage-banner">
      <div className="stage-banner-top">
        <div className="stage-banner-left">
          <Spinner size={18} />
          <div>
            <div className="stage-banner-title">{title}</div>
            <div className="stage-banner-msg">{project?.stage_message || pendingJob?.message || "Working…"}</div>
          </div>
        </div>
        <div className="stage-banner-actions">
          <div className="stage-banner-pct">{pct}%</div>
          <Button
            variant="danger"
            size="sm"
            loading={stopRequested}
            disabled={stopRequested}
            onClick={stop}
          >
            Stop project
          </Button>
        </div>
      </div>
      <Progress value={pct} tone="cyan" />
    </div>
  );
}

export function ScoreRing({ score, size = 68, label }: { score?: number | null; size?: number; label?: string }) {
  const value = Math.max(0, Math.min(100, Number(score || 0)));
  const stroke = 6;
  const radius = (size - stroke) / 2;
  const circumference = 2 * Math.PI * radius;
  const color = value >= 85 ? "var(--green)" : value >= 65 ? "var(--yellow)" : "var(--red)";
  return (
    <div className="score-ring" style={{ width: size, height: size }} title={label || `QA score ${value}`}>
      <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`}>
        <circle cx={size / 2} cy={size / 2} r={radius} fill="none" stroke="rgba(126,166,255,.14)" strokeWidth={stroke} />
        <circle
          cx={size / 2}
          cy={size / 2}
          r={radius}
          fill="none"
          stroke={color}
          strokeWidth={stroke}
          strokeLinecap="round"
          strokeDasharray={`${(circumference * value) / 100} ${circumference}`}
          transform={`rotate(-90 ${size / 2} ${size / 2})`}
        />
      </svg>
      <div className="score-ring-value" style={{ color }}>
        {score === null || score === undefined ? "—" : Math.round(value)}
      </div>
    </div>
  );
}

// --- Controls ---------------------------------------------------------------------------

export function Segmented<T extends string>({
  options,
  value,
  onChange,
  className = "",
}: {
  options: { value: T; label: ReactNode; title?: string; disabled?: boolean }[];
  value: T;
  onChange: (value: T) => void;
  className?: string;
}) {
  return (
    <div className={`seg ${className}`} role="tablist">
      {options.map((option) => (
        <button
          key={option.value}
          type="button"
          role="tab"
          aria-selected={option.value === value}
          title={option.title}
          disabled={option.disabled}
          className={option.value === value ? "active" : ""}
          onClick={() => onChange(option.value)}
        >
          {option.label}
        </button>
      ))}
    </div>
  );
}

export function Switch({
  checked,
  onChange,
  label,
  hint,
  disabled,
}: {
  checked: boolean;
  onChange: (checked: boolean) => void;
  label: ReactNode;
  hint?: ReactNode;
  disabled?: boolean;
}) {
  return (
    <label className={`switch-row ${disabled ? "disabled" : ""}`}>
      <div>
        <div className="switch-label">{label}</div>
        {hint && <div className="switch-hint">{hint}</div>}
      </div>
      <button
        type="button"
        role="switch"
        aria-checked={checked}
        disabled={disabled}
        className={`switch ${checked ? "on" : ""}`}
        onClick={() => onChange(!checked)}
      >
        <span className="switch-thumb" />
      </button>
    </label>
  );
}

export function CopyButton({ text, label = "Copy", className = "btn btn-ghost btn-sm" }: { text: string; label?: string; className?: string }) {
  const { toast } = useStudio();
  const [copied, setCopied] = useState(false);
  useEffect(() => {
    if (!copied) return;
    const timer = window.setTimeout(() => setCopied(false), 1800);
    return () => window.clearTimeout(timer);
  }, [copied]);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
    } catch {
      toast("Clipboard is unavailable in this browser", "error");
    }
  };
  return (
    <button type="button" className={className} onClick={copy}>
      {copied ? <Check size={14} /> : <Copy size={14} />}
      <span>{copied ? "Copied" : label}</span>
    </button>
  );
}

// --- Modal ---------------------------------------------------------------------------------

export function Modal({
  open,
  onClose,
  title,
  subtitle,
  children,
  footer,
  wide = false,
}: {
  open: boolean;
  onClose: () => void;
  title: ReactNode;
  subtitle?: ReactNode;
  children: ReactNode;
  footer?: ReactNode;
  wide?: boolean;
}) {
  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKey);
    const previous = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      document.removeEventListener("keydown", onKey);
      document.body.style.overflow = previous;
    };
  }, [open, onClose]);

  if (!open) return null;
  return createPortal(
    <div className="modal-backdrop" onMouseDown={(event) => event.target === event.currentTarget && onClose()}>
      <div className={`modal ${wide ? "modal-wide" : ""}`} role="dialog" aria-modal="true">
        <div className="modal-head">
          <div>
            <div className="modal-title">{title}</div>
            {subtitle && <div className="modal-sub">{subtitle}</div>}
          </div>
          <button type="button" className="icon-btn" onClick={onClose} aria-label="Close">
            <X size={18} />
          </button>
        </div>
        <div className="modal-body">{children}</div>
        {footer && <div className="modal-foot">{footer}</div>}
      </div>
    </div>,
    document.body,
  );
}

// --- Toasts ---------------------------------------------------------------------------------

export function ToastHost() {
  const { toasts, dismissToast } = useStudio();
  if (!toasts.length) return null;
  return createPortal(
    <div className="toast-host" aria-live="polite">
      {toasts.map((item) => (
        <div key={item.id} className={`toast toast-${item.kind}`}>
          <span className="toast-icon">
            {item.kind === "success" ? <CheckCircle2 size={17} /> : item.kind === "error" ? <AlertTriangle size={17} /> : <Info size={17} />}
          </span>
          <span className="toast-text">{item.message}</span>
          <button type="button" className="toast-close" onClick={() => dismissToast(item.id)} aria-label="Dismiss">
            <X size={14} />
          </button>
        </div>
      ))}
    </div>,
    document.body,
  );
}

// --- Misc ------------------------------------------------------------------------------------

export function Meter({ label, value, max = 100, tone = "cyan" }: { label: ReactNode; value: number; max?: number; tone?: string }) {
  const pct = Math.max(0, Math.min(100, (Number(value) / max) * 100));
  return (
    <div className="meter">
      <div className="meter-top">
        <span>{label}</span>
        <span className="meter-value">{Math.round(Number(value) || 0)}</span>
      </div>
      <Progress value={pct} tone={tone} />
    </div>
  );
}

export function IconButton({
  label,
  children,
  className = "",
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { label: string; children: ReactNode }) {
  return (
    <button type="button" className={`icon-btn ${className}`} aria-label={label} title={label} {...rest}>
      {children}
    </button>
  );
}
