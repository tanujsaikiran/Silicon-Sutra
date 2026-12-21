import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import {
  AlertTriangle,
  ArrowRight,
  BadgeCheck,
  CheckCircle2,
  Clock3,
  Copy,
  Download,
  ExternalLink,
  FileJson,
  Film,
  Globe2,
  Hash,
  History,
  Info,
  Lock,
  MonitorPlay,
  RefreshCw,
  Send,
  ShieldCheck,
  Sparkles,
  Upload,
  Youtube,
} from "lucide-react";
import { post } from "../lib/api";
import { PLATFORM_LABEL, clock, fmtBytes, fmtDateTime, fmtDim, secondsText, timeAgo } from "../lib/format";
import { useAction, waitForJob } from "../lib/useAction";
import { useStudio } from "../state/StudioContext";
import { Button, Card, CardHead, CopyButton, EmptyState, ErrorBlock, Pill, QaPill, ScoreRing, SectionTitle, Switch } from "../components/UI";

type Ctx = { project: any; projectId: string; refresh: () => Promise<void> };

const PLATFORMS = [
  { id: "instagram", label: "Instagram Reels", note: "9:16 · 1080×1920 · H.264/AAC", icon: Globe2 },
  { id: "youtube", label: "YouTube Shorts", note: "9:16 · #Shorts caption · optional upload", icon: Youtube },
  { id: "tiktok", label: "TikTok", note: "9:16 · caption + hashtags ready", icon: Sparkles },
];

const PRIVACY = [
  { value: "private", label: "Private — only you" },
  { value: "unlisted", label: "Unlisted — link only" },
  { value: "public", label: "Public — publish immediately" },
];

