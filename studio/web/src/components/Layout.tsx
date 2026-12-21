import { useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";
import { Link, NavLink, useLocation, useNavigate } from "react-router-dom";
import {
  Activity,
  Clapperboard,
  FileText,
  Film,
  LayoutDashboard,
  Library,
  Menu,
  Mic,
  MonitorPlay,
  Plus,
  Send,
  Settings,
  Sparkles,
  X,
} from "lucide-react";
import { get } from "../lib/api";
import { useStudio } from "../state/StudioContext";

type NavItem = {
  label: string;
  icon: any;
  to?: string;
  screen?: string;
  end?: boolean;
  badge?: string;
};

const SECTIONS: { title: string; items: NavItem[] }[] = [
  {
    title: "Overview",
    items: [{ label: "Dashboard", icon: LayoutDashboard, to: "/", end: true }],
  },
  {
    title: "Production",
    items: [
      { label: "Create", icon: Sparkles, to: "/create" },
      { label: "Script", icon: FileText, screen: "script" },
      { label: "Storyboard", icon: Clapperboard, screen: "storyboard" },
      { label: "Voice Studio", icon: Mic, screen: "voice" },
      { label: "Timeline", icon: Film, screen: "timeline" },
      { label: "Render & Preview", icon: MonitorPlay, screen: "render" },
      { label: "Export & Publish", icon: Send, screen: "export" },
    ],
  },
  {
    title: "Assets",
    items: [{ label: "Media Library", icon: Library, to: "/library" }],
  },
  {
    title: "System",
    items: [{ label: "Settings", icon: Settings, to: "/settings" }],
  },
];

const SCREEN_LABEL: Record<string, string> = {
  script: "Script",
  storyboard: "Storyboard",
  voice: "Voice Studio",
  timeline: "Timeline",
  render: "Render & Preview",
  export: "Export & Publish",
};

const SCREEN_ORDER = ["script", "storyboard", "voice", "timeline", "render", "export"];

export default function Layout({ children }: { children: ReactNode }) {
  const location = useLocation();
  const navigate = useNavigate();
  const { lastProjectId, rememberProject, config } = useStudio();
  const [mobileOpen, setMobileOpen] = useState(false);
  const [projects, setProjects] = useState<any[]>([]);

  const match = location.pathname.match(/^\/projects\/([^/]+)\/([^/]+)/);
  const urlProjectId = match?.[1] || "";
  const urlScreen = match?.[2] || "";
  const effectiveProjectId = urlProjectId || lastProjectId;

  useEffect(() => {
    if (urlProjectId) rememberProject(urlProjectId);
  }, [urlProjectId, rememberProject]);

  useEffect(() => {
    setMobileOpen(false);
  }, [location.pathname]);

  useEffect(() => {
    let alive = true;
    const load = async () => {
      try {
        const data = await get("/api/projects?limit=60");
        if (alive) setProjects(data.projects || []);
      } catch {
        // Sidebar switcher is non-critical.
      }
    };
    load();
    const timer = window.setInterval(() => {
      if (!document.hidden) load();
    }, 6000);
    return () => {
      alive = false;
      window.clearInterval(timer);
    };
  }, [location.pathname]);

  const hrefFor = (item: NavItem) => {
    if (item.to) return item.to;
    if (effectiveProjectId) return `/projects/${effectiveProjectId}/${item.screen}`;
    return `/create`;
  };

  const isActive = (item: NavItem) => {
    if (item.to) {
      return item.end ? location.pathname === "/" : location.pathname === item.to || location.pathname.startsWith(item.to + "/");
    }
    return urlScreen === item.screen;
  };

  const topTitle = useMemo(() => {
    if (location.pathname === "/") return "Dashboard";
    if (location.pathname.startsWith("/create")) return "Create project";
    if (location.pathname.startsWith("/library")) return "Media Library";
    if (location.pathname.startsWith("/settings")) return "Settings";
    if (urlScreen) return SCREEN_LABEL[urlScreen] || "Project";
    return "Studio";
  }, [location.pathname, urlScreen]);

  const providers = config?.providers || {};
  const providerEntries = [
    { label: "Gemini", ok: providers?.gemini?.configured, detail: providers?.gemini?.model },
    { label: "Pixabay", ok: providers?.pixabay?.configured },
    { label: "Pexels", ok: providers?.pexels?.configured },
    { label: "FFmpeg", ok: providers?.ffmpeg?.installed },
  ];

  const switchProject = (projectId: string) => {
    if (!projectId) return;
    rememberProject(projectId);
    const screen = urlScreen && SCREEN_ORDER.includes(urlScreen) ? urlScreen : "script";
    navigate(`/projects/${projectId}/${screen}`);
  };

  return (
    <div className="app-shell">
      <div className={`sidebar-backdrop ${mobileOpen ? "open" : ""}`} onClick={() => setMobileOpen(false)} />
      <aside className={`sidebar ${mobileOpen ? "open" : ""}`}>
        <div className="brand">
          <Link to="/" className="brand-link" aria-label="Silicon Sutra Studio home">
            <span className="brand-mark">
              <span className="brand-bar" />
              <span className="brand-lines">
                <i />
                <i />
                <i />
              </span>
            </span>
            <span className="brand-text">
              <strong>SILICON SUTRA</strong>
              <small>Production Studio</small>
            </span>
          </Link>
          <button type="button" className="icon-btn sidebar-close" onClick={() => setMobileOpen(false)} aria-label="Close navigation">
            <X size={18} />
          </button>
        </div>

        <nav className="nav">
          {SECTIONS.map((section) => (
            <div className="nav-section" key={section.title}>
              <div className="nav-label">{section.title}</div>
              {section.items.map((item) => {
                const Icon = item.icon;
                const active = isActive(item);
                const needsProject = Boolean(item.screen);
                return (
                  <Link
                    key={item.label}
                    to={hrefFor(item)}
                    className={`nav-item ${active ? "active" : ""} ${needsProject && !effectiveProjectId ? "needs-project" : ""}`}
                    title={needsProject && !effectiveProjectId ? "Create a project to unlock this screen" : item.label}
                  >
                    <Icon size={17} />
                    <span>{item.label}</span>
                    {needsProject && !effectiveProjectId && <span className="nav-hint">new</span>}
                  </Link>
                );
              })}
            </div>
          ))}
        </nav>

        <div className="sidebar-foot">
          <div className="voice-card">
            <div className="voice-card-top">
              <span className="voice-orb" />
              <div>
                <div className="voice-card-title">Locked voice clone</div>
                <div className="voice-card-sub">Myyownvoice · XTTS v2</div>
              </div>
            </div>
            <div className="voice-card-note">Identity preserved from the original voice reference.</div>
          </div>
          <div className="provider-list">
            {providerEntries.map((provider) => (
              <span key={provider.label} className={`provider-dot ${provider.ok ? "ok" : "off"}`} title={provider.detail || provider.label}>
                <i />
                {provider.label}
              </span>
            ))}
          </div>
        </div>
      </aside>

      <div className="main">
        <header className="topbar">
          <button type="button" className="icon-btn mobile-menu" onClick={() => setMobileOpen(true)} aria-label="Open navigation">
            <Menu size={19} />
          </button>
          <div className="topbar-crumb">
            <span className="topbar-studio">Studio</span>
            <span className="topbar-sep">/</span>
            <span className="topbar-title">{topTitle}</span>
          </div>
          <div className="topbar-right">
            <div className="topbar-status" title="Backend connection">
              <Activity size={14} />
              <span>API live</span>
            </div>
            <select
              className="select topbar-select"
              value={projects.some((item) => item.id === effectiveProjectId) ? effectiveProjectId : ""}
              onChange={(event) => switchProject(event.target.value)}
              aria-label="Switch project"
            >
              <option value="">Switch project…</option>
              {projects.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.title || item.topic} · {item.status}
                </option>
              ))}
            </select>
            <Link to="/create" className="btn btn-primary btn-sm topbar-new">
              <Plus size={15} />
              <span>New project</span>
            </Link>
          </div>
        </header>
        <div className="page">{children}</div>
      </div>
    </div>
  );
}
