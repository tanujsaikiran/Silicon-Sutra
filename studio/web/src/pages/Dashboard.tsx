import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  Activity,
  ArrowRight,
  ArrowUpRight,
  CircleDollarSign,
  Clock3,
  Film,
  FolderOpen,
  Plus,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  Trash2,
  TriangleAlert,
} from "lucide-react";
import { del, errorMessage, get } from "../lib/api";
import { STATUS_META, clock, fmtBytes, fmtDateTime, qaScoreTone, timeAgo, titleCase } from "../lib/format";
import { useStudio } from "../state/StudioContext";
import { Button, Card, CardHead, ErrorBlock, LoadingBlock, Pill, QaPill, SectionTitle, StatusPill } from "../components/UI";

function projectHome(project: any): string {
  const status = project.status || "draft";
  if (["draft", "researched", "researching", "scripting", "script_ready", "auditing"].includes(status)) return "script";
  if (["searching", "storyboard_ready", "approved"].includes(status)) return "storyboard";
  if (status === "timeline_ready") return "timeline";
  return "render";
}

function projectHomeLabel(project: any): string {
  const screen = projectHome(project);
  return (
    {
      script: "Open script",
      storyboard: "Open storyboard",
      timeline: "Open timeline",
      render: "Open render",
    } as Record<string, string>
  )[screen] || "Open";
}

