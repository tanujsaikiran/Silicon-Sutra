import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import {
  AlertTriangle,
  ArrowRight,
  BadgeCheck,
  CheckCircle2,
  Clapperboard,
  Clock3,
  Copy,
  Download,
  ExternalLink,
  Film,
  Info,
  ListChecks,
  Loader2,
  Lock,
  MonitorPlay,
  Play,
  RefreshCw,
  Send,
  ShieldCheck,
  Sparkles,
  Volume2,
  Wand2,
  XCircle,
} from "lucide-react";
import { post } from "../lib/api";
import {
  ACTIVE_STATUSES,
  PROVIDER_LABEL,
  VISUAL_TYPES,
  clock,
  fmtBytes,
  fmtDateTime,
  fmtDim,
  secondsText,
  timeAgo,
  titleCase,
} from "../lib/format";
import { useAction } from "../lib/useAction";
import { useStudio } from "../state/StudioContext";
import { Button, Card, CardHead, EmptyState, Modal, Pill, Progress, QaPill, ScoreRing, SectionTitle, Segmented, Spinner } from "../components/UI";

type Ctx = { project: any; projectId: string; refresh: () => Promise<void> };

const CHECK_TONE: Record<string, string> = { pass: "green", warn: "yellow", fail: "red", skip: "muted" };

