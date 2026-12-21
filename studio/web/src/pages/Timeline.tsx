import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Clapperboard,
  Clock3,
  Film,
  Layers,
  Mic,
  MonitorPlay,
  Play,
  RefreshCw,
  Sparkles,
  Volume2,
} from "lucide-react";
import { post } from "../lib/api";
import { PROVIDER_LABEL, VISUAL_TYPES, clock, fmtDim, secondsText, titleCase } from "../lib/format";
import { useAction } from "../lib/useAction";
import { Button, Card, CardHead, EmptyState, Pill, QaPill, SectionTitle } from "../components/UI";

type Ctx = { project: any; projectId: string; refresh: () => Promise<void> };

const KIND_LABEL: Record<string, string> = { intro: "Intro", scene: "Scene", outro: "Outro" };

function tickStep(total: number): number {
  if (total <= 35) return 5;
  if (total <= 90) return 10;
  if (total <= 200) return 20;
  return 30;
}

function pct(value: number, total: number): number {
  if (!total) return 0;
  return Math.max(0, Math.min(100, (value / total) * 100));
}

export default function Timeline({ project, projectId, refresh }: Ctx) {
  const { busy, run } = useAction();
  const scenes: any[] = project.scenes || [];
  const timeline: any = project.timeline;
  const [selectedId, setSelectedId] = useState<string>("");

  const sceneById = useMemo(() => {
    const map: Record<string, any> = {};
    for (const scene of scenes) map[scene.scene_id] = scene;
    return map;
  }, [scenes]);

  useEffect(() => {
    if (!selectedId && scenes.length) setSelectedId(scenes[0].scene_id);
    if (selectedId && !sceneById[selectedId]) setSelectedId(scenes[0]?.scene_id || "");
  }, [sceneById, scenes, selectedId]);

  const voicedCount = scenes.filter((scene) => scene.has_voice).length;
  const partsCount = scenes.filter((scene) => scene.has_part).length;
  const selected = sceneById[selectedId];

  const rebuild = () =>
    run(
      "rebuild",
      async () => {
        await post(`/api/projects/${projectId}/timeline`, {});
        await refresh();
      },
      "Timeline rebuilt from the latest narration",
    );

  if (!scenes.length) {
    return (
      <Card className="stage-empty-card">
        <EmptyState
          icon={<Film size={24} />}
          title="No timeline yet"
          text="Write a script and generate visuals first — the timeline is assembled from the scene plan and your voiced narration."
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

  const hasTimeline = Boolean(timeline && (timeline.scenes || timeline.tracks));
  const intro = timeline?.intro || null;
  const outro = timeline?.outro || null;
  const total = Number(timeline?.total_duration || 0);
  const entries: any[] = timeline?.tracks?.video?.length
    ? timeline.tracks.video
    : [
        ...(intro ? [{ kind: "intro", start: intro.start, end: intro.end, duration: intro.duration, label: "Intro" }] : []),
        ...((timeline?.scenes || []) as any[]).map((item) => ({ ...item, kind: "scene" })),
        ...(outro ? [{ kind: "outro", start: outro.start, end: outro.end, duration: outro.duration, label: "Outro" }] : []),
      ];
  const audioEntries: any[] = timeline?.tracks?.audio?.length
    ? timeline.tracks.audio
    : ((timeline?.scenes || []) as any[]).map((item) => ({
        kind: "voice",
        scene_id: item.scene_id,
        start: item.start,
        end: item.end,
        duration: item.duration,
        label: item.caption || item.label,
      }));
  const timelineScenes: any[] = timeline?.scenes || [];
  const timelineByScene: Record<string, any> = {};
  for (const item of timelineScenes) timelineByScene[item.scene_id] = item;
  const estimated = Boolean(timeline?.estimated);
  const step = tickStep(total);
  const ticks: number[] = [];
  for (let value = 0; value <= total + 0.001; value += step) ticks.push(Number(value.toFixed(2)));
  if (!ticks.length) ticks.push(0);
  const transitionSeconds = Number(timeline?.transition_seconds ?? 0.28);

  return (
    <>
      <SectionTitle
        eyebrow="Step 05 · Timing &amp; tracks"
        title="Timeline"
        sub="Scene durations come from the real narration length. Review pacing, speech blocks and transitions before committing to the full render."
        right={
          <>
            <Button variant="ghost" icon={<RefreshCw size={15} />} loading={busy === "rebuild"} disabled={voicedCount === 0} onClick={rebuild}>
              Rebuild timeline
            </Button>
            <Link to={`/projects/${projectId}/render`} className="btn btn-primary">
              <MonitorPlay size={16} />
              <span>Go to Render</span>
            </Link>
          </>
        }
      />

      {!hasTimeline ? (
        <Card className="stage-empty-card">
          <EmptyState
            icon={<Film size={24} />}
            title="Timeline has not been built yet"
            text={
              voicedCount
                ? "Narration exists for some scenes — build the timeline to lay out the tracks and real durations."
                : "Synthesize scene narration in Voice Studio first, or build an estimated timeline from word counts now."
            }
            action={
              <div className="empty-action-row">
                <Link to={`/projects/${projectId}/voice`} className="btn btn-soft">
                  <Mic size={15} />
                  <span>Open Voice Studio</span>
                </Link>
                <Button variant="primary" icon={<RefreshCw size={15} />} loading={busy === "rebuild"} onClick={rebuild}>
                  Build timeline
                </Button>
              </div>
            }
          />
        </Card>
      ) : (
        <>
          {estimated && (
            <div className="inline-warning">
              <AlertTriangle size={15} />
              <span>
                {voicedCount}/{scenes.length} scenes have real narration. Durations marked <em>estimated</em> are derived from word count at 2.55 words/second and
                will change once voice is synthesized.
              </span>
            </div>
          )}

          <div className="tl-stats">
            <Card className="tl-stat">
              <div className="tl-stat-icon cyan"><Clock3 size={18} /></div>
              <div>
                <div className="tl-stat-value">{clock(total)}</div>
                <div className="tl-stat-label">{estimated ? "Estimated runtime" : "Total runtime"}</div>
              </div>
            </Card>
            <Card className="tl-stat">
              <div className="tl-stat-icon blue"><Mic size={18} /></div>
              <div>
                <div className="tl-stat-value">{voicedCount}<small>/{scenes.length}</small></div>
                <div className="tl-stat-label">Scenes voiced</div>
              </div>
            </Card>
            <Card className="tl-stat">
              <div className="tl-stat-icon violet"><Layers size={18} /></div>
              <div>
                <div className="tl-stat-value">{partsCount}<small>/{scenes.length}</small></div>
                <div className="tl-stat-label">Scene parts rendered</div>
              </div>
            </Card>
            <Card className="tl-stat">
              <div className="tl-stat-icon yellow"><Film size={18} /></div>
              <div>
                <div className="tl-stat-value">{timeline.width}×{timeline.height}</div>
                <div className="tl-stat-label">{timeline.fps} fps · {timeline.portrait ? "9:16 portrait" : "16:9 landscape"}</div>
              </div>
            </Card>
          </div>

          {/* Timeline tracks */}
          <Card className="tl-card">
            <CardHead
              title="Sequence"
              sub={`${entries.length} clips · ${titleCase(timeline.transition || "fade")} transitions overlapping ${transitionSeconds.toFixed(2)}s · click any clip to inspect it`}
              icon={<Film size={17} />}
              right={
                <div className="tl-legend">
                  <span><i className="lg lg-intro" /> Intro</span>
                  <span><i className="lg lg-scene" /> Scene</span>
                  <span><i className="lg lg-outro" /> Outro</span>
                  <span><i className="lg lg-voice" /> Voice</span>
                </div>
              }
            />
            {!voicedCount && (
              <div className="tl-inline-note">
                <Sparkles size={14} />
                <span>
                  Preview timeline uses estimated durations. <Link to={`/projects/${projectId}/voice`} className="link">Synthesize narration</Link> to lock real timing.
                </span>
              </div>
            )}
            <div className="tl-scroll">
              <div className="tl-ruler">
                <div className="tl-track-label" />
                <div className="tl-ruler-inner">
                  {ticks.map((value) => (
                    <span className="tl-tick" key={value} style={{ left: `${pct(value, total)}%` }}>
                      <i />
                      <em>{clock(value)}</em>
                    </span>
                  ))}
                </div>
              </div>

              <div className="tl-track-row">
                <div className="tl-track-label">
                  <Film size={14} />
                  <span>Video</span>
                </div>
                <div className="tl-track-inner">
                  {ticks.map((value) => (
                    <span className="tl-gridline" key={value} style={{ left: `${pct(value, total)}%` }} />
                  ))}
                  {entries.map((entry, index) => {
                    const scene = entry.scene_id ? sceneById[entry.scene_id] : null;
                    const thumb = scene?.visual?.selected?.thumb_url || scene?.visual?.selected?.poster_url || "";
                    const left = pct(Number(entry.start), total);
                    const width = Math.max(1.5, pct(Number(entry.end) - Number(entry.start), total));
                    const active = entry.kind === "scene" && entry.scene_id === selectedId;
                    return (
                      <button
                        type="button"
                        key={`${entry.kind}-${entry.scene_id || index}`}
                        className={`tl-clip tl-clip-${entry.kind} ${active ? "active" : ""}`}
                        style={{ left: `${left}%`, width: `${width}%` }}
                        title={`${KIND_LABEL[entry.kind] || entry.kind} · ${entry.label || scene?.caption || ""} · ${clock(entry.start)} → ${clock(entry.end)} (${secondsText(entry.duration, 2)})`}
                        onClick={() => entry.scene_id && setSelectedId(entry.scene_id)}
                      >
                        {thumb && entry.kind === "scene" ? (
                          <img className="tl-clip-bg" src={thumb} alt="" loading="lazy" />
                        ) : null}
                        <span className="tl-clip-shade" />
                        <span className="tl-clip-content">
                          <strong>{entry.kind === "scene" ? scene?.scene_id || entry.scene_id : KIND_LABEL[entry.kind]}</strong>
                          <span className="tl-clip-name">{entry.kind === "scene" ? scene?.caption || entry.label : entry.label || KIND_LABEL[entry.kind]}</span>
                          <span className="tl-clip-dur">{secondsText(entry.duration, 2)}</span>
                        </span>
                      </button>
                    );
                  })}
                </div>
              </div>

              <div className="tl-track-row compact">
                <div className="tl-track-label">
                  <Volume2 size={14} />
                  <span>Narration</span>
                </div>
                <div className="tl-track-inner tl-audio-inner">
                  {ticks.map((value) => (
                    <span className="tl-gridline" key={value} style={{ left: `${pct(value, total)}%` }} />
                  ))}
                  {audioEntries.map((entry, index) => {
                    const scene = entry.scene_id ? sceneById[entry.scene_id] : null;
                    const speech = Number(scene?.voice?.duration || 0);
                    const span = Math.max(0.35, Number(entry.end) - Number(entry.start));
                    const voiceWidth = speech > 0 ? Math.min(100, (speech / span) * 100) : 100;
                    const left = pct(Number(entry.start), total);
                    const width = Math.max(1.5, pct(span, total));
                    const active = entry.scene_id === selectedId;
                    return (
                      <button
                        type="button"
                        key={`audio-${entry.scene_id || index}`}
                        className={`tl-audio-clip ${active ? "active" : ""} ${scene?.has_voice ? "voiced" : "estimated"}`}
                        style={{ left: `${left}%`, width: `${width}%` }}
                        title={`${scene?.caption || entry.label || entry.scene_id}: ${speech ? `${secondsText(speech, 2)} of speech` : "estimated duration (not voiced)"}`}
                        onClick={() => entry.scene_id && setSelectedId(entry.scene_id)}
                      >
                        <span className="tl-wave" style={{ width: `${voiceWidth}%` }}>
                          <i /><i /><i /><i /><i /><i /><i /><i /><i /><i /><i /><i />
                        </span>
                        <span className="tl-audio-name">{entry.scene_id}</span>
                      </button>
                    );
                  })}
                </div>
              </div>
            </div>
            <div className="tl-footnote">
              <span><Clock3 size={13} /> 0:00 → {clock(total)}</span>
              {intro && <span>Intro {secondsText(intro.duration, 2)}</span>}
              {outro && <span>Outro {secondsText(outro.duration, 2)}</span>}
              <span>{scenes.length} scenes</span>
              <span>{titleCase(timeline.transition || "fade")} transition · {transitionSeconds.toFixed(2)}s overlap</span>
            </div>
          </Card>

          <div className="tl-grid">
            {/* Scene inspector */}
            <Card className="tl-inspector">
              <CardHead
                title={selected ? `${selected.scene_id} · ${selected.caption || "Scene"}` : "Scene inspector"}
                sub={selected ? selected.visual_description : "Select a clip on the timeline or in the scene list."}
                icon={<Clapperboard size={17} />}
                right={selected ? <QaPill status={selected.qa?.status || "pending"} /> : null}
              />
              {selected ? <SceneInspector projectId={projectId} scene={selected} timing={timelineByScene[selected.scene_id]} /> : null}
            </Card>

            {/* Scene list */}
            <Card className="tl-list-card">
              <CardHead title="Scene timing" sub="Tap a row to preview its rendered part and narration." icon={<Layers size={17} />} />
              <div className="tl-scene-list">
                {scenes.map((scene, index) => {
                  const timing = timelineByScene[scene.scene_id];
                  const selectedVisual = scene.visual?.selected;
                  const thumb = selectedVisual?.thumb_url || selectedVisual?.poster_url || "";
                  const active = scene.scene_id === selectedId;
                  return (
                    <button
                      type="button"
                      key={scene.scene_id}
                      className={`tl-scene-row ${active ? "active" : ""}`}
                      onClick={() => setSelectedId(scene.scene_id)}
                    >
                      <span className="tl-scene-index">{String(index + 1).padStart(2, "0")}</span>
                      <span className="tl-scene-thumb">
                        {thumb ? <img src={thumb} alt="" loading="lazy" /> : <Film size={16} />}
                      </span>
                      <span className="tl-scene-text">
                        <span className="tl-scene-caption">
                          {scene.caption || "Untitled scene"}
                          {timing?.voiced === false ? <em className="tl-est">estimated</em> : null}
                        </span>
                        <span className="tl-scene-meta">
                          {VISUAL_TYPES[scene.visual_type] || titleCase(scene.visual_type)}
                          {selectedVisual ? ` · ${PROVIDER_LABEL[selectedVisual.provider] || selectedVisual.provider}` : " · no visual"}
                        </span>
                      </span>
                      <span className="tl-scene-times">
                        <strong>{secondsText(timing?.duration ?? scene.voice?.duration ?? 0, 2)}</strong>
                        <span>{clock(timing?.start ?? scene.start_time ?? 0)} → {clock(timing?.end ?? scene.end_time ?? 0)}</span>
                      </span>
                      <span className="tl-scene-flags">
                        <Pill tone={scene.has_voice ? "green" : "muted"}>{scene.has_voice ? "Voice" : "No voice"}</Pill>
                        <Pill tone={scene.has_part ? "cyan" : "muted"}>{scene.has_part ? "Part" : "Unrendered"}</Pill>
                      </span>
                    </button>
                  );
                })}
              </div>
            </Card>
          </div>
        </>
      )}
    </>
  );
}

function SceneInspector({ projectId, scene, timing }: { projectId: string; scene: any; timing?: any }) {
  const selectedVisual = scene.visual?.selected;
  const thumb = selectedVisual?.thumb_url || selectedVisual?.poster_url || "";
  const speech = Number(scene.voice?.duration || 0);
  return (
    <div className="tl-inspector-body">
      <div className="tl-preview">
        {scene.has_part && scene.part_url ? (
          <video key={scene.part_url} src={scene.part_url} poster={thumb || undefined} controls playsInline preload="metadata" />
        ) : (
          <div className="tl-preview-empty">
            {thumb ? <img src={thumb} alt="" /> : <Film size={26} />}
            <span className="tl-preview-empty-tag"><Play size={13} /> Scene part not rendered yet</span>
          </div>
        )}
      </div>

      <div className="tl-inspector-info">
        <div className="tl-inspector-pills">
          <Pill tone={scene.has_voice ? "green" : "muted"}>{scene.has_voice ? <CheckCircle2 size={11} /> : null}{scene.has_voice ? "Voiced" : "Not voiced"}</Pill>
          <Pill tone={scene.has_part ? "cyan" : "muted"}><Film size={11} />{scene.has_part ? "Part rendered" : "Awaiting render"}</Pill>
          <Pill tone="yellow">{VISUAL_TYPES[scene.visual_type] || titleCase(scene.visual_type)}</Pill>
          {selectedVisual ? <Pill tone="violet">{PROVIDER_LABEL[selectedVisual.provider] || selectedVisual.provider}</Pill> : null}
        </div>

        <p className="tl-narration">“{scene.narration}”</p>

        <div className="tl-meta-grid">
          <div>
            <span>Timeline slot</span>
            <strong>{timing ? `${clock(timing.start)} → ${clock(timing.end)}` : `${clock(scene.start_time)} → ${clock(scene.end_time)}`}</strong>
          </div>
          <div>
            <span>Slot duration</span>
            <strong>{secondsText(timing?.duration ?? 0, 2)}</strong>
          </div>
          <div>
            <span>Narration length</span>
            <strong>{speech ? secondsText(speech, 2) : "—"}</strong>
          </div>
          <div>
            <span>Caption</span>
            <strong>{scene.caption || "—"}</strong>
          </div>
          <div>
            <span>Camera motion</span>
            <strong>{titleCase(scene.camera_motion || "static")}</strong>
          </div>
          <div>
            <span>Transition out</span>
            <strong>{titleCase(scene.transition || "none")}</strong>
          </div>
          <div>
            <span>Framing</span>
            <strong>{selectedVisual?.width ? `${fmtDim(selectedVisual.width, selectedVisual.height)}` : "—"}</strong>
          </div>
          <div>
            <span>Voice engine</span>
            <strong>{(scene.voice?.engine as string) || "—"}</strong>
          </div>
        </div>

        {scene.audio_url ? (
          <div className="tl-audio">
            <span className="tl-audio-label"><Volume2 size={14} /> Scene narration</span>
            <audio className="audio-player" controls preload="none" src={scene.audio_url} />
          </div>
        ) : null}

        <div className="tl-inspector-actions">
          <Link to={`/projects/${projectId}/storyboard`} className="btn btn-ghost btn-sm">
            <Layers size={14} />
            <span>Change visual</span>
          </Link>
          <Link to={`/projects/${projectId}/voice`} className="btn btn-ghost btn-sm">
            <Mic size={14} />
            <span>Voice studio</span>
          </Link>
          <Link to={`/projects/${projectId}/render`} className="btn btn-soft btn-sm">
            <MonitorPlay size={14} />
            <span>{scene.has_part ? "Preview full render" : "Render video"}</span>
          </Link>
        </div>
      </div>
    </div>
  );
}