export default function Dashboard() {
  const { toast, refreshMeta } = useStudio();
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const response = await get("/api/dashboard");
      setData(response);
      setError(null);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
    const timer = window.setInterval(() => {
      if (!document.hidden) load();
    }, 4000);
    return () => window.clearInterval(timer);
  }, [load]);

  const removeProject = async (project: any) => {
    if (!window.confirm(`Delete “${project.title || project.topic}”? This removes its script, visuals, audio and renders from disk.`)) return;
    setDeleting(project.id);
    try {
      await del(`/api/projects/${project.id}`);
      toast("Project deleted", "success");
      await load();
    } catch (err) {
      toast(errorMessage(err), "error");
    } finally {
      setDeleting(null);
    }
  };

  if (loading && !data) {
    return (
      <div className="loading-wrap">
        <LoadingBlock label="Loading control room…" />
      </div>
    );
  }
  if (!data) {
    return <ErrorBlock message={error || "Dashboard could not be loaded."} action={<Button variant="primary" size="sm" onClick={load}>Try again</Button>} />;
  }

  const counts = data.counts || {};
  const totals = data.totals || {};
  const media = data.media || {};
  const providers = data.providers || {};

  const providerRows = [
    { key: "gemini", name: "Gemini", detail: providers?.gemini?.configured ? `Connected · ${providers.gemini.model}` : "Not configured", ok: providers?.gemini?.configured },
    { key: "pixabay", name: "Pixabay", detail: providers?.pixabay?.configured ? "Video + image search" : "Not configured", ok: providers?.pixabay?.configured },
    { key: "pexels", name: "Pexels", detail: providers?.pexels?.configured ? "Fallback stock provider" : "No API key (optional)", ok: providers?.pexels?.configured },
    { key: "ffmpeg", name: "FFmpeg", detail: providers?.ffmpeg?.installed ? "Compositor & audio tools ready" : "Not found on PATH", ok: providers?.ffmpeg?.installed },
    { key: "youtube", name: "YouTube upload", detail: providers?.youtube?.configured ? "OAuth client available" : "Optional · not configured", ok: providers?.youtube?.configured },
    { key: "remotion", name: "Remotion", detail: providers?.remotion?.enabled ? "Motion layer enabled" : "Optional · native graphics active", ok: providers?.remotion?.enabled },
  ];

  return (
    <>
      <SectionTitle
        eyebrow="Production control room"
        title="Signal over noise."
        sub="Research, script, visuals, locked voice clone, render, QA and publishing — one automated studio for vertical news video."
        right={
          <>
            <Button variant="ghost" icon={<RefreshCw size={15} />} onClick={() => { load(); refreshMeta(); }}>
              Refresh
            </Button>
            <Link to="/create" className="btn btn-primary">
              <Plus size={16} />
              <span>New project</span>
            </Link>
          </>
        }
      />

      {error && <div className="inline-warning">Could not refresh the dashboard: {error}</div>}

      <div className="stat-grid">
        <Card className="stat-card">
          <div className="stat-icon stat-icon-blue"><FolderOpen size={19} /></div>
          <div className="stat-label">Projects</div>
          <div className="stat-value">{counts.total ?? 0}</div>
          <div className="stat-sub">{counts.ready ?? 0} ready · {counts.in_production ?? 0} in production</div>
        </Card>
        <Card className="stat-card">
          <div className="stat-icon stat-icon-cyan"><ShieldCheck size={19} /></div>
          <div className="stat-label">Average QA score</div>
          <div className="stat-value">{totals.avg_qa_score ?? "—"}</div>
          <div className="stat-sub">{counts.needs_attention ?? 0} project{(counts.needs_attention ?? 0) === 1 ? "" : "s"} need attention</div>
        </Card>
        <Card className="stat-card">
          <div className="stat-icon stat-icon-yellow"><Film size={19} /></div>
          <div className="stat-label">Rendered runtime</div>
          <div className="stat-value">{clock(totals.rendered_seconds || 0)}</div>
          <div className="stat-sub">{totals.scenes ?? 0} planned scenes across the studio</div>
        </Card>
        <Card className="stat-card">
          <div className="stat-icon stat-icon-violet"><Sparkles size={19} /></div>
          <div className="stat-label">Media cache</div>
          <div className="stat-value">{media.total ?? 0}</div>
          <div className="stat-sub">{fmtBytes(media.bytes)} · {media.downloaded ?? 0} downloaded locally</div>
        </Card>
      </div>

      <div className="dash-grid">
        <div className="dash-main">
          <Card>
            <CardHead
              title="Recent projects"
              sub="Pick up where you left off — every project keeps its own research, script, media and QA."
              icon={<Activity size={17} />}
              right={
                <Link to="/create" className="btn btn-soft btn-sm">
                  <Plus size={14} /> <span>New</span>
                </Link>
              }
            />
            {data.recent?.length ? (
              <div className="project-list">
                {data.recent.map((project: any) => {
                  const meta = STATUS_META[project.status] || { label: project.status || "Draft", tone: "muted" };
                  const home = projectHome(project);
                  return (
                    <div className="project-row" key={project.id}>
                      <Link to={`/projects/${project.id}/${home}`} className="project-thumb">
                        {project.thumbnail ? (
                          <img src={project.thumbnail} alt="" loading="lazy" />
                        ) : (
                          <span className="project-thumb-fallback">{titleCase(project.format || "reel")}</span>
                        )}
                      </Link>
                      <div className="project-info">
                        <Link to={`/projects/${project.id}/${home}`} className="project-name">
                          {project.title || project.topic}
                        </Link>
                        <div className="project-meta">
                          <StatusPill status={project.status} />
                          {project.qa_status ? <QaPill status={project.qa_status} /> : null}
                          <span>{titleCase(project.format || "reel")}</span>
                          {project.scene_count ? <span>{project.scene_count} scenes</span> : null}
                          {project.duration ? <span>{clock(project.duration)}</span> : null}
                          <span title={fmtDateTime(project.updated_at)}>Updated {timeAgo(project.updated_at)}</span>
                        </div>
                        {project.error ? <div className="project-error"><TriangleAlert size={13} /> {project.error}</div> : null}
                      </div>
                      <div className="project-actions">
                        {typeof project.qa_score === "number" ? (
                          <Pill tone={qaScoreTone(project.qa_score)}>QA {project.qa_score}</Pill>
                        ) : null}
                        <Link to={`/projects/${project.id}/${home}`} className="btn btn-soft btn-sm">
                          <span>{projectHomeLabel(project)}</span>
                          <ArrowUpRight size={14} />
                        </Link>
                        <button
                          type="button"
                          className="icon-btn icon-btn-danger"
                          title="Delete project"
                          disabled={deleting === project.id}
                          onClick={() => removeProject(project)}
                        >
                          <Trash2 size={15} />
                        </button>
                      </div>
                    </div>
                  );
                })}
              </div>
            ) : (
              <div className="empty-state">
                <div className="empty-icon"><Sparkles size={22} /></div>
                <div className="empty-title">The studio is quiet</div>
                <div className="empty-text">Start with a topic. Research, script and scene plan are generated for you in under a minute.</div>
                <div className="empty-action">
                  <Link to="/create" className="btn btn-primary">
                    <Plus size={16} /> <span>Create your first project</span>
                  </Link>
                </div>
              </div>
            )}
          </Card>

          {data.quick_start?.length ? (
            <Card>
              <CardHead title="Continue production" sub="Projects that are part-way through the pipeline." icon={<Clock3 size={17} />} />
              <div className="quick-grid">
                {data.quick_start.map((project: any) => (
                  <Link key={project.id} to={`/projects/${project.id}/${projectHome(project)}`} className="quick-card">
                    <div className="quick-top">
                      <Pill tone={metaTone(project.status)}>{metaLabel(project.status)}</Pill>
                      <span className="quick-time">{timeAgo(project.updated_at)}</span>
                    </div>
                    <div className="quick-title">{project.title || project.topic}</div>
                    <div className="quick-sub">{project.stage_message || "Open the workspace to continue."}</div>
                    <div className="quick-foot">
                      <span>{project.scene_count || 0} scenes</span>
                      <span className="quick-link">{projectHomeLabel(project)} <ArrowRight size={14} /></span>
                    </div>
                  </Link>
                ))}
              </div>
            </Card>
          ) : null}

          <Card>
            <CardHead title="The production pipeline" sub="Every project follows the same auditable path — with a human approval gate before any expensive render." icon={<Sparkles size={17} />} />
            <div className="pipeline-cards">
              {(data.pipeline || []).map((step: any, index: number) => (
                <div className="pipeline-card" key={step.id}>
                  <div className="pipeline-num">{String(index + 1).padStart(2, "0")}</div>
                  <div className="pipeline-label">{step.label}</div>
                  <div className="pipeline-detail">{step.detail}</div>
                </div>
              ))}
            </div>
          </Card>
        </div>

        <div className="dash-side">
          <Card>
            <CardHead title="Provider readiness" sub="Keys are held server-side and never sent to this browser." icon={<ShieldCheck size={17} />} />
            <div className="provider-rows">
              {providerRows.map((row) => (
                <div className="provider-row" key={row.key}>
                  <span className={`status-led ${row.ok ? "ok" : "off"}`} />
                  <div className="provider-row-text">
                    <div className="provider-row-name">{row.name}</div>
                    <div className="provider-row-detail">{row.detail}</div>
                  </div>
                  <Pill tone={row.ok ? "green" : "muted"}>{row.ok ? "Ready" : "Off"}</Pill>
                </div>
              ))}
            </div>
          </Card>

          <Card>
            <CardHead
              title="Media library"
              sub="Every downloaded or generated asset is cached with attribution."
              icon={<Film size={17} />}
              right={<Link to="/library" className="btn btn-ghost btn-sm">Browse <ArrowRight size={13} /></Link>}
            />
            <div className="media-mini-grid">
              <div><span>Total assets</span><strong>{media.total ?? 0}</strong></div>
              <div><span>Videos</span><strong>{media.videos ?? 0}</strong></div>
              <div><span>Images</span><strong>{media.images ?? 0}</strong></div>
              <div><span>Originals</span><strong>{media.graphics ?? 0}</strong></div>
              <div><span>On disk</span><strong>{media.downloaded ?? 0}</strong></div>
              <div><span>Storage</span><strong>{fmtBytes(media.bytes)}</strong></div>
            </div>
          </Card>

          <Card>
            <CardHead title="Recent activity" sub="Background jobs and their outcome." icon={<Activity size={17} />} />
            {data.jobs?.length ? (
              <div className="job-list">
                {data.jobs.map((job: any) => (
                  <div className="job-row" key={job.id}>
                    <span className={`job-dot job-${job.status}`} />
                    <div className="job-text">
                      <div className="job-title">{titleCase(job.kind)} <span className="job-project">{job.project_id}</span></div>
                      <div className="job-msg">{job.error || job.message || "—"}</div>
                    </div>
                    <span className="job-time">{timeAgo(job.finished_at || job.started_at || job.created_at)}</span>
                  </div>
                ))}
              </div>
            ) : (
              <div className="muted-block"><CircleDollarSign size={16} /> No background jobs yet. Create a project to start the engine.</div>
            )}
          </Card>
        </div>
      </div>
    </>
  );
}

function metaTone(status: string): string {
  return (STATUS_META[status] || { tone: "muted" }).tone;
}
function metaLabel(status: string): string {
  return (STATUS_META[status] || { label: status || "Draft" }).label;
}