export default function Render({ project, projectId, refresh }: Ctx) {
  const { settings, toast } = useStudio();
  const { busy, run } = useAction();
  const scenes: any[] = project.scenes || [];
  const render = project.render || null;
  const qa = project.qa || null;
  const approved = Boolean(project.approval?.approved) || Boolean(settings?.auto_approve);
  const activeStatus = ACTIVE_STATUSES.has(project.status);
  const rendering = project.status === "rendering" || busy === "render";
  const checking = project.status === "qa" || project.status === "qa_pending" || busy === "qa" || busy === "regen" || Boolean(busy?.startsWith("regen-"));
  const working = activeStatus || busy !== null;
  const [partSceneId, setPartSceneId] = useState<string | null>(null);
  const [checkFilter, setCheckFilter] = useState<"all" | "issues">("all");

  const failedScenes: string[] = qa?.failed_scenes || [];
  const checks: any[] = qa?.checks || [];
  const creativeReport = qa?.creative_report || null;
  const passedChecks = checks.filter((check) => check.status === "pass").length;
  const issueChecks = checks.filter((check) => check.status !== "pass" && check.status !== "skip");
  const visibleChecks = checkFilter === "issues" ? issueChecks : checks;
  const partScene = scenes.find((scene) => scene.scene_id === partSceneId) || null;
  const renderedParts = scenes.filter((scene) => scene.has_part).length;

  const jobs: any[] = project.jobs || [];

  const canvasWidth = Number(render?.width) || (project.format === "long" ? 1920 : 1080);
  const canvasHeight = Number(render?.height) || (project.format === "long" ? 1080 : 1920);
  const canvasFps = Number(render?.fps) || 30;
  const formatLabel = project.format === "long" ? "16:9 long-form" : "9:16 vertical";

  const config = useMemo(
    () => [
      { label: "Canvas", value: `${canvasWidth}×${canvasHeight} · ${canvasFps} fps` },
      { label: "Format", value: formatLabel },
      { label: "Intro / outro", value: `${settings?.intro === false ? "Off" : "Branded intro"} · ${settings?.outro === false ? "off" : "outro"}` },
      { label: "Transitions", value: `Scene-aware · ${titleCase(settings?.transition || "fade")} fallback` },
      { label: "Captions", value: "Word-synced ASS · Inter" },
      { label: "Voice", value: `${(project.voice?.engine || "xtts").toUpperCase()} · ${project.voice?.mode || "clone"} · ${Number(project.voice?.speed || 1.06).toFixed(2)}×` },
      { label: "Music bed", value: settings?.music_bed === false ? "Disabled" : "Ducked under narration + SFX" },
      { label: "Encode", value: `H.264 · CRF ${settings?.render_crf || 19} · ${settings?.render_preset || "medium"} preset` },
      { label: "Loudness", value: `${Number(settings?.target_lufs ?? -14).toFixed(1)} LUFS target` },
    ],
    [canvasWidth, canvasHeight, canvasFps, formatLabel, project, settings],
  );

  const approve = () =>
    run(
      "approve",
      async () => {
        await post(`/api/projects/${projectId}/approve`, { approved: true });
        await refresh();
      },
      "Storyboard approved for render",
    );

  const startRender = () =>
    run(
      "render",
      async () => {
        await post(`/api/projects/${projectId}/render`, {});
        await refresh();
      },
      "Render job queued — composing scenes, intro/outro, captions and audio",
    );

  const rerunQa = () =>
    run(
      "qa",
      async () => {
        await post(`/api/projects/${projectId}/qa/run`, {});
        await refresh();
      },
      "QA is re-checking the rendered video",
    );

  const regenerate = (sceneIds?: string[]) =>
    run(
      sceneIds?.length ? `regen-${sceneIds.join("-")}` : "regen",
      async () => {
        await post(`/api/projects/${projectId}/qa/regenerate`, sceneIds?.length ? { scene_ids: sceneIds } : {});
        await refresh();
      },
      sceneIds?.length ? `Regenerating ${sceneIds.join(", ")} and re-running QA` : "Regenerating failed scenes and re-running QA",
    );

  if (!scenes.length) {
    if (activeStatus) {
      return (
        <>
          <SectionTitle
            eyebrow="Step 06 · Automated production"
            title="Render &amp; preview"
            sub="Running the full pipeline automatically — Search, Research, Script, Visuals, Voice, Render & QA. No input needed until the preview is ready."
          />
          <Card className="voice-progress">
            <div className="voice-progress-top">
              <div className="voice-progress-title">
                <Spinner size={16} />
                {project.stage_message || "Running automated pipeline…"}
              </div>
              <div className="voice-progress-pct">{Math.round(Number(project.progress || 0))}%</div>
            </div>
            <Progress value={Number(project.progress || 0)} tone="cyan" />
            <div className="voice-progress-msg">
              Current stage: <strong>{titleCase(project.status)}</strong> · Once the master video finishes rendering, you can preview it right here or jump to Script, Storyboard, Voice, or Timeline to make changes.
            </div>
          </Card>
          <BatchOutputLinks project={project} projectId={projectId} />
        </>
      );
    }
    return (
      <Card className="stage-empty-card">
        <EmptyState
          icon={<MonitorPlay size={24} />}
          title="Nothing to render yet"
          text="A project needs a script, selected visuals, approved storyboard and synthesized narration before the render engine can compose the video."
          action={
            <Link to={`/projects/${projectId}/script`} className="btn btn-primary">
              <span>Start with the script</span>
              <ArrowRight size={15} />
            </Link>
          }
        />
      </Card>
    );
  }

  const statusCopy = activeStatus
    ? project.stage_message || "Working…"
    : render
      ? `Last rendered ${timeAgo(render.rendered_at)}`
      : "Not rendered yet";

  return (
    <>
      <SectionTitle
        eyebrow="Step 06 · Composition &amp; quality gate"
        title="Render &amp; preview"
        sub="Compose the cinematic master — full-bleed visuals, motion, word-synced captions, branded intro/outro and ducked audio — then let the automated QA gate verify every scene."
        right={
          <>
            {render ? (
              <>
                <a href={render.download_url || `/api/projects/${projectId}/download/video`} className="btn btn-ghost">
                  <Download size={15} />
                  <span>Download MP4</span>
                </a>
                <Button variant="soft" icon={<RefreshCw size={15} />} loading={rendering} disabled={working || !approved} onClick={startRender}>
                  {render ? "Re-render video" : "Render video"}
                </Button>
              </>
            ) : (
              <Button variant="primary" icon={<MonitorPlay size={16} />} loading={rendering} disabled={working || !approved} onClick={startRender}>
                Render video
              </Button>
            )}
            {render && (
              <Link to={`/projects/${projectId}/export`} className="btn btn-primary">
                <Send size={15} />
                <span>Export</span>
              </Link>
            )}
          </>
        }
      />

      {!approved && (
        <Card className="voice-gate">
          <div className="voice-gate-icon"><Lock size={20} /></div>
          <div className="voice-gate-text">
            <div className="voice-gate-title">Approve the storyboard before rendering</div>
            <div className="voice-gate-sub">
              Rendering spends compute on the approved cut. Confirm the visual picks (and any narration edits) once, then render.
            </div>
          </div>
          <div className="voice-gate-actions">
            <Link to={`/projects/${projectId}/storyboard`} className="btn btn-ghost btn-sm">
              <Clapperboard size={14} />
              <span>Review storyboard</span>
            </Link>
            <Button variant="yellow" size="sm" icon={<BadgeCheck size={15} />} loading={busy === "approve"} disabled={working} onClick={approve}>
              Approve storyboard
            </Button>
          </div>
        </Card>
      )}

      {activeStatus && (
        <Card className="voice-progress">
          <div className="voice-progress-top">
            <div className="voice-progress-title">
              <Spinner size={16} />
              {project.status === "rendering" ? "Rendering the master video…" : project.status === "qa" || project.status === "qa_pending" ? "Running the automated QA gate…" : project.stage_message || "Working…"}
            </div>
            <div className="voice-progress-pct">{Math.round(Number(project.progress || 0))}%</div>
          </div>
          <Progress value={Number(project.progress || 0)} tone="cyan" />
          <div className="voice-progress-msg">
            {project.stage_message || "Working…"} · A full 7-scene render typically takes 2–4 minutes. Scene, title, caption and audio work is cached for retries.
          </div>
        </Card>
      )}

      <BatchOutputLinks project={project} projectId={projectId} />

      <div className="render-grid">
        <div className="render-main">
          {/* Master preview */}
          <Card>
            <CardHead
              title="Master preview"
              sub={render ? `${fmtDim(render.width, render.height)} · ${Number(render.fps || 30).toFixed(0)} fps · ${secondsText(render.duration, 2)} · ${fmtBytes(render.size)}` : "Render the project to generate the master MP4 and thumbnail."}
              icon={<MonitorPlay size={17} />}
              right={render ? <QaPill status={qa?.status || "pending"} /> : null}
            />
            <div className="render-stage-wrap">
              <div className={`render-stage ${render ? "" : "empty"}`}>
                {render ? (
                  <video key={`${render.video_url}-${render.rendered_at}`} src={render.video_url} poster={render.thumbnail_url} controls playsInline preload="metadata" />
                ) : project.status === "rendering" ? (
                  <div className="render-stage-wait">
                    <Spinner size={26} />
                    <strong>Composing frames…</strong>
                    <span>{project.stage_message || "Rendering scenes and mixing audio"}</span>
                  </div>
                ) : (
                  <div className="render-stage-wait">
                    <div className="render-stage-icon"><Film size={30} /></div>
                    <strong>No master rendered yet</strong>
                    <span>
                      {renderedParts
                        ? `${renderedParts} of ${scenes.length} scene parts are already cached — rendering will reuse them.`
                        : "Scenes, captions and audio are composed with FFmpeg at 1080×1920 and 30 fps."}
                    </span>
                    <Button variant="primary" icon={<MonitorPlay size={16} />} loading={rendering} disabled={working || !approved} onClick={startRender}>
                      Render video
                    </Button>
                  </div>
                )}
              </div>
              {render && (
                <div className="render-stage-side">
                  <div className="render-meta-list">
                    <div><span>Duration</span><strong>{secondsText(render.duration, 2)}</strong></div>
                    <div><span>Resolution</span><strong>{fmtDim(render.width, render.height)}</strong></div>
                    <div><span>Frame rate</span><strong>{Number(render.fps || 30).toFixed(0)} fps</strong></div>
                    <div><span>File size</span><strong>{fmtBytes(render.size)}</strong></div>
                    <div><span>Voice</span><strong>{(render.voice_engine || "xtts").toUpperCase()}</strong></div>
                    <div><span>Rendered</span><strong>{fmtDateTime(render.rendered_at)}</strong></div>
                  </div>
                  <div className="render-stage-actions">
                    <a href={render.download_url || `/api/projects/${projectId}/download/video`} className="btn btn-soft btn-sm btn-block">
                      <Download size={14} />
                      <span>Download master MP4</span>
                    </a>
                    <Link to={`/projects/${projectId}/export`} className="btn btn-primary btn-sm btn-block">
                      <Send size={14} />
                      <span>Prepare export &amp; publishing pack</span>
                    </Link>
                    <Button
                      variant="ghost"
                      size="sm"
                      block
                      icon={<Copy size={14} />}
                      onClick={async () => {
                        try {
                          await navigator.clipboard.writeText(`${window.location.origin}${render.video_url}`);
                          toast("Master video link copied", "success");
                        } catch {
                          toast("Clipboard is unavailable in this browser", "error");
                        }
                      }}
                    >
                      Copy master link
                    </Button>
                  </div>
                </div>
              )}
            </div>
          </Card>

          {/* QA report */}
          <Card className="qa-card">
            <CardHead
              title="Automated QA report"
              sub={
                qa
                  ? `${passedChecks}/${checks.length} checks passed${qa.warn_count ? ` · ${qa.warn_count} warning${qa.warn_count === 1 ? "" : "s"}` : ""}${qa.fail_count ? ` · ${qa.fail_count} blocking issue${qa.fail_count === 1 ? "" : "s"}` : ""}`
                  : "QA checks visuals, captions, sync, framing, black frames, audio and loudness."
              }
              icon={<ShieldCheck size={17} />}
              right={
                <>
                  {qa && (
                    <Segmented
                      options={[
                        { value: "all", label: `All ${checks.length}` },
                        { value: "issues", label: `Issues ${issueChecks.length}` },
                      ]}
                      value={checkFilter}
                      onChange={(next) => setCheckFilter(next)}
                    />
                  )}
                  <Button variant="ghost" size="sm" icon={<ListChecks size={14} />} loading={checking} disabled={!render || working} onClick={rerunQa}>
                    {qa ? "Re-run QA" : "Run QA"}
                  </Button>
                </>
              }
            />

            {!qa ? (
              <EmptyState
                icon={<ShieldCheck size={24} />}
                title="QA has not run yet"
                text={render ? "Run the automated quality gate against the rendered master and every scene part." : "QA runs automatically at the end of every render — or trigger it manually once the master exists."}
                action={
                  render ? (
                    <Button variant="soft" icon={<ListChecks size={15} />} loading={checking} disabled={working} onClick={rerunQa}>
                      Run QA now
                    </Button>
                  ) : undefined
                }
              />
            ) : (
              <>
                {creativeReport && (
                  <div className="creative-qa-report">
                    <CardHead
                      title="Creative quality report"
                      sub="Visual relevance and variety, shot pacing, static intervals, subtitle sizing/contrast and narration/music balance."
                      icon={<Sparkles size={17} />}
                      right={<Pill tone={creativeReport.status === "pass" ? "green" : creativeReport.status === "warn" ? "yellow" : "red"}>{creativeReport.score}/100</Pill>}
                    />
                    <div className="qa-checks">
                      {(creativeReport.checks || []).map((check: any) => (
                        <QaCheckRow check={check} key={check.id} />
                      ))}
                    </div>
                  </div>
                )}
                <div className={`qa-hero qa-${qa.status}`}>
                  <div className="qa-hero-score">
                    <ScoreRing score={qa.score} size={92} label={`QA score ${qa.score}`} />
                    <div>
                      <div className="qa-hero-title">
                        {qa.status === "pass" ? "Master passed the quality gate" : qa.status === "warn" ? "Passed with warnings" : "Blocking issues detected"}
                      </div>
                      <div className="qa-hero-sub">
                        {qa.status === "fail"
                          ? `${qa.fail_count} blocking issue${qa.fail_count === 1 ? "" : "s"} across ${failedScenes.length} scene${failedScenes.length === 1 ? "" : "s"}. Only failed scenes need to be regenerated.`
                          : qa.status === "warn"
                            ? "No blocking issues — review the warnings before publishing."
                            : "Visuals, captions, A/V sync, framing, black frames, audio and loudness all check out. Ready to export."}
                      </div>
                    </div>
                  </div>
                  <div className="qa-hero-stats">
                    <div><span className="qa-stat-num green">{passedChecks}</span><span className="qa-stat-label">passed</span></div>
                    <div><span className={`qa-stat-num ${qa.warn_count ? "yellow" : "muted"}`}>{qa.warn_count}</span><span className="qa-stat-label">warnings</span></div>
                    <div><span className={`qa-stat-num ${qa.fail_count ? "red" : "muted"}`}>{qa.fail_count}</span><span className="qa-stat-label">blocking</span></div>
                    <div><span className="qa-stat-num cyan">{qa.score}</span><span className="qa-stat-label">score / 100</span></div>
                  </div>
                </div>

                {failedScenes.length > 0 && (
                  <div className="qa-repair">
                    <div className="qa-repair-icon"><Wand2 size={18} /></div>
                    <div className="qa-repair-text">
                      <div className="qa-repair-title">Regenerate only the failed scenes</div>
                      <div className="qa-repair-sub">
                        Failed: {failedScenes.join(", ")}. Visual failures are searched again with fresh candidates; only these scenes are re-rendered, then the timeline is
                        reassembled and QA re-runs. Passing scene parts are reused.
                      </div>
                    </div>
                    <Button
                      variant="yellow"
                      icon={<RefreshCw size={15} />}
                      loading={busy === "regen" || checking}
                      disabled={working || !approved}
                      onClick={() => regenerate()}
                    >
                      Regenerate {failedScenes.length} failed scene{failedScenes.length === 1 ? "" : "s"}
                    </Button>
                  </div>
                )}

                <div className="qa-checks">
                  {visibleChecks.length ? (
                    visibleChecks.map((check) => <QaCheckRow check={check} key={check.id} />)
                  ) : (
                    <div className="qa-all-clear"><CheckCircle2 size={16} /> Every check passed — no issues to review.</div>
                  )}
                </div>
                <div className="qa-footnote">
                  <Info size={13} />
                  <span>
                    QA gate generated {qa.generated_at ? new Date(qa.generated_at).toLocaleString() : "at render time"}. Blocking issues prevent export until regenerated.
                  </span>
                </div>
              </>
            )}
          </Card>

          {/* Per-scene QA */}
          <Card>
            <CardHead
              title="Scene-level QA &amp; regeneration"
              sub="Each scene part is checked for visual relevance, framing, sync and caption fit. Preview any part or regenerate a single scene."
              icon={<Clapperboard size={17} />}
              right={<Pill tone={failedScenes.length ? "red" : qa?.status === "warn" ? "yellow" : qa ? "green" : "muted"}>{failedScenes.length ? `${failedScenes.length} failed` : qa ? "All scenes pass" : "Not checked"}</Pill>}
            />
            <div className="scene-qa-list">
              {scenes.map((scene) => {
                const result = qa?.scenes?.[scene.scene_id] || scene.qa || null;
                const issues: any[] = result?.issues || [];
                const status = result?.status || "pending";
                const visual = scene.visual?.selected;
                const thumb = visual?.thumb_url || visual?.poster_url || "";
                const busyKey = `regen-${scene.scene_id}`;
                return (
                  <div className={`scene-qa-row qa-row-${status}`} key={scene.scene_id}>
                    <button type="button" className="scene-qa-thumb" onClick={() => scene.has_part && setPartSceneId(scene.scene_id)} title={scene.has_part ? "Preview rendered scene part" : "Scene not rendered yet"}>
                      {thumb ? <img src={thumb} alt="" loading="lazy" /> : <Film size={18} />}
                      {scene.has_part ? <span className="scene-qa-play"><Play size={14} /></span> : null}
                    </button>
                    <div className="scene-qa-info">
                      <div className="scene-qa-head">
                        <span className="scene-qa-id">{scene.scene_id}</span>
                        <span className="scene-qa-caption">{scene.caption || "Untitled scene"}</span>
                        <QaPill status={status} />
                        {!scene.has_part ? <Pill tone="muted">Part not rendered</Pill> : null}
                        {!scene.has_voice ? <Pill tone="muted">No voice</Pill> : null}
                      </div>
                      <div className="scene-qa-meta">
                        {VISUAL_TYPES[scene.visual_type] || titleCase(scene.visual_type)}
                        {visual ? ` · ${PROVIDER_LABEL[visual.provider] || visual.provider}` : " · no visual"}
                        {scene.render?.duration ? ` · part ${secondsText(scene.render.duration, 2)}` : ""}
                        {scene.voice?.duration ? ` · voice ${secondsText(scene.voice.duration, 2)}` : ""}
                        {scene.render?.caption_lines ? ` · captions ${scene.render.caption_lines} line${scene.render.caption_lines === 1 ? "" : "s"}` : ""}
                      </div>
                      {issues.length ? (
                        <ul className="scene-qa-issues">
                          {issues.map((issue: any, index: number) => (
                            <li key={`${issue.code}-${index}`} className={`sev-${issue.severity}`}>
                              {issue.severity === "fail" ? <XCircle size={13} /> : <AlertTriangle size={13} />}
                              <span>{issue.message}</span>
                            </li>
                          ))}
                        </ul>
                      ) : (
                        <div className="scene-qa-clear">No issues in this scene.</div>
                      )}
                    </div>
                    <div className="scene-qa-actions">
                      <Button variant="ghost" size="sm" icon={<Play size={13} />} disabled={!scene.has_part} onClick={() => setPartSceneId(scene.scene_id)}>
                        Preview
                      </Button>
                      <Button
                        variant={status === "fail" ? "yellow" : "ghost"}
                        size="sm"
                        icon={<RefreshCw size={13} />}
                        loading={busy === busyKey || (failedScenes.length === 0 && busy === "regen")}
                        disabled={working || !approved || !render}
                        title={!render ? "Render the video first" : !approved ? "Approve the storyboard first" : "Regenerate just this scene and reassemble the master"}
                        onClick={() => regenerate([scene.scene_id])}
                      >
                        Regenerate
                      </Button>
                    </div>
                  </div>
                );
              })}
            </div>
          </Card>
        </div>

        {/* Side column */}
        <div className="render-side">
          <Card>
            <CardHead title="Render configuration" sub="Snapshot of the studio settings used for the next render." icon={<Sparkles size={17} />} right={<Link to="/settings" className="btn btn-ghost btn-sm">Edit</Link>} />
            <div className="render-config-list">
              {config.map((item) => (
                <div className="render-config-row" key={item.label}>
                  <span>{item.label}</span>
                  <strong>{item.value}</strong>
                </div>
              ))}
            </div>
            {qa?.video && Object.keys(qa.video).length > 0 && (
              <div className="render-qa-video">
                <Volume2 size={14} />
                <span>Verified master: {fmtDim(qa.video.width, qa.video.height)} · {secondsText(qa.video.duration, 2)} · {Number(qa.video.fps || 0).toFixed(0)} fps</span>
              </div>
            )}
          </Card>

          <Card>
            <CardHead title="Render jobs" sub="Background jobs for this project, newest first." icon={<Clock3 size={17} />} />
            {jobs.length ? (
              <div className="job-list">
                {jobs.map((job) => (
                  <div className="job-row" key={job.id}>
                    <span className={`job-dot job-${job.status}`} />
                    <div className="job-text">
                      <div className="job-title">{titleCase(job.kind)} <span className="job-project">{job.status}</span></div>
                      <div className="job-msg">{job.error || job.message || "—"}</div>
                    </div>
                    <span className="job-time">{timeAgo(job.finished_at || job.started_at || job.created_at)}</span>
                  </div>
                ))}
              </div>
            ) : (
              <div className="muted-block"><Clock3 size={15} /> No jobs recorded for this project yet.</div>
            )}
          </Card>

          <Card className="render-next-card">
            <CardHead title="After a passing QA" icon={<Send size={17} />} />
            <p className="render-next-text">
              {qa?.status === "pass"
                ? "The master passed every check. Export it now, or jump to Script, Storyboard, Voice, or Timeline to adjust anything."
                : "Once QA passes, export the master MP4 with title, caption, hashtags, attribution and source list."}
            </p>
            {render && (
              <div className="render-edit-links">
                <Link to={`/projects/${projectId}/script`} className="chip">Edit Script</Link>
                <Link to={`/projects/${projectId}/storyboard`} className="chip">Edit Storyboard</Link>
                <Link to={`/projects/${projectId}/voice`} className="chip">Edit Voice</Link>
                <Link to={`/projects/${projectId}/timeline`} className="chip">Edit Timeline</Link>
              </div>
            )}
            <Link to={`/projects/${projectId}/export`} className={`btn btn-block ${qa?.status === "fail" ? "btn-ghost" : "btn-primary"}`}>
              <Send size={15} />
              <span>Open Export &amp; Publish</span>
            </Link>
          </Card>
        </div>
      </div>

      {partScene && (
        <Modal
          open
          wide
          onClose={() => setPartSceneId(null)}
          title={`${partScene.scene_id} · ${partScene.caption || "Scene part"}`}
          subtitle={`${VISUAL_TYPES[partScene.visual_type] || titleCase(partScene.visual_type)} · ${secondsText(partScene.render?.duration || partScene.voice?.duration || 0, 2)} · ${partScene.has_voice ? "voiced" : "no voice"}`}
          footer={
            <>
              <span className="modal-foot-note">Scene parts are cached individually — regenerating one reuses every unchanged part.</span>
              <Button variant="ghost" onClick={() => setPartSceneId(null)}>Close</Button>
            </>
          }
        >
          <div className="preview-stage">
            {partScene.part_url ? (
              <video key={partScene.part_url} src={partScene.part_url} poster={partScene.visual?.selected?.thumb_url} controls autoPlay playsInline />
            ) : (
              <div className="sb-media-empty"><Film size={28} /><span>Scene part not rendered yet</span></div>
            )}
          </div>
          <p className="preview-desc">“{partScene.narration}”</p>
          <div className="preview-meta">
            <span><strong>Caption:</strong> {partScene.caption}</span>
            {partScene.render?.caption_events ? <span><strong>Caption events:</strong> {partScene.render.caption_events}</span> : null}
            {partScene.visual?.selected ? <span><strong>Visual:</strong> {partScene.visual.selected.title || partScene.visual.selected.asset_id}</span> : null}
          </div>
          {partScene.audio_url ? <audio className="audio-player" controls preload="none" src={partScene.audio_url} /> : null}
        </Modal>
      )}
    </>
  );
}

