import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import {
  AlertTriangle,
  ArrowRight,
  BadgeCheck,
  CheckCircle2,
  Clapperboard,
  ExternalLink,
  Eye,
  Film,
  Image as ImageIcon,
  Layers,
  Lock,
  Play,
  RefreshCw,
  Search,
  ShieldCheck,
  Sparkles,
  ThumbsUp,
  Unlock,
  Wand2,
  X,
} from "lucide-react";
import { post } from "../lib/api";
import { ACTIVE_STATUSES, PROVIDER_LABEL, VISUAL_TYPES, aspectFor, clock, fmtDim, titleCase } from "../lib/format";
import { useAction } from "../lib/useAction";
import { Button, Card, CardHead, EmptyState, Modal, Pill, ScoreRing, SectionTitle } from "../components/UI";
import StickerStudio from "../components/StickerStudio";

type Ctx = { project: any; projectId: string; refresh: () => Promise<void> };

function isOriginal(asset: any): boolean {
  return asset?.provider === "silicon_sutra" || asset?.provider === "gemini" || asset?.kind === "graphic";
}

function isVideoUrl(url?: string | null): boolean {
  if (!url) return false;
  return /\.(mp4|webm|mov|m4v)(\?|#|$)/i.test(url);
}

export default function Storyboard({ project, projectId, refresh }: Ctx) {
  const { busy, run } = useAction();
  const working = ACTIVE_STATUSES.has(project.status);
  const scenes: any[] = project.scenes || [];
  const approved = Boolean(project.approval?.approved);

  const [altSceneId, setAltSceneId] = useState<string | null>(null);
  const [previewAsset, setPreviewAsset] = useState<any | null>(null);
  const [regenSceneId, setRegenSceneId] = useState<string | null>(null);
  const [previewScene, setPreviewScene] = useState<any | null>(null);

  const altScene = useMemo(() => scenes.find((scene) => scene.scene_id === altSceneId) || null, [scenes, altSceneId]);
  const counts = useMemo(() => {
    const withVisual = scenes.filter((scene) => scene.visual?.selected?.asset_id).length;
    const stock = scenes.filter((scene) => {
      const selected = scene.visual?.selected;
      return selected && !isOriginal(selected);
    }).length;
    const originals = withVisual - stock;
    return { withVisual, stock, originals, total: scenes.length };
  }, [scenes]);

  if (!scenes.length) {
    return (
      <Card className="stage-empty-card">
        <EmptyState
          icon={<Clapperboard size={24} />}
          title="No scene plan yet"
          text="Write the script first — it produces the scene breakdown, visual briefs and search queries the storyboard searches against."
          action={
            <Link to={`/projects/${projectId}/script`} className="btn btn-primary">
              <span>Go to Script</span>
              <ArrowRight size={15} />
            </Link>
          }
        />
      </Card>
    );
  }

  const searchAll = () => run("all", () => post(`/api/projects/${projectId}/visuals/search-all`, {}), "Searching visuals for every scene");

  const searchScene = (sceneId: string) =>
    run(`search:${sceneId}`, () => post(`/api/projects/${projectId}/scenes/${sceneId}/visuals/search`, {}), `Searching fresh visuals for ${sceneId}`);

  const approve = () => run("approve", () => post(`/api/projects/${projectId}/approve`, { approved: true }), "Storyboard approved");
  const withdraw = () => run("withdraw", () => post(`/api/projects/${projectId}/approve`, { approved: false }), "Approval withdrawn");

  return (
    <>
      <SectionTitle
        eyebrow="Step 02 · Visual intelligence"
        title="Storyboard review"
        sub="Every scene gets real stock footage, a photograph or an original graphic — ranked for relevance, subject accuracy, quality, framing and diversity. Swap any pick or search again before approving."
        right={
          <>
            <Button variant="ghost" icon={<RefreshCw size={15} />} loading={busy === "all"} disabled={working} onClick={searchAll}>
              Search all visuals
            </Button>
            {approved ? (
              <Button variant="ghost" icon={<Unlock size={15} />} loading={busy === "withdraw"} disabled={working} onClick={withdraw}>
                Withdraw approval
              </Button>
            ) : (
              <Button
                variant="yellow"
                icon={<BadgeCheck size={16} />}
                loading={busy === "approve"}
                disabled={working || counts.withVisual < counts.total}
                title={counts.withVisual < counts.total ? "Every scene needs a selected visual first" : "Approve storyboard for voice and render"}
                onClick={approve}
              >
                Approve storyboard
              </Button>
            )}
          </>
        }
      />

      <Card className={`review-bar ${approved ? "approved" : ""}`}>
        <div className="review-bar-main">
          <div className="review-stat">
            <span className="review-stat-value">{counts.withVisual}<small>/{counts.total}</small></span>
            <span className="review-stat-label">scenes with a visual</span>
          </div>
          <div className="review-stat">
            <span className="review-stat-value">{counts.stock}</span>
            <span className="review-stat-label">stock / photo picks</span>
          </div>
          <div className="review-stat">
            <span className="review-stat-value">{counts.originals}</span>
            <span className="review-stat-label">original graphics</span>
          </div>
          <div className="review-bar-note">
            {approved ? (
              <>
                <CheckCircle2 size={16} />
                <span>
                  Approved {approvedAtLabel(project.approval?.approved_at)}. You can synthesize voice and render now.
                </span>
              </>
            ) : (
              <>
                <ShieldCheck size={16} />
                <span>Human gate: voice synthesis and rendering only run after you approve this storyboard (or enable auto-approve in Settings).</span>
              </>
            )}
          </div>
        </div>
        {approved && (
          <Link to={`/projects/${projectId}/voice`} className="btn btn-primary btn-sm">
            <span>Continue to voice</span>
            <ArrowRight size={14} />
          </Link>
        )}
      </Card>

      <div className="storyboard-grid">
        {scenes.map((scene) => {
          const selected = scene.visual?.selected;
          const alternatives = scene.visual?.alternatives || [];
          const notes: string[] = scene.visual?.notes || [];
          const score = selected?.score || {};
          return (
            <Card className="sb-card" key={scene.scene_id}>
              <div className="sb-media">
                {selected ? (
                  selected.kind === "video" && !isOriginal(selected) ? (
                    <button type="button" className="sb-thumb-btn" onClick={() => setPreviewAsset(selected)} aria-label={`Preview ${scene.scene_id} visual`}>
                      {(() => {
                        const thumbSrc = selected.poster_url || (!isVideoUrl(selected.thumb_url) ? selected.thumb_url : "");
                        if (thumbSrc) {
                          return <img src={thumbSrc} alt={selected.title || scene.scene_id} loading="lazy" />;
                        }
                        return <video src={selected.local_url || selected.preview_url || selected.thumb_url} preload="metadata" muted playsInline />;
                      })()}
                      <span className="sb-play"><Play size={18} /></span>
                      {selected.duration ? <span className="sb-duration">{clock(selected.duration)}</span> : null}
                    </button>
                  ) : (
                    <button type="button" className="sb-thumb-btn" onClick={() => setPreviewAsset(selected)} aria-label={`Preview ${scene.scene_id} visual`}>
                      <img src={selected.thumb_url || selected.local_url} alt={selected.title || scene.scene_id} loading="lazy" />
                      {isOriginal(selected) ? <span className="sb-origin-badge"><Sparkles size={12} /> Original</span> : null}
                      <span className="sb-zoom"><Eye size={16} /></span>
                    </button>
                  )
                ) : (
                  <div className="sb-media-empty">
                    <ImageIcon size={26} />
                    <span>No visual selected</span>
                  </div>
                )}
                <span className="sb-scene-tag">{scene.scene_id}</span>
                <span className="sb-type-tag">{VISUAL_TYPES[scene.visual_type] || titleCase(scene.visual_type)}</span>
              </div>

              <div className="sb-body">
                <div className="sb-title-row">
                  <div>
                    <div className="sb-caption">{scene.caption || "Untitled scene"}</div>
                    <div className="sb-sub">
                      {clock(scene.start_time)} → {clock(scene.end_time)} · {titleCase(scene.camera_motion || "static")}
                    </div>
                  </div>
                  {selected ? (
                    <ScoreRing score={score.total} size={50} label={`Visual match ${Math.round(Number(score.total || 0))}`} />
                  ) : null}
                </div>

                <p className="sb-narration">{scene.narration}</p>

                <StickerStudio
                  projectId={projectId}
                  scene={scene}
                  disabled={working}
                  onPreview={setPreviewScene}
                  refresh={refresh}
                />

                {selected ? (
                  <>
                    <div className="sb-pick">
                      <div className="sb-pick-top">
                        <Pill tone={isOriginal(selected) ? "violet" : "cyan"}>
                          {isOriginal(selected) ? <Sparkles size={11} /> : selected.kind === "video" ? <Film size={11} /> : <ImageIcon size={11} />}
                          {PROVIDER_LABEL[selected.provider] || selected.provider || "Asset"}
                        </Pill>
                        {selected.kind !== "graphic" && (
                          <span className="sb-dim">
                            {fmtDim(selected.width, selected.height)} · {aspectFor(selected.width, selected.height)}
                          </span>
                        )}
                        {selected.is_ai_generated ? <Pill tone="yellow">AI-generated</Pill> : null}
                        {selected.is_low_quality ? <Pill tone="yellow">Low quality</Pill> : null}
                      </div>
                      {selected.title && !isOriginal(selected) && <div className="sb-asset-title">{selected.title}</div>}
                      {score.reasons?.length ? (
                        <ul className="sb-reasons">
                          {score.reasons.slice(0, 3).map((reason: string) => (
                            <li key={reason}>{reason}</li>
                          ))}
                        </ul>
                      ) : null}
                      {Array.isArray(selected.score?.components) || score.semantic !== undefined ? (
                        <div className="score-bars">
                          <ScoreBar label="Semantic" value={score.semantic} />
                          <ScoreBar label="Subject" value={score.subject} />
                          <ScoreBar label="Quality" value={score.quality} />
                          <ScoreBar label="Framing" value={score.aspect} />
                          <ScoreBar label="Diversity" value={score.diversity} />
                        </div>
                      ) : null}
                      {selected.attribution?.author || selected.attribution?.page_url ? (
                        <div className="sb-credit">
                          <span>Credit: {selected.attribution?.author || PROVIDER_LABEL[selected.provider]}</span>
                          {selected.attribution?.page_url && (
                            <a href={selected.attribution.page_url} target="_blank" rel="noreferrer noopener">
                              {selected.attribution?.license || "Source"} <ExternalLink size={11} />
                            </a>
                          )}
                        </div>
                      ) : isOriginal(selected) ? (
                        <div className="sb-credit"><span>Original graphic generated by Silicon Sutra Studio</span></div>
                      ) : null}
                      {notes.length > 0 && (
                        <div className="sb-notes">
                          <AlertTriangle size={13} />
                          <span>{notes.join(" ")}</span>
                        </div>
                      )}
                    </div>
                  </>
                ) : (
                  <div className="sb-no-pick">Search to find footage, photos or an original graphic for this scene.</div>
                )}

                <div className="sb-queries">
                  <Search size={13} />
                  <div className="sb-query-chips">
                    {(scene.visual?.queries || [scene.primary_search_query, ...(scene.alternative_search_queries || [])]).slice(0, 4).map((query: string) => (
                      <span key={query}>{query}</span>
                    ))}
                  </div>
                </div>

                <div className="sb-actions">
                  <Button
                    variant="soft"
                    size="sm"
                    icon={<RefreshCw size={14} />}
                    loading={busy === `search:${scene.scene_id}`}
                    disabled={working}
                    onClick={() => searchScene(scene.scene_id)}
                  >
                    {selected ? "Search again" : "Find visuals"}
                  </Button>
                  <Button variant="ghost" size="sm" icon={<Layers size={14} />} disabled={!selected && !alternatives.length} onClick={() => setAltSceneId(scene.scene_id)}>
                    Alternatives{selected || alternatives.length ? ` (${alternatives.length + (selected ? 1 : 0)})` : ""}
                  </Button>
                  <Button variant="ghost" size="sm" icon={<Wand2 size={14} />} disabled={working} onClick={() => setRegenSceneId(scene.scene_id)}>
                    Rewrite scene
                  </Button>
                </div>
              </div>
            </Card>
          );
        })}
      </div>

      {altScene && (
        <AlternativesModal
          projectId={projectId}
          scene={altScene}
          onClose={() => setAltSceneId(null)}
          onPreview={(asset) => setPreviewAsset(asset)}
        />
      )}

      {previewAsset && <AssetPreviewModal asset={previewAsset} onClose={() => setPreviewAsset(null)} />}

      {previewScene && (
        <SceneStickerPreview
          scene={previewScene}
          portrait={project.format !== "long"}
          onClose={() => setPreviewScene(null)}
        />
      )}

      {regenSceneId && (
        <RegenerateSceneModal
          projectId={projectId}
          scene={scenes.find((scene) => scene.scene_id === regenSceneId)}
          working={working}
          onClose={() => setRegenSceneId(null)}
        />
      )}
    </>
  );
}

function SceneStickerPreview({
  scene,
  portrait,
  onClose,
}: {
  scene: any;
  portrait: boolean;
  onClose: () => void;
}) {
  const asset = scene.visual?.selected || {};
  const metadata = scene.visual_metadata || {};
  const videoUrl = asset.kind === "video"
    ? asset.local_url || asset.preview_url
    : "";
  const imageUrl = asset.poster_url || asset.thumb_url || asset.local_url || asset.preview_url || "";
  const stickerUrl = metadata.sticker_id && metadata.sticker_id !== "none"
    ? `/api/stickers/${metadata.sticker_id}/preview?animation_type=${encodeURIComponent(metadata.animation_type || "fade_in")}&sequence_id=${encodeURIComponent(metadata.sequence_id || "none")}`
    : "";
  const position = String(metadata.screen_position || "upper_right");

  return (
    <Modal open onClose={onClose} title="Scene illustration preview" subtitle={`${scene.scene_id} · ${scene.caption || "Untitled scene"}`} wide>
      <div className={`sticker-scene-preview ${portrait ? "portrait" : "landscape"}`}>
        {videoUrl && isVideoUrl(videoUrl) ? (
          <video src={videoUrl} poster={imageUrl || undefined} autoPlay loop muted playsInline />
        ) : imageUrl ? (
          <img className="sticker-scene-background" src={imageUrl} alt="" />
        ) : (
          <div className="sticker-scene-placeholder">Silicon Sutra · Original scene preview</div>
        )}
        <div className="sticker-scene-shade" />
        <div className="sticker-scene-title">{scene.caption || scene.primary_search_query}</div>
        {stickerUrl && (
          <img
            className={`sticker-scene-art position-${position}`}
            src={stickerUrl}
            alt={`${metadata.primary_concept || metadata.sticker_id} animated illustration`}
            style={{ width: `${(portrait ? 28 : 16) * Number(metadata.scale || 1)}%` }}
          />
        )}
        <div className="sticker-scene-caption">{scene.narration}</div>
        <div className="sticker-scene-brand">SILICON SUTRA · SCENE PREVIEW</div>
      </div>
      <p className="sticker-preview-note">Preview uses a representative still from the selected visual; final footage motion, word-timed captions, and narration are composed during render.</p>
    </Modal>
  );
}

function ScoreBar({ label, value }: { label: string; value?: number }) {
  const pct = Math.max(0, Math.min(100, Number(value || 0)));
  return (
    <div className="score-bar">
      <span>{label}</span>
      <div className="score-bar-track"><i style={{ width: `${pct}%` }} /></div>
      <strong>{Math.round(pct)}</strong>
    </div>
  );
}

// --- Alternatives -------------------------------------------------------------------

function AlternativesModal({
  projectId,
  scene,
  onClose,
  onPreview,
}: {
  projectId: string;
  scene: any;
  onClose: () => void;
  onPreview: (asset: any) => void;
}) {
  const { busy, run } = useAction();
  const [pending, setPending] = useState<string | null>(null);
  const [pendingId, setPendingId] = useState<string | null>(null);
  const selected = scene.visual?.selected;
  const alternatives: any[] = scene.visual?.alternatives || [];
  const candidates = useMemo(() => {
    const list = [...(selected ? [{ ...selected, _selected: true }] : []), ...alternatives];
    return list;
  }, [alternatives, selected]);

  useEffect(() => {
    if (pendingId && selected?.asset_id === pendingId) {
      setPendingId(null);
      onClose();
    }
  }, [pendingId, selected?.asset_id, onClose]);

  const useAsset = async (asset: any) => {
    if (asset.asset_id === selected?.asset_id) return;
    setPendingId(asset.asset_id);
    const result = await run("use", () => post(`/api/projects/${projectId}/scenes/${scene.scene_id}/visuals/select`, { asset_id: asset.asset_id }), "Selected visual is being downloaded");
    if (!result) setPendingId(null);
  };

  const searchAgain = () =>
    run("search", () => post(`/api/projects/${projectId}/scenes/${scene.scene_id}/visuals/search`, {}), `Searching fresh visuals for ${scene.scene_id}`);

  return (
    <Modal
      open
      wide
      onClose={onClose}
      title={`Alternatives · ${scene.scene_id}`}
      subtitle={scene.caption ? `${scene.caption} — pick the strongest match for the narration` : "Pick the strongest match for the narration"}
      footer={
        <>
          <span className="modal-foot-note">{candidates.length} ranked candidate{candidates.length === 1 ? "" : "s"} saved for this scene</span>
          <Button variant="ghost" onClick={onClose}>Close</Button>
          <Button variant="soft" icon={<RefreshCw size={15} />} loading={busy === "search"} onClick={searchAgain}>
            Search fresh candidates
          </Button>
        </>
      }
    >
      <div className="alt-scene-quote">
        <div className="alt-scene-direction"><strong>Visual brief:</strong> {scene.visual_description}</div>
        <div className="alt-scene-narration">“{scene.narration}”</div>
      </div>
      {candidates.length ? (
        <div className="alt-grid">
          {candidates.map((asset: any) => {
            const isCurrent = selected?.asset_id === asset.asset_id;
            const isPending = pendingId === asset.asset_id;
            const score = asset.score || {};
            return (
              <div className={`alt-card ${isCurrent ? "current" : ""}`} key={asset.asset_id}>
                <div className="alt-thumb" onClick={() => onPreview(asset)} role="button" tabIndex={0} onKeyDown={(event) => event.key === "Enter" && onPreview(asset)}>
                  {(() => {
                    const thumbSrc = asset.poster_url || (!isVideoUrl(asset.thumb_url) ? asset.thumb_url : "");
                    if (thumbSrc) {
                      return <img src={thumbSrc} alt={asset.title || asset.asset_id} loading="lazy" />;
                    }
                    if (asset.kind === "video") {
                      return <video src={asset.local_url || asset.preview_url || asset.thumb_url} preload="metadata" muted playsInline />;
                    }
                    return <img src={asset.thumb_url || asset.preview_url} alt={asset.title || asset.asset_id} loading="lazy" />;
                  })()}
                  {asset.kind === "video" && !isOriginal(asset) ? <span className="sb-play small"><Play size={14} /></span> : null}
                  {asset.duration ? <span className="sb-duration">{clock(asset.duration)}</span> : null}
                  {isCurrent && <span className="alt-current-flag"><CheckCircle2 size={13} /> In use</span>}
                </div>
                <div className="alt-info">
                  <div className="alt-top">
                    <Pill tone={isOriginal(asset) ? "violet" : "cyan"}>
                      {isOriginal(asset) ? <Sparkles size={11} /> : asset.kind === "video" ? <Film size={11} /> : <ImageIcon size={11} />}
                      {PROVIDER_LABEL[asset.provider] || asset.provider}
                    </Pill>
                    <Pill tone={Number(score.total) >= 75 ? "green" : Number(score.total) >= 55 ? "yellow" : "red"}>{Math.round(Number(score.total || 0))} match</Pill>
                  </div>
                  <div className="alt-title">{isOriginal(asset) ? (asset.kind === "graphic" ? "Original graphic" : asset.title || "Original asset") : asset.title || asset.asset_id}</div>
                  {asset.kind !== "graphic" && (
                    <div className="alt-dim">
                      {fmtDim(asset.width, asset.height)} · {aspectFor(asset.width, asset.height)}
                      {asset.attribution?.author ? ` · ${asset.attribution.author}` : ""}
                    </div>
                  )}
                  {score.reasons?.length ? (
                    <ul className="alt-reasons">
                      {score.reasons.slice(0, 3).map((reason: string) => (
                        <li key={reason}>{reason}</li>
                      ))}
                    </ul>
                  ) : null}
                  <div className="alt-actions">
                    <Button
                      variant={isCurrent ? "ghost" : "primary"}
                      size="sm"
                      block
                      icon={isCurrent ? <CheckCircle2 size={14} /> : <ThumbsUp size={14} />}
                      loading={isPending || (busy === "use" && pending === asset.asset_id)}
                      disabled={isCurrent || Boolean(pendingId)}
                      onClick={() => useAsset(asset)}
                    >
                      {isCurrent ? "Currently selected" : "Use this visual"}
                    </Button>
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      ) : (
        <EmptyState icon={<Layers size={22} />} title="No alternatives saved yet" text="Run a fresh search to fetch candidates for this scene." />
      )}
    </Modal>
  );
}

// --- Preview modal -----------------------------------------------------------------------

function AssetPreviewModal({ asset, onClose }: { asset: any; onClose: () => void }) {
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const src = asset.local_url || asset.preview_url || asset.local_path;
  return (
    <Modal open wide onClose={onClose} title={asset.title || asset.asset_id} subtitle={`${PROVIDER_LABEL[asset.provider] || asset.provider} · ${fmtDim(asset.width, asset.height)} · ${aspectFor(asset.width, asset.height)}${asset.duration ? ` · ${clock(asset.duration)}` : ""}`}>
      <div className="preview-stage">
        {asset.kind === "video" ? (
          <video ref={videoRef} src={src} poster={asset.thumb_url || asset.poster_url} controls autoPlay playsInline loop />
        ) : (
          <img src={src} alt={asset.title || asset.asset_id} />
        )}
      </div>
      {asset.description && <p className="preview-desc">{asset.description}</p>}
      <div className="preview-meta">
        <span><strong>Asset:</strong> {asset.asset_id}</span>
        {asset.source_query && <span><strong>Found via:</strong> {asset.source_query}</span>}
        {asset.attribution?.author && <span><strong>Credit:</strong> {asset.attribution.author} ({asset.attribution.license || "licensed"})</span>}
        {asset.attribution?.page_url && (
          <a href={asset.attribution.page_url} target="_blank" rel="noreferrer noopener">
            Open source page <ExternalLink size={12} />
          </a>
        )}
        {isOriginal(asset) && <span><strong>Origin:</strong> generated in-studio from the scene brief — never passed off as real footage</span>}
      </div>
      {asset.score?.reasons?.length ? (
        <ul className="sb-reasons preview-reasons">
          {asset.score.reasons.map((reason: string) => (
            <li key={reason}>{reason}</li>
          ))}
        </ul>
      ) : null}
    </Modal>
  );
}

// --- Regenerate scene ----------------------------------------------------------------------

function RegenerateSceneModal({
  projectId,
  scene,
  working,
  onClose,
}: {
  projectId: string;
  scene: any;
  working: boolean;
  onClose: () => void;
}) {
  const { busy, run } = useAction();
  const [notes, setNotes] = useState("");
  if (!scene) return null;
  const submit = async () => {
    const result = await run(
      "regen",
      () => post(`/api/projects/${projectId}/scenes/${scene.scene_id}/regenerate`, { instructions: notes }),
      `${scene.scene_id} is being rewritten`,
    );
    if (result) onClose();
  };
  return (
    <Modal
      open
      onClose={onClose}
      title={`Rewrite ${scene.scene_id}`}
      subtitle="Rewrites narration + visual plan for this scene only. Resets its visual, voice, render and storyboard approval."
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>Cancel</Button>
          <Button variant="primary" icon={<Wand2 size={16} />} loading={busy === "regen"} disabled={working} onClick={submit}>
            Rewrite scene
          </Button>
        </>
      }
    >
      <div className="alt-scene-narration current">“{scene.narration}”</div>
      <label className="field-label" htmlFor="sb-regen-notes">Direction for Gemini</label>
      <textarea
        id="sb-regen-notes"
        className="textarea"
        placeholder="e.g. Focus on the grid operator's response and make the visual easier to film."
        value={notes}
        onChange={(event) => setNotes(event.target.value)}
      />
      {working && <p className="field-hint">Another job is running — the rewrite will queue behind it.</p>}
    </Modal>
  );
}

function approvedAtLabel(value: any): string {
  if (value === null || value === undefined || value === "") return "just now";
  if (typeof value === "number") {
    const ms = value > 1e12 ? value : value * 1000;
    return new Date(ms).toLocaleString();
  }
  const text = String(value);
  const parsed = Date.parse(text);
  return Number.isNaN(parsed) ? text : new Date(parsed).toLocaleString();
}
