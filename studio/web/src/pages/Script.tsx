import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import {
  AlertTriangle,
  ArrowRight,
  BookOpenCheck,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  CircleAlert,
  Clapperboard,
  ExternalLink,
  FileText,
  ListChecks,
  PencilLine,
  RefreshCw,
  Search,
  ShieldCheck,
  Sparkles,
  Wand2,
  X,
} from "lucide-react";
import { patch, post } from "../lib/api";
import { ACTIVE_STATUSES, CAMERA_MOTIONS, TRANSITIONS, VISUAL_TYPES, clock, timeAgo, titleCase } from "../lib/format";
import { useAction } from "../lib/useAction";
import {
  Button,
  Card,
  CardHead,
  EmptyState,
  Modal,
  Pill,
  SectionTitle,
  Spinner,
} from "../components/UI";

type Ctx = { project: any; projectId: string; refresh: () => Promise<void> };

export default function Script({ project, projectId }: Ctx) {
  const { busy, run } = useAction();
  const working = ACTIVE_STATUSES.has(project.status);
  const research = project.research;
  const script = project.script;
  const scenes: any[] = project.scenes || [];
  const audit = project.audit;
  const summary = project.summary || {};

  const [instructions, setInstructions] = useState("");
  const [rewriteOpen, setRewriteOpen] = useState(false);
  const [rewriteNotes, setRewriteNotes] = useState("");
  const [showSources, setShowSources] = useState(false);

  const sourcesById = useMemo(() => {
    const map: Record<string, any> = {};
    for (const source of research?.sources || []) map[source.id] = source;
    return map;
  }, [research]);

  const runResearch = (force = false) =>
    run("research", () => post(`/api/projects/${projectId}/research`, { force }), force ? "Refreshing research" : "Research started");

  const writeScript = (note = instructions, force = false) =>
    run("script", () => post(`/api/projects/${projectId}/script`, { instructions: note, force }), "Writing script and scene plan");

  const runAudit = () => run("audit", () => post(`/api/projects/${projectId}/script/audit`, {}), "Fact audit started");

  const rewriteScript = async () => {
    const result = await writeScript(rewriteNotes, true);
    if (result) {
      setRewriteOpen(false);
      setRewriteNotes("");
    }
  };

  return (
    <>
      <SectionTitle
        eyebrow="Step 01 · Editorial"
        title="Research & script"
        sub="A sourced factual brief becomes a structured scene plan with narration, visual direction and search queries — then a second AI pass fact-checks every claim."
        right={
          <>
            <Pill tone={research ? "cyan" : "muted"}>
              <BookOpenCheck size={12} /> {research ? `Research · ${research.quality || "ok"}` : "Research pending"}
            </Pill>
            <Pill tone={script ? "cyan" : "muted"}>
              <FileText size={12} /> {script ? `${scenes.length} scenes · ~${Math.round(summary.words || 0)} words` : "Script pending"}
            </Pill>
            {audit ? (
              <Pill tone={audit.overall === "pass" ? "green" : audit.overall === "warn" ? "yellow" : "red"}>
                <ShieldCheck size={12} /> Fact audit · {audit.overall}
              </Pill>
            ) : null}
          </>
        }
      />

      {/* ---- Research stage ---- */}
      {!research ? (
        <Card className="stage-empty-card">
          <EmptyState
            icon={<Search size={24} />}
            title={working && project.stage === "research" ? "Gathering sources…" : "Start with research"}
            text={
              <>
                The studio pulls matching articles from trusted RSS feeds, Google News and any source URLs you supplied, then asks Gemini to write a
                factual brief: key facts with source references, entities, unknowns and visual constraints.
              </>
            }
            action={
              <Button
                variant="primary"
                size="lg"
                icon={<Sparkles size={17} />}
                loading={busy === "research" || (working && project.stage === "research")}
                disabled={working}
                onClick={() => runResearch(false)}
              >
                Run research
              </Button>
            }
          />
        </Card>
      ) : (
        <Card className="research-card">
          <CardHead
            title="Factual brief"
            sub={`${research.key_facts?.length || 0} key facts · ${research.sources?.length || 0} sources · quality ${research.quality || "—"} · researched ${timeAgo(research.researched_at)}`}
            icon={<BookOpenCheck size={17} />}
            right={
              <Button variant="ghost" size="sm" icon={<RefreshCw size={14} />} loading={busy === "research"} disabled={working} onClick={() => runResearch(true)}>
                Refresh research
              </Button>
            }
          />
          <div className="research-grid">
            <div className="research-main">
              <div className="brief-block">
                <div className="brief-label">Summary</div>
                <p className="brief-text">{research.summary}</p>
              </div>
              {research.angle && (
                <div className="brief-block">
                  <div className="brief-label">Angle</div>
                  <p className="brief-text">{research.angle}</p>
                </div>
              )}
              <div className="brief-block">
                <div className="brief-label">Key facts</div>
                <ol className="fact-list">
                  {(research.key_facts || []).map((fact: any, index: number) => (
                    <li key={index} className="fact-item">
                      <span className="fact-num">{index + 1}</span>
                      <div className="fact-body">
                        <span>{fact.fact}</span>
                        <div className="fact-meta">
                          {fact.source_ref && <span className="ref-chip">{fact.source_ref}</span>}
                          {fact.confidence && <Pill tone={fact.confidence === "confirmed" ? "green" : fact.confidence === "reported" ? "cyan" : "yellow"}>{titleCase(fact.confidence)}</Pill>}
                        </div>
                      </div>
                    </li>
                  ))}
                  {!research.key_facts?.length && <li className="muted-block">No key facts were extracted.</li>}
                </ol>
              </div>
            </div>
            <div className="research-side">
              {research.audience && (
                <div className="brief-block">
                  <div className="brief-label">Audience</div>
                  <p className="brief-text small">{research.audience}</p>
                </div>
              )}
              {research.entities?.length ? (
                <div className="brief-block">
                  <div className="brief-label">Entities</div>
                  <div className="chip-row">
                    {research.entities.slice(0, 10).map((entity: any, index: number) => (
                      <span className="entity-chip" key={index} title={entity.context}>
                        <strong>{entity.name}</strong>
                        {entity.type ? <small>{entity.type}</small> : null}
                      </span>
                    ))}
                  </div>
                </div>
              ) : null}
              {research.unknowns?.length ? (
                <div className="brief-block">
                  <div className="brief-label">Still unknown</div>
                  <ul className="bullet-list warn-list">
                    {research.unknowns.slice(0, 6).map((item: string, index: number) => (
                      <li key={index}>{item}</li>
                    ))}
                  </ul>
                </div>
              ) : null}
              {research.visual_constraints?.length ? (
                <div className="brief-block">
                  <div className="brief-label">Visual guardrails</div>
                  <ul className="bullet-list">
                    {research.visual_constraints.slice(0, 6).map((item: string, index: number) => (
                      <li key={index}>{item}</li>
                    ))}
                  </ul>
                </div>
              ) : null}
            </div>
          </div>

          <div className="sources-block">
            <button type="button" className="sources-toggle" onClick={() => setShowSources((value) => !value)}>
              <span>
                <ListChecks size={15} /> Sources used ({research.sources?.length || 0})
              </span>
              {showSources ? <ChevronUp size={16} /> : <ChevronDown size={16} />}
            </button>
            {showSources && (
              <div className="sources-list">
                {(research.sources || []).map((source: any) => (
                  <a key={source.id} className="source-row" href={source.url} target="_blank" rel="noreferrer noopener">
                    <span className="ref-chip">{source.id}</span>
                    <span className="source-text">
                      <strong>{source.title}</strong>
                      <small>
                        {source.publisher || "Source"}
                        {source.published ? ` · ${source.published}` : ""}
                      </small>
                    </span>
                    <ExternalLink size={14} />
                  </a>
                ))}
              </div>
            )}
          </div>
        </Card>
      )}

      {/* ---- Audit ---- */}
      {audit && (
        <Card className={`audit-card audit-${audit.overall}`}>
          <CardHead
            title={
              <span className="audit-title">
                <ShieldCheck size={17} /> Fact audit
                <Pill tone={audit.overall === "pass" ? "green" : audit.overall === "warn" ? "yellow" : "red"}>{audit.overall?.toUpperCase?.() || audit.overall}</Pill>
              </span>
            }
            sub={`Checked ${timeAgo(audit.audited_at)} against the factual brief · ${audit.unsupported_claims?.length || 0} unsupported claims · ${audit.risky_visuals?.length || 0} risky visuals`}
            right={
              <Button variant="ghost" size="sm" icon={<RefreshCw size={14} />} loading={busy === "audit"} disabled={working} onClick={runAudit}>
                Re-run audit
              </Button>
            }
          />
          <div className="audit-body">
            {audit.unsupported_claims?.length ? (
              <div>
                <div className="brief-label">Unsupported or overstated claims</div>
                <ul className="bullet-list warn-list">
                  {audit.unsupported_claims.map((claim: string, index: number) => (
                    <li key={index}>{typeof claim === "string" ? claim : JSON.stringify(claim)}</li>
                  ))}
                </ul>
              </div>
            ) : null}
            {audit.risky_visuals?.length ? (
              <div>
                <div className="brief-label">Risky visual directions</div>
                <ul className="bullet-list">
                  {audit.risky_visuals.map((item: any, index: number) => (
                    <li key={index}>{typeof item === "string" ? item : JSON.stringify(item)}</li>
                  ))}
                </ul>
              </div>
            ) : null}
            {audit.notes?.length ? (
              <ul className="bullet-list ok-list">
                {audit.notes.map((note: string, index: number) => (
                  <li key={index}>{note}</li>
                ))}
              </ul>
            ) : null}
          </div>
        </Card>
      )}

      {/* ---- Script stage ---- */}
      {!script ? (
        research ? (
          <Card className="script-start-card">
            <CardHead
              title="Write the script & scene plan"
              sub="Gemini turns the brief into a tight, filmable script: hook, narration per scene, search queries, visual type, camera motion, captions and emphasis words."
              icon={<FileText size={17} />}
            />
            <label className="field-label" htmlFor="script-notes">
              Creative notes <span className="field-optional">optional</span>
            </label>
            <textarea
              id="script-notes"
              className="textarea"
              placeholder="e.g. Open with the Texas grid numbers, keep a skeptical tone, end with what to watch next."
              value={instructions}
              onChange={(event) => setInstructions(event.target.value)}
            />
            <div className="form-actions">
              <Button
                variant="primary"
                size="lg"
                icon={<Wand2 size={17} />}
                loading={busy === "script" || (working && project.stage !== "research")}
                disabled={working}
                onClick={() => writeScript()}
              >
                Write script
              </Button>
              <span className="form-note">Typically 8–15 seconds. A fact audit runs automatically afterwards.</span>
            </div>
          </Card>
        ) : (
          <Card className="locked-card">
            <div className="locked-row">
              <FileText size={18} />
              <div>
                <strong>Script unlocks after research</strong>
                <p>Run research first so every claim in the script can be traced back to a source.</p>
              </div>
            </div>
          </Card>
        )
      ) : (
        <>
          <Card className="script-card">
            <CardHead
              title="Script"
              sub={`Generated ${timeAgo(script.generated_at)} · ${scenes.length} scenes · ~${Math.round(summary.words || 0)} words · estimated ${clock(summary.estimated_duration || 0)}`}
              icon={<FileText size={17} />}
              right={
                <>
                  <Button variant="ghost" size="sm" icon={<RefreshCw size={14} />} onClick={() => setRewriteOpen(true)} disabled={working}>
                    Rewrite script
                  </Button>
                  <Link to={`/projects/${projectId}/storyboard`} className="btn btn-soft btn-sm">
                    <span>Visuals</span>
                    <ArrowRight size={14} />
                  </Link>
                </>
              }
            />
            <h2 className="script-title">{script.title}</h2>
            {script.hook && (
              <div className="hook-line">
                <span className="brief-label">Hook</span>
                <p>{script.hook}</p>
              </div>
            )}
            {script.description && <p className="script-desc">{script.description}</p>}
            {script.tags?.length ? (
              <div className="chip-row">
                {script.tags.map((tag: string) => (
                  <span className="tag-chip" key={tag}>
                    #{tag.replace(/\s+/g, "")}
                  </span>
                ))}
              </div>
            ) : null}
          </Card>

          <div className="scene-list-head">
            <h3>
              Scene breakdown <span className="count-badge">{scenes.length}</span>
            </h3>
            <Link to={`/projects/${projectId}/storyboard`} className="btn btn-primary btn-sm">
              <Clapperboard size={15} />
              <span>Search & review visuals</span>
              <ArrowRight size={14} />
            </Link>
          </div>

          <div className="scene-stack">
            {scenes.map((scene: any) => (
              <SceneCard key={scene.scene_id} scene={scene} projectId={projectId} working={working} sourcesById={sourcesById} />
            ))}
          </div>
        </>
      )}

      <Modal
        open={rewriteOpen}
        onClose={() => setRewriteOpen(false)}
        title="Rewrite the full script"
        subtitle="Keeps the research brief. Replaces narration, scene plan and resets approval, voice and renders."
        footer={
          <>
            <Button variant="ghost" onClick={() => setRewriteOpen(false)}>
              Cancel
            </Button>
            <Button variant="primary" icon={<Wand2 size={16} />} loading={busy === "script"} disabled={working} onClick={rewriteScript}>
              Rewrite script
            </Button>
          </>
        }
      >
        <label className="field-label" htmlFor="rewrite-notes">
          What should change?
        </label>
        <textarea
          id="rewrite-notes"
          className="textarea"
          placeholder="e.g. Shorter sentences, add a surprising statistic in scene 2, sharper ending."
          value={rewriteNotes}
          onChange={(event) => setRewriteNotes(event.target.value)}
        />
      </Modal>
    </>
  );
}