function BatchOutputLinks({ project, projectId }: { project: any; projectId: string }) {
  const projectIds: string[] = project.video_pack === "default" ? project.batch_projects || [] : [];
  if (!projectIds.length) return null;
  const candidates: any[] = project.batch_candidates || [];
  const shortIds = projectIds.filter((id) => id !== projectId);

  return (
    <Card>
      <CardHead title="Video package" sub="Open each video to check its production status and preview." icon={<Clapperboard size={17} />} />
      <div className="run-steps">
        {shortIds.map((id, index) => (
          <Link className="job-row" to={`/projects/${id}/render`} key={id}>
            <span className="job-title">Short {index + 1} · {candidates[index]?.topic || "News story"}</span>
            <ArrowRight size={15} />
          </Link>
        ))}
        <Link className="job-row" to={`/projects/${projectId}/render`}>
          <span className="job-title">Long roundup · {project.topic}</span>
          <ArrowRight size={15} />
        </Link>
      </div>
    </Card>
  );
}

function QaCheckRow({ check }: { check: any }) {
  const tone = CHECK_TONE[check.status] || "muted";
  const issues: any[] = check.issues || [];
  return (
    <div className={`qa-check qa-check-${check.status}`}>
      <span className={`qa-check-icon ${tone}`}>
        {check.status === "pass" ? <CheckCircle2 size={16} /> : check.status === "warn" ? <AlertTriangle size={16} /> : check.status === "fail" ? <XCircle size={16} /> : <Info size={16} />}
      </span>
      <div className="qa-check-body">
        <div className="qa-check-top">
          <span className="qa-check-label">{check.label || titleCase(check.id)}</span>
          <Pill tone={tone}>{check.status}</Pill>
        </div>
        <div className="qa-check-detail">{check.detail}</div>
        {issues.length > 0 && (
          <ul className="qa-check-issues">
            {issues.map((issue: any, index: number) => (
              <li key={`${issue.code}-${index}`} className={`sev-${issue.severity}`}>
                {issue.scene_id ? <span className="qa-issue-scene">{issue.scene_id}</span> : null}
                {issue.message}
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  );
}