function splitTags(value: string): string[] {
  return value
    .split(/[,\n]+/)
    .map((tag) => tag.trim().replace(/^#/, ""))
    .filter(Boolean);
}

function makeHashtags(tags: string[]): string[] {
  return tags.map((tag) => "#" + tag.replace(/[^A-Za-z0-9_]/g, "")).filter((tag) => tag.length > 1);
}

export default function Export({ project, projectId, refresh }: Ctx) {
  const { config, toast } = useStudio();
  const { busy, run } = useAction();
  const render = project.render || null;
  const qa = project.qa || null;
  const exported = project.export || null;
  const script = project.script || {};
  const providers = config?.providers || {};
  const listing: any[] = project.exports || [];
  const scenes: any[] = project.scenes || [];
  const [tick, setTick] = useState<any>(null);

  const [platform, setPlatform] = useState<string>(exported?.platform || "instagram");
  const [title, setTitle] = useState<string>(exported?.title || script.title || project.topic || "");
  const [caption, setCaption] = useState<string>(exported?.description || script.description || script.hook || "");
  const [tagsText, setTagsText] = useState<string>((exported?.tags || script.tags || []).join(", "));
  const [privacy, setPrivacy] = useState<string>(exported?.privacy || "private");
  const [upload, setUpload] = useState(false);
  const syncedRef = useRef<string>("");

  // Keep the form in sync whenever a new export lands (identified by created_at + id).
  useEffect(() => {
    if (!exported) return;
    const stamp = `${exported.id}|${exported.created_at}`;
    if (syncedRef.current === stamp) return;
    syncedRef.current = stamp;
    setPlatform(exported.platform || "instagram");
    setTitle(exported.title || "");
    setCaption(exported.description || "");
    setTagsText((exported.tags || []).join(", "));
    setPrivacy(exported.privacy || "private");
  }, [exported]);

  const tags = useMemo(() => splitTags(tagsText), [tagsText]);
  const hashtags = useMemo(() => makeHashtags(tags), [tags]);
  const qt = qa?.status || "pending";
  const canExport = Boolean(render) && qt !== "fail";
  const qaFailed = qt === "fail";
  const youtubeReady = Boolean(providers?.youtube?.configured);
  const exportBusy = busy === "export";
  const tickJob = tick?.status === "running" || tick?.status === "queued" ? tick : null;

  const platformLabel = PLATFORM_LABEL[platform] || platform;
  const previewTitle = title.trim() || script.title || project.topic || "Untitled";
  const previewCaption = caption.trim();
  const autosaveText = `${previewCaption}${hashtags.length ? "\n\n" + hashtags.join(" ") : ""}`;

  const prepare = () =>
    run(
      "export",
      async () => {
        setTick(null);
        const started = await post(`/api/projects/${projectId}/export`, {
          platform,
          title: title.trim(),
          caption: caption.trim(),
          tags,
          privacy,
          upload: upload && platform === "youtube",
        });
        const job = await waitForJob(started.job.id, (update) => setTick(update), 5 * 60 * 1000);
        await refresh();
        if (upload && platform === "youtube" && job.result && !job.result.youtube_uploaded) {
          toast("Export prepared, but YouTube upload did not complete", "info");
        }
      },
      upload && platform === "youtube" ? "Export prepared and uploading to YouTube" : "Export package prepared",
    );

  if (!render) {
    return (
      <>
        <SectionTitle eyebrow="Step 07 · Publishing pack" title="Export &amp; publish" sub="Prepare the platform-ready master MP4 with caption, hashtags, credits, sources and metadata." />
        <Card className="stage-empty-card">
          <EmptyState
            icon={<Send size={24} />}
            title="Render the video before exporting"
            text="Exports copy the rendered master and attach attribution, source provenance and platform metadata. Render and pass QA first."
            action={
              <Link to={`/projects/${projectId}/render`} className="btn btn-primary">
                <span>Go to Render &amp; Preview</span>
                <ArrowRight size={15} />
              </Link>
            }
          />
        </Card>
      </>
    );
  }

  const exportVideoUrl = exported?.video_url || (listing[0]?.url ?? "");
  const exportFile = exported?.video?.file || listing[0]?.name || "";

  return (
    <>
      <SectionTitle
        eyebrow="Step 07 · Publishing pack"
        title="Export &amp; publish"
        sub="Package the master MP4 with a platform-specific title, caption and hashtags — plus credits, source links and a machine-readable metadata file for every scene."
        right={
          <>
            <a href={`/api/projects/${projectId}/download/video`} className="btn btn-ghost">
              <Download size={15} />
              <span>Download master</span>
            </a>
            <Link to={`/projects/${projectId}/render`} className="btn btn-ghost">
              <MonitorPlay size={15} />
              <span>Back to preview</span>
            </Link>
          </>
        }
      />

      {qaFailed && (
        <Card className="voice-gate export-gate-fail">
          <div className="voice-gate-icon fail"><AlertTriangle size={20} /></div>
          <div className="voice-gate-text">
            <div className="voice-gate-title">QA has blocking issues — export is locked</div>
            <div className="voice-gate-sub">
              {qa?.fail_count || 0} blocking issue{(qa?.fail_count || 0) === 1 ? "" : "s"} detected
              {(qa?.failed_scenes || []).length ? ` in ${qa.failed_scenes.join(", ")}` : ""}. Regenerate only the failed scenes from the QA report, then export.
            </div>
          </div>
          <div className="voice-gate-actions">
            <Link to={`/projects/${projectId}/render`} className="btn btn-yellow btn-sm">
              <ShieldCheck size={14} />
              <span>Open QA report</span>
            </Link>
          </div>
        </Card>
      )}

      {qa?.status === "warn" && (
        <div className="inline-warning">
          <AlertTriangle size={15} />
          <span>QA passed with {qa.warn_count} warning{qa.warn_count === 1 ? "" : "s"} — review the QA report before publishing.</span>
        </div>
      )}

      <div className="export-summary">
        <Card className="export-master-card">
          <div className="export-master-thumb">
            <img src={render.thumbnail_url} alt="Rendered thumbnail" />
            <span className="export-master-badge"><Film size={12} /> Master</span>
          </div>
          <div className="export-master-info">
            <div className="export-master-title">{previewTitle}</div>
            <div className="export-master-meta">
              <span>{fmtDim(render.width, render.height)}</span>
              <span>{Number(render.fps || 30).toFixed(0)} fps</span>
              <span>{secondsText(render.duration, 2)}</span>
              <span>{fmtBytes(render.size)}</span>
              <span>{(render.voice_engine || "xtts").toUpperCase()} voice</span>
            </div>
            <div className="export-master-pills">
              <QaPill status={qt} />
              {qa && typeof qa.score === "number" ? <Pill tone={qa.score >= 85 ? "green" : "yellow"}>QA score {qa.score}/100</Pill> : null}
              <Pill tone="muted"><Lock size={11} /> Ready to publish</Pill>
            </div>
          </div>
          {qa && typeof qa.score === "number" ? <ScoreRing score={qa.score} size={64} /> : null}
        </Card>
      </div>

      <div className="export-grid">
        {/* Left: export form */}
        <div className="export-form-col">
          <Card>
            <CardHead
              title="Prepare the publishing pack"
              sub="Choose the destination, then refine the copy that ships with the export. Your edits never touch the master video."
              icon={<Send size={17} />}
              right={<Pill tone={exported ? "green" : "muted"}>{exported ? "Export on disk" : "Not exported yet"}</Pill>}
            />

            <div className="form-block">
              <label className="field-label">Platform</label>
              <div className="export-platforms">
                {PLATFORMS.map((item) => {
                  const Icon = item.icon;
                  const active = platform === item.id;
                  return (
                    <button
                      type="button"
                      key={item.id}
                      className={`export-platform ${active ? "active" : ""}`}
                      onClick={() => {
                        setPlatform(item.id);
                        if (item.id !== "youtube") setUpload(false);
                      }}
                    >
                      <span className="export-platform-icon"><Icon size={17} /></span>
                      <span className="export-platform-text">
                        <strong>{item.label}</strong>
                        <em>{item.note}</em>
                      </span>
                      {active ? <CheckCircle2 size={16} className="export-platform-check" /> : null}
                    </button>
                  );
                })}
              </div>
            </div>

            <div className="form-block">
              <label className="field-label" htmlFor="export-title">Title</label>
              <input
                id="export-title"
                className="input"
                maxLength={100}
                value={title}
                onChange={(event) => setTitle(event.target.value)}
                placeholder="A clear, curiosity-driven title"
              />
              <div className="field-foot">
                <span>Shown as the upload title on YouTube and the Reel cover title elsewhere.</span>
                <span className="char-count">{title.length}/100</span>
              </div>
            </div>

            <div className="form-block">
              <label className="field-label" htmlFor="export-caption">Caption / description</label>
              <textarea
                id="export-caption"
                className="textarea"
                rows={5}
                maxLength={2200}
                value={caption}
                onChange={(event) => setCaption(event.target.value)}
                placeholder="Write the post caption or video description"
              />
              <div className="field-foot">
                <span>{previewCaption.trim().split(/\s+/).filter(Boolean).length} words · hashtags are appended automatically after the caption</span>
                <span className="char-count">{caption.length}/2200</span>
              </div>
            </div>

            <div className="form-block">
              <label className="field-label" htmlFor="export-tags">Tags &amp; hashtags</label>
              <input
                id="export-tags"
                className="input"
                value={tagsText}
                onChange={(event) => setTagsText(event.target.value)}
                placeholder="AI, energy, data centers, power grid"
              />
              <div className="field-hint">Comma-separated. Used as platform tags and converted into hashtags for the caption.</div>
              {tags.length > 0 && (
                <div className="export-tag-preview">
                  {tags.slice(0, 12).map((tag, index) => (
                    <span className="tag-chip" key={`${tag}-${index}`}>#{tag.replace(/[^A-Za-z0-9_]/g, "")}</span>
                  ))}
                  {tags.length > 12 && <span className="muted-label">+{tags.length - 12} more</span>}
                </div>
              )}
            </div>

            <div className="form-row two">
              <div className="form-block">
                <label className="field-label" htmlFor="export-privacy">Privacy</label>
                <select id="export-privacy" className="select" value={privacy} onChange={(event) => setPrivacy(event.target.value)}>
                  {PRIVACY.map((option) => (
                    <option value={option.value} key={option.value}>{option.label}</option>
                  ))}
                </select>
                <div className="field-hint">Used by the optional YouTube upload. Instagram and TikTok use it as guidance in the metadata file.</div>
              </div>
              <div className="form-block">
                <label className="field-label">Written to metadata.json</label>
                <div className="export-write-list">
                  <span><CheckCircle2 size={13} /> Master MP4 copy</span>
                  <span><CheckCircle2 size={13} /> Caption, tags &amp; hashtags</span>
                  <span><CheckCircle2 size={13} /> Credits &amp; sources</span>
                </div>
              </div>
            </div>

            {platform === "youtube" && (
              <div className="export-upload-box">
                <Switch
                  checked={upload && youtubeReady}
                  disabled={!youtubeReady}
                  onChange={setUpload}
                  label="Upload to YouTube Shorts after export"
                  hint={
                    youtubeReady
                      ? `OAuth client detected. Uploads as a Short with privacy “${privacy}”.`
                      : "YouTube upload is optional and needs a server-side OAuth client (YOUTUBE_CLIENT_SECRET_FILE / youtube_upload.py). The export still prepares the MP4 + metadata locally."
                  }
                />
                {!youtubeReady && <Pill tone="muted"><Lock size={11} /> Upload unavailable</Pill>}
              </div>
            )}

            {(exportBusy || tickJob) && (
              <div className="export-progress">
                <div className="export-progress-top">
                  <span><RefreshCw size={13} className="spin" /> {tickJob?.message || "Preparing export package…"}</span>
                  <strong>{Math.round(Number(tickJob?.progress ?? 60))}%</strong>
                </div>
                <div className="progress"><div className="progress-fill progress-cyan" style={{ width: `${Math.max(8, Number(tickJob?.progress ?? 60))}%` }} /></div>
              </div>
            )}

            <div className="form-actions">
              <Button
                variant="primary"
                icon={<Send size={16} />}
                loading={exportBusy}
                disabled={!canExport || exportBusy}
                onClick={prepare}
              >
                {exportBusy ? "Preparing export…" : exported ? "Re-prepare export" : "Prepare export package"}
              </Button>
              {exported && (
                <span className="form-note">
                  Last prepared {timeAgo(exported.created_at)} · changing platform or copy and re-exporting creates a fresh package.
                </span>
              )}
            </div>
          </Card>

          {/* Credits */}
          {(exported?.credits?.length || exported?.sources?.length) && (
            <Card>
              <CardHead title="Attribution &amp; sources" sub="Baked into metadata.json so every visual and claim stays audit-friendly." icon={<BadgeCheck size={17} />} />
              {exported?.credits?.length ? (
                <div className="export-credits">
                  <div className="export-subhead"><Film size={14} /> Visual credits</div>
                  {exported.credits.map((credit: any, index: number) => (
                    <div className="export-credit-row" key={`${credit.scene_id}-${index}`}>
                      <span className="export-credit-scene">{credit.scene_id}</span>
                      <div className="export-credit-text">
                        <strong>{credit.title || credit.provider}</strong>
                        <span>
                          {credit.provider}
                          {credit.attribution?.author ? ` · ${credit.attribution.author}` : ""}
                          {credit.attribution?.license ? ` · ${credit.attribution.license}` : ""}
                        </span>
                      </div>
                      {credit.attribution?.page_url ? (
                        <a href={credit.attribution.page_url} target="_blank" rel="noreferrer noopener" className="btn btn-ghost btn-sm">
                          <ExternalLink size={13} />
                          <span>Source</span>
                        </a>
                      ) : (
                        <Pill tone="violet">Studio original</Pill>
                      )}
                    </div>
                  ))}
                </div>
              ) : null}
              {exported?.sources?.length ? (
                <div className="export-credits">
                  <div className="export-subhead"><FileJson size={14} /> Research sources</div>
                  {exported.sources.map((source: any, index: number) => (
                    <div className="export-source-row" key={source.id || index}>
                      <span className="export-credit-scene">{source.id || `S${index + 1}`}</span>
                      <div className="export-credit-text">
                        <strong>{source.title || "Source"}</strong>
                        <span>{source.publisher || "Unknown publisher"}</span>
                      </div>
                      {source.url ? (
                        <a href={source.url} target="_blank" rel="noreferrer noopener" className="btn btn-ghost btn-sm">
                          <ExternalLink size={13} />
                          <span>Open</span>
                        </a>
                      ) : null}
                    </div>
                  ))}
                </div>
              ) : null}
            </Card>
          )}
        </div>

        {/* Right: publishing pack preview + history */}
        <div className="export-preview-col">
          <Card>
            <CardHead
              title="Publishing pack"
              sub={exported ? `${exported.platform_hint}` : "Nothing exported yet — prepare the pack to generate files."}
              icon={<Sparkles size={17} />}
              right={exported ? <Pill tone="green"><CheckCircle2 size={12} /> Ready</Pill> : null}
            />
            {exported ? (
              <>
                <div className="export-pack-video">
                  <video key={exported.video_url || exportFile} src={exported.video_url || exportVideoUrl} poster={render.thumbnail_url} controls playsInline preload="metadata" />
                </div>

                <div className="export-pack-title">{exported.title}</div>
                <div className="export-pack-meta">
                  <Pill tone="yellow">{platformLabel}</Pill>
                  <Pill tone="muted">{exported.privacy}</Pill>
                  {exported.qa ? <Pill tone={exported.qa.status === "pass" ? "green" : exported.qa.status === "warn" ? "yellow" : "red"}>QA {exported.qa.status} · {exported.qa.score}</Pill> : null}
                  <span className="muted-label">Prepared {fmtDateTime(exported.created_at)}</span>
                </div>

                {exported.youtube_uploaded ? (
                  <div className="export-yt-status ok">
                    <CheckCircle2 size={15} />
                    <span>Uploaded to YouTube{exported.youtube_video_id ? ` · video ID ${exported.youtube_video_id}` : ""}</span>
                  </div>
                ) : exported.platform === "youtube" ? (
                  <div className="export-yt-status">
                    <Info size={15} />
                    <span>MP4 and metadata are ready for manual upload to YouTube Shorts — the optional upload was not requested for this export.</span>
                  </div>
                ) : null}

                <div className="export-copy-block">
                  <div className="export-copy-head">
                    <span>Caption</span>
                    <CopyButton text={exported.description || ""} label="Copy caption" className="btn btn-ghost btn-sm" />
                  </div>
                  <div className="export-caption-preview">{exported.description || <em>No caption yet.</em>}</div>
                  {(exported.hashtags || []).length > 0 && (
                    <div className="export-hashtags">
                      {exported.hashtags.map((tag: string) => (
                        <span className="tag-chip" key={tag}>{tag}</span>
                      ))}
                    </div>
                  )}
                  <div className="export-copy-foot">
                    <CopyButton text={[exported.description || "", ...(exported.hashtags || [])].filter(Boolean).join("\n\n")} label="Copy caption + hashtags" className="btn btn-soft btn-sm" />
                    {(exported.tags || []).length > 0 && (
                      <CopyButton text={(exported.tags || []).join(", ")} label="Copy tags" className="btn btn-ghost btn-sm" />
                    )}
                  </div>
                </div>

                <div className="export-downloads">
                  <a href={exported.video_url || exportVideoUrl || "#"} className="btn btn-primary btn-block" download>
                    <Download size={15} />
                    <span>Download publishing MP4{exported.video?.size ? ` · ${fmtBytes(exported.video.size)}` : ""}</span>
                  </a>
                  <div className="export-downloads-row">
                    <a href={`/api/projects/${projectId}/exports/metadata.json`} className="btn btn-soft btn-sm" download>
                      <FileJson size={14} />
                      <span>metadata.json</span>
                    </a>
                    <a href={exported.creative_quality_url || `/api/projects/${projectId}/exports/creative_quality.json`} className="btn btn-soft btn-sm" download>
                      <ShieldCheck size={14} />
                      <span>Creative QA</span>
                    </a>
                    <CopyButton
                      text={JSON.stringify(exported, null, 2)}
                      label="Copy metadata JSON"
                      className="btn btn-ghost btn-sm"
                    />
                  </div>
                </div>

                <div className="export-pack-facts">
                  <div><span>File</span><strong>{exported.video?.file || exportFile}</strong></div>
                  <div><span>Frames</span><strong>{exported.video?.width}×{exported.video?.height} @ {exported.video?.fps} fps</strong></div>
                  <div><span>Duration</span><strong>{secondsText(exported.video?.duration, 2)}</strong></div>
                  <div><span>Scenes</span><strong>{scenes.length}</strong></div>
                  <div><span>Credits</span><strong>{(exported.credits || []).length}</strong></div>
                  <div><span>Sources</span><strong>{(exported.sources || []).length}</strong></div>
                </div>
              </>
            ) : (
              <EmptyState
                icon={<Send size={24} />}
                title="No publishing pack yet"
                text="Hit “Prepare export package” to copy the master MP4 into exports/ and write title, caption, hashtags, credits, sources and QA status into metadata.json."
              />
            )}
          </Card>

          <Card>
            <CardHead title="Export history" sub="Every prepared MP4 lives in the project's exports folder." icon={<History size={17} />} />
            {listing.length ? (
              <div className="export-history">
                {listing.map((item) => (
                  <div className="export-history-row" key={item.name}>
                    <span className="export-history-icon"><Film size={16} /></span>
                    <div className="export-history-text">
                      <strong>{item.name}</strong>
                      <span>{fmtBytes(item.size)} · {timeAgo(item.modified ? new Date((item.modified > 1e12 ? item.modified : item.modified * 1000)).toISOString() : null)}</span>
                    </div>
                    {item.name === (exportFile || item.name) ? <Pill tone="green">Current</Pill> : <Pill tone="muted">Earlier</Pill>}
                    <a href={item.url} className="btn btn-ghost btn-sm" download>
                      <Download size={13} />
                      <span>MP4</span>
                    </a>
                  </div>
                ))}
              </div>
            ) : (
              <div className="muted-block"><History size={15} /> No exports prepared yet.</div>
            )}
          </Card>

          <Card className="export-checklist">
            <CardHead title="Publish checklist" icon={<ShieldCheck size={17} />} />
            <div className="export-check-items">
              <ChecklistRow ok={Boolean(render)} text={`Master rendered · ${render ? `${fmtDim(render.width, render.height)} · ${secondsText(render.duration, 1)}` : "not yet"}`} />
              <ChecklistRow ok={qt === "pass"} warn={qt === "warn"} text={`Automated QA ${qt === "pending" ? "not run" : qt + (typeof qa?.score === "number" ? ` · ${qa.score}/100` : "")}`} />
              <ChecklistRow ok={Boolean(exported)} text={exported ? `Publishing pack prepared · ${platformLabel}` : "Publishing pack not prepared"} />
              <ChecklistRow ok={Boolean(exported?.credits?.length)} text={`Attribution attached for ${(exported?.credits || []).length} visual${(exported?.credits || []).length === 1 ? "" : "s"}`} />
              <ChecklistRow ok={Boolean(exported?.description)} text="Caption and hashtags ready to paste" />
              <ChecklistRow ok={Boolean(exported?.youtube_uploaded)} optional text={exported?.youtube_uploaded ? "Uploaded to YouTube" : "Optional: upload to YouTube Shorts"} />
            </div>
          </Card>
        </div>
      </div>
    </>
  );
}

function ChecklistRow({ ok, warn = false, optional = false, text }: { ok: boolean; warn?: boolean; optional?: boolean; text: string }) {
  return (
    <div className={`export-check-row ${ok ? "ok" : warn ? "warn" : optional ? "optional" : "pending"}`}>
      {ok ? <CheckCircle2 size={16} /> : warn ? <AlertTriangle size={16} /> : <span className="export-check-dot" />}
      <span>{text}</span>
    </div>
  );
}