// --- Scene card ---------------------------------------------------------------------

function SceneCard({
  scene,
  projectId,
  working,
  sourcesById,
}: {
  scene: any;
  projectId: string;
  working: boolean;
  sourcesById: Record<string, any>;
}) {
  const { busy, run } = useAction();
  const [editing, setEditing] = useState(false);
  const [regenOpen, setRegenOpen] = useState(false);
  const [regenNotes, setRegenNotes] = useState("");
  const [draft, setDraft] = useState<any>(null);

  const startEdit = () => {
    setDraft({
      narration: scene.narration || "",
      caption: scene.caption || "",
      primary_search_query: scene.primary_search_query || "",
      alternative_search_queries: (scene.alternative_search_queries || []).join("\n"),
      visual_type: scene.visual_type || "stock_video",
      camera_motion: scene.camera_motion || "slow_push",
      transition: scene.transition || "fade",
      keywords: (scene.keywords || []).join(", "),
      emphasis_words: (scene.emphasis_words || []).join(", "),
      visual_description: scene.visual_description || "",
      factual_visual_requirements: scene.factual_visual_requirements || "",
    });
    setEditing(true);
  };

  const save = async () => {
    if (!draft) return;
    const payload = {
      narration: draft.narration,
      caption: draft.caption,
      primary_search_query: draft.primary_search_query,
      alternative_search_queries: String(draft.alternative_search_queries || "")
        .split(/\n+/)
        .map((item) => item.trim())
        .filter(Boolean),
      visual_type: draft.visual_type,
      camera_motion: draft.camera_motion,
      transition: draft.transition,
      keywords: String(draft.keywords || "")
        .split(",")
        .map((item) => item.trim())
        .filter(Boolean),
      emphasis_words: String(draft.emphasis_words || "")
        .split(",")
        .map((item) => item.trim())
        .filter(Boolean),
      visual_description: draft.visual_description,
      factual_visual_requirements: draft.factual_visual_requirements,
    };
    const result = await run("save", () => patch(`/api/projects/${projectId}/scenes/${scene.scene_id}`, payload), `${scene.scene_id} saved`);
    if (result) setEditing(false);
  };

  const regenerate = async () => {
    const result = await run(
      "regen",
      () => post(`/api/projects/${projectId}/scenes/${scene.scene_id}/regenerate`, { instructions: regenNotes }),
      `Rewriting ${scene.scene_id}`,
    );
    if (result) {
      setRegenOpen(false);
      setRegenNotes("");
    }
  };

  const setField = (key: string, value: any) => setDraft((current: any) => ({ ...current, [key]: value }));
  const duration = Math.max(0, Number(scene.end_time || 0) - Number(scene.start_time || 0));
  const hasVisual = Boolean(scene.visual?.selected?.asset_id);
  const voiced = Boolean(scene.has_voice);

  return (
    <Card className={`scene-card ${editing ? "editing" : ""}`}>
      <div className="scene-head">
        <div className="scene-head-left">
          <span className="scene-id">{scene.scene_id}</span>
          <div>
            <div className="scene-caption">{scene.caption || "Untitled scene"}</div>
            <div className="scene-meta">
              <Pill tone="cyan">{VISUAL_TYPES[scene.visual_type] || scene.visual_type || "Visual"}</Pill>
              <Pill tone="muted">{titleCase(scene.camera_motion || "static")}</Pill>
              <Pill tone="muted">{clock(scene.start_time)} → {clock(scene.end_time)}</Pill>
              <Pill tone="muted">~{duration.toFixed(1)}s</Pill>
              {hasVisual && <Pill tone="green">Visual picked</Pill>}
              {voiced && <Pill tone="green">Voiced</Pill>}
            </div>
          </div>
        </div>
        <div className="scene-head-actions">
          {editing ? (
            <>
              <Button variant="ghost" size="sm" icon={<X size={14} />} onClick={() => setEditing(false)} disabled={busy === "save"}>
                Cancel
              </Button>
              <Button variant="primary" size="sm" icon={<CheckCircle2 size={14} />} loading={busy === "save"} onClick={save}>
                Save scene
              </Button>
            </>
          ) : (
            <>
              <Button variant="ghost" size="sm" icon={<PencilLine size={14} />} onClick={startEdit} disabled={working}>
                Edit
              </Button>
              <Button variant="ghost" size="sm" icon={<Wand2 size={14} />} onClick={() => setRegenOpen(true)} disabled={working}>
                Regenerate
              </Button>
            </>
          )}
        </div>
      </div>

      {!editing ? (
        <div className="scene-body">
          <div className="scene-narration">
            <span className="scene-quote-mark">“</span>
            {scene.narration}
          </div>
          <div className="scene-details">
            <div className="scene-detail">
              <span className="detail-label">Visual direction</span>
              <p>{scene.visual_description}</p>
            </div>
            <div className="scene-detail-grid">
              <div>
                <span className="detail-label">Primary query</span>
                <code className="query-code">{scene.primary_search_query}</code>
              </div>
              <div>
                <span className="detail-label">Alternatives</span>
                <div className="alt-queries">
                  {(scene.alternative_search_queries || []).map((query: string) => (
                    <span key={query} className="alt-query">{query}</span>
                  ))}
                </div>
              </div>
              {scene.emphasis_words?.length ? (
                <div>
                  <span className="detail-label">Emphasis</span>
                  <div className="chip-row">
                    {scene.emphasis_words.map((word: string) => (
                      <span key={word} className="emphasis-chip">{word}</span>
                    ))}
                  </div>
                </div>
              ) : null}
              {scene.source_refs?.length ? (
                <div>
                  <span className="detail-label">Sources</span>
                  <div className="chip-row">
                    {scene.source_refs.map((ref: string) => {
                      const source = sourcesById[ref];
                      return source ? (
                        <a key={ref} href={source.url} target="_blank" rel="noreferrer noopener" className="ref-chip link" title={source.title}>
                          {ref}
                        </a>
                      ) : (
                        <span key={ref} className="ref-chip">{ref}</span>
                      );
                    })}
                  </div>
                </div>
              ) : null}
              {scene.factual_visual_requirements ? (
                <div>
                  <span className="detail-label">Factual visual requirement</span>
                  <p className="small-text">{scene.factual_visual_requirements}</p>
                </div>
              ) : null}
            </div>
          </div>
          {scene.qa?.issues?.length ? (
            <div className="scene-qa-note">
              <AlertTriangle size={14} />
              <span>
                QA ({scene.qa.status}): {scene.qa.issues.map((issue: any) => issue.message).join(" · ")}
              </span>
            </div>
          ) : null}
        </div>
      ) : (
        <div className="scene-form">
          <div className="form-block">
            <label className="field-label">Narration</label>
            <textarea className="textarea" rows={3} value={draft.narration} onChange={(event) => setField("narration", event.target.value)} />
            <p className="field-hint">Changing narration clears this scene's voice, render and QA so it can be rebuilt cleanly.</p>
          </div>
          <div className="form-row three">
            <div className="form-block">
              <label className="field-label">Headline / caption</label>
              <input className="input" value={draft.caption} onChange={(event) => setField("caption", event.target.value)} />
            </div>
            <div className="form-block">
              <label className="field-label">Visual type</label>
              <select className="select" value={draft.visual_type} onChange={(event) => setField("visual_type", event.target.value)}>
                {Object.entries(VISUAL_TYPES).map(([value, label]) => (
                  <option key={value} value={value}>{label}</option>
                ))}
              </select>
            </div>
            <div className="form-block">
              <label className="field-label">Camera motion</label>
              <select className="select" value={draft.camera_motion} onChange={(event) => setField("camera_motion", event.target.value)}>
                {CAMERA_MOTIONS.map(([value, label]) => (
                  <option key={value} value={value}>{label}</option>
                ))}
              </select>
            </div>
          </div>
          <div className="form-row">
            <div className="form-block">
              <label className="field-label">Primary search query</label>
              <input className="input" value={draft.primary_search_query} onChange={(event) => setField("primary_search_query", event.target.value)} />
            </div>
            <div className="form-block">
              <label className="field-label">Transition out</label>
              <select className="select" value={draft.transition} onChange={(event) => setField("transition", event.target.value)}>
                {TRANSITIONS.map(([value, label]) => (
                  <option key={value} value={value}>{label}</option>
                ))}
              </select>
            </div>
          </div>
          <div className="form-block">
            <label className="field-label">Alternative search queries <span className="field-optional">one per line</span></label>
            <textarea className="textarea" rows={3} value={draft.alternative_search_queries} onChange={(event) => setField("alternative_search_queries", event.target.value)} />
          </div>
          <div className="form-block">
            <label className="field-label">Visual description</label>
            <textarea className="textarea" rows={2} value={draft.visual_description} onChange={(event) => setField("visual_description", event.target.value)} />
          </div>
          <div className="form-row three">
            <div className="form-block">
              <label className="field-label">Keywords <span className="field-optional">comma separated</span></label>
              <input className="input" value={draft.keywords} onChange={(event) => setField("keywords", event.target.value)} />
            </div>
            <div className="form-block">
              <label className="field-label">Emphasis words <span className="field-optional">comma separated</span></label>
              <input className="input" value={draft.emphasis_words} onChange={(event) => setField("emphasis_words", event.target.value)} />
            </div>
            <div className="form-block">
              <label className="field-label">Factual visual requirement</label>
              <input className="input" value={draft.factual_visual_requirements} onChange={(event) => setField("factual_visual_requirements", event.target.value)} />
            </div>
          </div>
          <p className="field-hint">
            <CircleAlert size={13} /> After changing the visual brief, re-search the scene's visual on the Storyboard screen — the current selection stays attached until you replace it.
          </p>
        </div>
      )}

      <Modal
        open={regenOpen}
        onClose={() => setRegenOpen(false)}
        title={`Regenerate ${scene.scene_id}`}
        subtitle="Rewrites this scene's narration and visual plan, keeping the same story beat. Resets its visual, voice, render and storyboard approval."
        footer={
          <>
            <Button variant="ghost" onClick={() => setRegenOpen(false)}>Cancel</Button>
            <Button variant="primary" icon={<Wand2 size={16} />} loading={busy === "regen"} disabled={working} onClick={regenerate}>
              Regenerate scene
            </Button>
          </>
        }
      >
        <label className="field-label" htmlFor={`regen-${scene.scene_id}`}>Direction for Gemini</label>
        <textarea
          id={`regen-${scene.scene_id}`}
          className="textarea"
          placeholder="e.g. Make it more concrete and visual, mention the specific state, use a shorter sentence."
          value={regenNotes}
          onChange={(event) => setRegenNotes(event.target.value)}
        />
        {working && (
          <p className="field-hint">
            <Spinner size={13} /> Another job is running for this project — the rewrite starts as soon as it's free.
          </p>
        )}
      </Modal>
    </Card>
  );
}
