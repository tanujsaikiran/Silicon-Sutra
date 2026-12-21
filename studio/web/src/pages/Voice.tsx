import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import {
  ArrowRight,
  BadgeCheck,
  CheckCircle2,
  FileAudio,
  Gauge,
  Lock,
  Mic,
  Play,
  RefreshCw,
  Save,
  ShieldCheck,
  Sparkles,
  Volume2,
  Waves,
} from "lucide-react";
import { errorMessage, get, patch, post } from "../lib/api";
import { clock, fmtBytes, fmtDim, secondsText, titleCase } from "../lib/format";
import { useAction, waitForJob } from "../lib/useAction";
import { useStudio } from "../state/StudioContext";
import { Button, Card, CardHead, EmptyState, Meter, Pill, Progress, SectionTitle, Segmented, Spinner } from "../components/UI";

type Ctx = { project: any; projectId: string; refresh: () => Promise<void> };

function wordCount(text: string): number {
  return String(text || "").trim().split(/\s+/).filter(Boolean).length;
}

export default function Voice({ project, projectId, refresh }: Ctx) {
  const { settings, toast } = useStudio();
  const { busy, run } = useAction();
  const scenes: any[] = project.scenes || [];
  const voiceSettings = project.voice || {};
  const approved = Boolean(project.approval?.approved) || Boolean(settings?.auto_approve);

  const [mode, setMode] = useState<string>(voiceSettings.mode || "clone");
  const [speed, setSpeed] = useState<number>(Number(voiceSettings.speed || 1.06));
  const [previewText, setPreviewText] = useState<string>(() => {
    const first = scenes[0]?.narration || "";
    return first || "Silicon Sutra: the signal behind the next technology shift, in under a minute.";
  });
  const [preview, setPreview] = useState<any>(null);
  const [previewJob, setPreviewJob] = useState<any>(null);
  const [previewBusy, setPreviewBusy] = useState(false);
  const [voicesInfo, setVoicesInfo] = useState<any>(null);

  const audioRef = useRef<HTMLAudioElement | null>(null);

  useEffect(() => {
    let alive = true;
    get("/api/voices")
      .then((data) => alive && setVoicesInfo(data))
      .catch(() => undefined);
    return () => {
      alive = false;
    };
  }, []);

  // When a job finishes and the project is refreshed, the server-side voice
  // settings become the source of truth again.
  const serverMode = voiceSettings.mode || "clone";
  const serverSpeed = Number(voiceSettings.speed || 1.06);
  const dirty = mode !== serverMode || Math.abs(speed - serverSpeed) > 0.001;

  const voicedCount = scenes.filter((scene) => scene.has_voice).length;
  const allVoiced = scenes.length > 0 && voicedCount === scenes.length;
  const totalSpeech = scenes.reduce((sum, scene) => sum + Number(scene.voice?.duration || 0), 0);
  const totalWords = scenes.reduce((sum, scene) => sum + wordCount(scene.narration), 0);
  const estimating = !allVoiced;
  const activeJob = project.status === "voicing";
  const working = activeJob || busy !== null || previewBusy;
  const blocked = !approved && scenes.length > 0;

  const modes = voicesInfo?.modes || [
    { id: "clone", label: "Voice clone", detail: "Locked XTTS clone of the personal reference" },
    { id: "blend", label: "Clone · blend", detail: "Same locked reference, alternate engine mode" },
  ];

  const saveSettings = () =>
    run(
      "save-voice",
      async () => {
        const data = await patch(`/api/projects/${projectId}`, { voice: { mode, speed: Number(speed.toFixed(2)) } });
        setPreview(null);
        await refresh();
        return data;
      },
      "Voice settings saved — existing narration was cleared and needs re-synthesis",
    );

  const approve = () =>
    run(
      "approve",
      async () => {
        await post(`/api/projects/${projectId}/approve`, { approved: true });
        await refresh();
      },
      "Storyboard approved for voice and render",
    );

  const synthesizeAll = () =>
    run(
      "voice-all",
      async () => {
        await post(`/api/projects/${projectId}/voice`, {});
        await refresh();
      },
      "Voice synthesis started for every scene",
    );

  const synthesizeScene = (sceneId: string) =>
    run(
      `voice-${sceneId}`,
      async () => {
        await post(`/api/projects/${projectId}/voice`, { scene_ids: [sceneId] });
        await refresh();
      },
      `${sceneId} queued for voice synthesis`,
    );

  const renderPreview = async () => {
    const text = previewText.trim();
    if (!text) {
      toast("Write a line of text to preview first", "error");
      return;
    }
    setPreviewBusy(true);
    setPreviewJob({ status: "queued", progress: 0, message: "Queued" });
    try {
      const started = await post(`/api/projects/${projectId}/voice/preview`, {
        text,
        mode: dirty ? mode : serverMode,
        speed: dirty ? Number(speed.toFixed(2)) : serverSpeed,
      });
      const job = await waitForJob(started.job.id, (tick) => setPreviewJob(tick));
      setPreview(job.result || null);
      setPreviewJob(null);
      toast("Voice preview ready", "success");
      window.setTimeout(() => audioRef.current?.play().catch(() => undefined), 150);
    } catch (err) {
      toast(errorMessage(err), "error");
      setPreviewJob(null);
    } finally {
      setPreviewBusy(false);
    }
  };

  const refs: any[] = voicesInfo?.references || [];
  const sampleWords = wordCount(previewText);
  const estimatedPreview = sampleWords ? (sampleWords / (2.55 * (dirty ? speed : serverSpeed))).toFixed(1) : "0.0";

  if (!scenes.length) {
    return (
      <Card className="stage-empty-card">
        <EmptyState
          icon={<Mic size={24} />}
          title="Nothing to narrate yet"
          text="Write the script and approve the storyboard first — the voice studio synthesizes narration from the approved scene plan."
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

  return (
    <>
      <SectionTitle
        eyebrow="Step 04 · Voice studio"
        title="Locked clone. Natural pacing."
        sub="Your existing XTTS v2 voice identity (Myyownvoice) is preserved. Tune pronunciation pace, preview a line, then synthesize word-timed narration for every scene."
        right={
          <>
            {dirty && (
              <Button variant="soft" icon={<Save size={15} />} loading={busy === "save-voice"} disabled={working} onClick={saveSettings}>
                Save voice settings
              </Button>
            )}
            <Button
              variant="primary"
              icon={<Mic size={15} />}
              loading={busy === "voice-all" || activeJob}
              disabled={!approved || working || dirty || allVoiced}
              title={
                !approved
                  ? "Approve the storyboard first"
                  : dirty
                    ? "Save voice settings first"
                    : allVoiced
                      ? "Every scene already has narration — use a scene's re-synthesize button to replace one"
                      : "Synthesize narration for every scene"
              }
              onClick={synthesizeAll}
            >
              {activeJob ? "Synthesizing…" : allVoiced ? "All scenes voiced" : `Synthesize all ${scenes.length} scenes`}
            </Button>
          </>
        }
      />

      {blocked && (
        <Card className="voice-gate">
          <div className="voice-gate-icon"><Lock size={20} /></div>
          <div className="voice-gate-text">
            <div className="voice-gate-title">Storyboard approval required</div>
            <div className="voice-gate-sub">
              The studio gates paid synthesis and rendering behind human review. Approve the storyboard to unlock voice synthesis and rendering, or enable
              auto-approve in Settings.
            </div>
          </div>
          <div className="voice-gate-actions">
            <Link to={`/projects/${projectId}/storyboard`} className="btn btn-ghost btn-sm">
              <span>Review storyboard</span>
            </Link>
            <Button variant="yellow" size="sm" icon={<BadgeCheck size={15} />} loading={busy === "approve"} disabled={working} onClick={approve}>
              Approve storyboard
            </Button>
          </div>
        </Card>
      )}

      {activeJob && (
        <Card className="voice-progress">
          <div className="voice-progress-top">
            <div className="voice-progress-title"><Spinner size={16} /> Synthesizing narration with the locked voice clone…</div>
            <div className="voice-progress-pct">{Math.round(Number(project.progress || 0))}%</div>
          </div>
          <Progress value={Number(project.progress || 0)} tone="cyan" />
          <div className="voice-progress-msg">{project.stage_message || "Warming up the XTTS engine"}</div>
        </Card>
      )}

      {!allVoiced && !activeJob && (
        <div className="inline-warning">
          Voice synthesis typically takes 30–45 seconds per scene on CPU. You can leave this page — the job keeps running and the timeline updates when it finishes.
        </div>
      )}

      <div className="voice-grid">
        {/* Left column: identity + settings + preview */}
        <div className="voice-main">
          <Card className="voice-identity">
            <div className="voice-identity-orb">
              <span className="voice-orb large" />
              <Waves size={20} />
            </div>
            <div className="voice-identity-text">
              <div className="voice-identity-top">
                <span className="voice-identity-name">{voicesInfo?.identity || project.voice?.identity || "Myyownvoice"}</span>
                <Pill tone="yellow"><Lock size={11} /> Identity locked</Pill>
                <Pill tone="cyan">XTTS v2</Pill>
              </div>
              <div className="voice-identity-sub">
                The cloned voice reference from your original pipeline is reused unchanged. Tuning mode and pace never alters the voice identity — only delivery.
              </div>
              <div className="voice-identity-meta">
                <span><Gauge size={13} /> Engine: XTTS v2 (Coqui)</span>
                <span><FileAudio size={13} /> Timing: faster-whisper word timestamps</span>
                <span><ShieldCheck size={13} /> Reference: {refs.find((ref) => ref.primary)?.name || "Myyownvoice.mp3"}</span>
              </div>
            </div>
          </Card>

          <Card>
            <CardHead
              title="Delivery settings"
              sub="Project-level overrides of the studio defaults. Saving re-timestamps every scene, so existing narration and renders are cleared."
              icon={<Gauge size={17} />}
              right={dirty ? <Pill tone="yellow">Unsaved changes</Pill> : <Pill tone="green">Saved</Pill>}
            />
            <div className="voice-settings-grid">
              <div className="form-block">
                <label className="field-label">Engine mode</label>
                <Segmented
                  options={modes.map((item: any) => ({
                    value: item.id,
                    label: item.label,
                    title: item.detail,
                  }))}
                  value={mode}
                  onChange={(next) => setMode(next)}
                />
                <div className="field-hint">{modes.find((item: any) => item.id === mode)?.detail || "Locked clone of the personal reference."}</div>
              </div>
              <div className="form-block">
                <label className="field-label" htmlFor="voice-speed">
                  Pace <span className="field-value">{speed.toFixed(2)}×</span>
                  <span className="field-optional">slower ← → faster</span>
                </label>
                <input
                  id="voice-speed"
                  className="range"
                  type="range"
                  min={0.75}
                  max={1.3}
                  step={0.01}
                  value={speed}
                  onChange={(event) => setSpeed(Number(event.target.value))}
                />
                <div className="range-scale"><span>0.75× calm</span><span>1.00× natural</span><span>1.30× brisk</span></div>
                <div className="field-hint">
                  1.06× is the original channel pace. Changing pace requires re-synthesizing narration.
                </div>
              </div>
            </div>
            {dirty && (
              <div className="voice-dirty-bar">
                <span>
                  {serverMode !== mode ? `Mode: ${titleCase(serverMode)} → ${titleCase(mode)}. ` : ""}
                  {Math.abs(speed - serverSpeed) > 0.001 ? `Pace: ${serverSpeed.toFixed(2)}× → ${speed.toFixed(2)}×. ` : ""}
                  Previews below use the new settings. Save to apply them to the project.
                </span>
                <div className="voice-dirty-actions">
                  <Button variant="ghost" size="sm" disabled={working} onClick={() => { setMode(serverMode); setSpeed(serverSpeed); }}>
                    Discard
                  </Button>
                  <Button variant="primary" size="sm" icon={<Save size={14} />} loading={busy === "save-voice"} disabled={working} onClick={saveSettings}>
                    Save settings
                  </Button>
                </div>
              </div>
            )}
          </Card>

          <Card>
            <CardHead
              title="Audition a line"
              sub="Hear any sentence in your cloned voice before committing to the full synthesis. Up to 260 characters."
              icon={<Volume2 size={17} />}
              right={preview ? <Pill tone="green"><CheckCircle2 size={12} /> Preview rendered</Pill> : null}
            />
            <label className="field-label" htmlFor="voice-preview-text">Preview script</label>
            <textarea
              id="voice-preview-text"
              className="textarea"
              maxLength={260}
              rows={3}
              value={previewText}
              onChange={(event) => setPreviewText(event.target.value)}
            />
            <div className="field-foot">
              <span>{sampleWords} words · ≈ {estimatedPreview}s at {speed.toFixed(2)}× · {dirty ? "using unsaved settings" : "using saved settings"}</span>
              <span className="char-count">{previewText.length}/260</span>
            </div>
            <div className="voice-preview-actions">
              <Button
                variant="soft"
                icon={<Play size={15} />}
                loading={previewBusy}
                disabled={previewBusy || !previewText.trim()}
                onClick={renderPreview}
              >
                {previewBusy ? "Rendering preview…" : preview ? "Render preview again" : "Render voice preview"}
              </Button>
              {previewBusy && previewJob && (
                <span className="voice-preview-status">
                  <Spinner size={14} /> {previewJob.message || "Synthesizing"} · {Math.round(Number(previewJob.progress || 0))}%
                </span>
              )}
            </div>

            {preview?.url && (
              <div className="voice-player">
                <div className="voice-player-top">
                  <div className="voice-player-title">
                    <span className="voice-player-dot" />
                    {preview.engine || "xtts"} preview
                  </div>
                  <div className="voice-player-meta">
                    <Pill tone="cyan">{titleCase(preview.mode || mode)}</Pill>
                    <Pill tone="muted">{Number(preview.speed || speed).toFixed(2)}×</Pill>
                    <Pill tone="muted">{secondsText(preview.duration, 2)}</Pill>
                  </div>
                </div>
                <audio ref={audioRef} controls src={preview.url} preload="auto" className="audio-player" />
                <div className="voice-player-quote">“{preview.text}”</div>
              </div>
            )}
          </Card>
        </div>

        {/* Right column: summary + scene list */}
        <div className="voice-side">
          <Card className="voice-summary">
            <CardHead title="Narration status" icon={<Sparkles size={17} />} />
            <div className="voice-summary-stats">
              <div>
                <span className="voice-summary-value">{voicedCount}<small>/{scenes.length}</small></span>
                <span className="voice-summary-label">scenes voiced</span>
              </div>
              <div>
                <span className="voice-summary-value">{estimating ? "≈ " : ""}{secondsText(estimating ? totalWords / (2.55 * serverSpeed) + scenes.length * 0.42 : totalSpeech, 0)}</span>
                <span className="voice-summary-label">{estimating ? "estimated speech" : "speech synthesized"}</span>
              </div>
              <div>
                <span className="voice-summary-value">{totalWords}</span>
                <span className="voice-summary-label">narration words</span>
              </div>
            </div>
            <Progress value={scenes.length ? Math.round((voicedCount / scenes.length) * 100) : 0} tone={allVoiced ? "green" : "cyan"} />
            {allVoiced ? (
              <div className="voice-next">
                <CheckCircle2 size={16} />
                <div>
                  <div className="voice-next-title">Every scene is voiced and word-timed.</div>
                  <div className="voice-next-sub">The timeline has been rebuilt from real narration durations.</div>
                </div>
                <Link to={`/projects/${projectId}/timeline`} className="btn btn-primary btn-sm">
                  <span>Open timeline</span>
                  <ArrowRight size={14} />
                </Link>
              </div>
            ) : (
              <div className="voice-next pending">
                <Sparkles size={16} />
                <div>
                  <div className="voice-next-title">{voicedCount ? `${scenes.length - voicedCount} scene${scenes.length - voicedCount === 1 ? "" : "s"} still need narration` : "No narration synthesized yet"}</div>
                  <div className="voice-next-sub">Scene timing uses estimates until each scene is voiced.</div>
                </div>
              </div>
            )}
          </Card>

          <Card>
            <CardHead
              title="Scene narration"
              sub="Synthesize the full set, or single out a scene whose read needs another pass."
              icon={<Mic size={17} />}
            />
            <div className="voice-scene-list">
              {scenes.map((scene, index) => {
                const hasVoice = Boolean(scene.has_voice);
                const words = wordCount(scene.narration);
                const duration = Number(scene.voice?.duration || 0);
                const speaking = busy === `voice-${scene.scene_id}`;
                return (
                  <div className={`voice-scene ${hasVoice ? "voiced" : ""}`} key={scene.scene_id}>
                    <div className="voice-scene-rail">
                      <span className={`voice-scene-num ${hasVoice ? "done" : ""}`}>{hasVoice ? <CheckCircle2 size={14} /> : index + 1}</span>
                    </div>
                    <div className="voice-scene-body">
                      <div className="voice-scene-head">
                        <div className="voice-scene-title">
                          <span className="voice-scene-id">{scene.scene_id}</span>
                          <span className="voice-scene-caption">{scene.caption || "Untitled scene"}</span>
                        </div>
                        <div className="voice-scene-badges">
                          {hasVoice ? (
                            <>
                              <Pill tone="green"><CheckCircle2 size={11} /> Voiced</Pill>
                              <Pill tone="muted">{secondsText(duration, 2)}</Pill>
                              <Pill tone="muted">{scene.voice?.engine || "xtts"}</Pill>
                            </>
                          ) : (
                            <Pill tone="muted">Not voiced</Pill>
                          )}
                        </div>
                      </div>
                      <p className="voice-scene-text">{scene.narration}</p>
                      <div className="voice-scene-foot">
                        <span className="voice-scene-meta">
                          {words} words · {hasVoice ? `${(words / Math.max(duration, 0.1)).toFixed(1)} words/s` : `≈ ${secondsText(words / (2.55 * serverSpeed) + 0.35, 1)} at ${serverSpeed.toFixed(2)}×`}
                        </span>
                        <div className="voice-scene-actions">
                          {hasVoice && scene.audio_url ? (
                            <audio className="audio-player small" controls preload="none" src={scene.audio_url} />
                          ) : null}
                          <Button
                            variant={hasVoice ? "ghost" : "soft"}
                            size="sm"
                            icon={hasVoice ? <RefreshCw size={13} /> : <Mic size={13} />}
                            loading={speaking}
                            disabled={!approved || working || dirty}
                            title={!approved ? "Approve the storyboard first" : dirty ? "Save voice settings first" : hasVoice ? "Re-synthesize this scene" : "Synthesize this scene"}
                            onClick={() => synthesizeScene(scene.scene_id)}
                          >
                            {hasVoice ? "Re-synthesize" : "Synthesize"}
                          </Button>
                        </div>
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          </Card>

          <Card>
            <CardHead title="Voice reference" sub="Read-only — the clone identity is never altered by the studio." icon={<ShieldCheck size={17} />} />
            <div className="voice-ref-list">
              {(refs.length ? refs : [{ name: "Myyownvoice.mp3", primary: true }]).map((ref: any) => (
                <div className="voice-ref-row" key={ref.name}>
                  <span className="voice-ref-icon"><FileAudio size={15} /></span>
                  <div className="voice-ref-text">
                    <div className="voice-ref-name">{ref.name}</div>
                    <div className="voice-ref-meta">
                      {ref.primary ? "Primary clone reference" : "Alternate reference"}
                      {ref.size ? ` · ${fmtBytes(ref.size)}` : ""}
                      {ref.prepared ? " · cleaned reference prepared" : ""}
                    </div>
                  </div>
                  {ref.primary && <Pill tone="yellow"><Lock size={11} /> Primary</Pill>}
                </div>
              ))}
            </div>
            <div className="voice-ref-note">
              <Sparkles size={14} />
              <span>Word timestamps come from faster-whisper transcription of each synthesized clip, then feed caption highlighting and scene timing.</span>
            </div>
          </Card>
        </div>
      </div>
    </>
  );
}
