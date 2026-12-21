import { useCallback, useEffect, useMemo, useState } from "react";
import {
  ArrowDown,
  ArrowUp,
  Clapperboard,
  Database,
  FileText,
  Film,
  Gauge,
  KeyRound,
  Lock,
  Mic,
  RefreshCw,
  RotateCcw,
  Save,
  Server,
  Settings2,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  Volume2,
  Zap,
} from "lucide-react";
import { errorMessage, get, put } from "../lib/api";
import { fmtBytes, titleCase } from "../lib/format";
import { useStudio } from "../state/StudioContext";
import { Button, Card, CardHead, ErrorBlock, LoadingBlock, Pill, SectionTitle, Segmented, Switch } from "../components/UI";

const PRESETS = ["ultrafast", "superfast", "veryfast", "faster", "fast", "medium", "slow"];
const TONES = ["authoritative", "conversational", "analytical", "urgent"];
const PROVIDER_NAMES: Record<string, { label: string; detail: string }> = {
  pixabay: { label: "Pixabay", detail: "Stock video + photo search" },
  pexels: { label: "Pexels", detail: "Secondary stock video + photo search" },
  local: { label: "Local library", detail: "Uploaded or bundled local footage" },
};

function normalize(settings: any): any {
  return {
    default_format: settings.default_format || "reel",
    default_tone: settings.default_tone || "authoritative",
    target_duration: Number(settings.target_duration ?? 55),
    voice_mode: settings.voice_mode || "clone",
    tts_speed: Number(settings.tts_speed ?? 1.06),
    music_bed: Boolean(settings.music_bed),
    transition: settings.transition || "fade",
    visual_min_score: Number(settings.visual_min_score ?? 45),
    visual_rerank: Boolean(settings.visual_rerank),
    auto_approve: Boolean(settings.auto_approve),
    intro: Boolean(settings.intro),
    outro: Boolean(settings.outro),
    provider_order: Array.isArray(settings.provider_order) ? [...settings.provider_order] : ["pixabay", "pexels", "local"],
    render_crf: String(settings.render_crf ?? "19"),
    render_preset: settings.render_preset || "medium",
    target_lufs: Number(settings.target_lufs ?? -14),
    visual_max_alternatives: Number(settings.visual_max_alternatives ?? 8),
  };
}

export default function Settings() {
  const { config, applySettings, refreshMeta, toast } = useStudio();
  const [defaults, setDefaults] = useState<any>(null);
  const [draft, setDraft] = useState<any>(null);
  const [saved, setSaved] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [voices, setVoices] = useState<any>(null);
  const [health, setHealth] = useState<any>(null);
  const [providerConfig, setProviderConfig] = useState<any>(config || {});

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [settingsData, voicesData, healthData] = await Promise.all([
        get("/api/settings"),
        get("/api/voices").catch(() => null),
        get("/api/health").catch(() => null),
      ]);
      const normalized = normalize(settingsData.settings || {});
      setSaved(normalized);
      setDraft(normalized);
      setDefaults(normalize(settingsData.defaults || {}));
      setProviderConfig(settingsData.config || {});
      setVoices(voicesData);
      setHealth(healthData);
      setError(null);
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const dirty = useMemo(() => Boolean(draft && saved) && JSON.stringify(normalize(draft)) !== JSON.stringify(normalize(saved)), [draft, saved]);

  const patch = (changes: Record<string, any>) => setDraft((current: any) => ({ ...current, ...changes }));

  const save = async () => {
    if (!draft) return;
    setSaving(true);
    try {
      const payload = normalize(draft);
      const result = await put("/api/settings", { settings: payload });
      const normalized = normalize(result.settings || payload);
      setSaved(normalized);
      setDraft(normalized);
      applySettings(result.settings || payload);
      refreshMeta();
      toast("Settings saved — applied to new jobs and renders", "success");
    } catch (err) {
      toast(errorMessage(err), "error");
    } finally {
      setSaving(false);
    }
  };

  const moveProvider = (index: number, direction: -1 | 1) => {
    const order: string[] = [...(draft.provider_order || [])];
    const target = index + direction;
    if (target < 0 || target >= order.length) return;
    [order[index], order[target]] = [order[target], order[index]];
    patch({ provider_order: order });
  };

  if (loading && !draft) {
    return (
      <div className="loading-wrap">
        <LoadingBlock label="Loading studio settings…" />
      </div>
    );
  }
  if (error && !draft) {
    return <ErrorBlock message={error} title="Could not load settings" action={<Button variant="primary" size="sm" onClick={load}>Try again</Button>} />;
  }
  if (!draft) return null;

  const providers = providerConfig?.providers || {};
  const providerRows = [
    {
      key: "gemini",
      label: "Google Gemini",
      ok: Boolean(providers?.gemini?.configured),
      detail: providers?.gemini?.configured ? `${providers.gemini.model} · key ${providers.gemini.key_hint || "configured"}` : "Not configured — add GEMINI_API_KEY on the server",
      extra: providers?.gemini?.image_model ? `Image model: ${providers.gemini.image_model}` : "Text reasoning only · original graphics draw locally",
    },
    { key: "pixabay", label: "Pixabay", ok: Boolean(providers?.pixabay?.configured), detail: providers?.pixabay?.configured ? "API key present on the server" : "Not configured — add PIXABAY_API_KEY" },
    { key: "pexels", label: "Pexels (optional)", ok: Boolean(providers?.pexels?.configured), detail: providers?.pexels?.configured ? "API key present on the server" : "Optional fallback — add PEXELS_API_KEY" },
    { key: "youtube", label: "YouTube upload (optional)", ok: Boolean(providers?.youtube?.configured), detail: providers?.youtube?.configured ? "OAuth client available" : "Optional — configure the existing youtube_upload OAuth client" },
    { key: "ffmpeg", label: "FFmpeg + ffprobe", ok: Boolean(providers?.ffmpeg?.installed), detail: providers?.ffmpeg?.installed ? "Compositor, subtitles, audio analysis ready" : "Not found on PATH" },
    { key: "remotion", label: "Remotion motion layer (optional)", ok: Boolean(providers?.remotion?.enabled), detail: providers?.remotion?.enabled ? "Enabled" : "Optional and disabled — native FFmpeg + Pillow motion graphics are active" },
  ];

  return (
    <>
      <SectionTitle
        eyebrow="Studio configuration"
        title="Settings"
        sub="Defaults for new projects, visual-intelligence thresholds, render encoding, audio targets, production gates and read-only provider status. Secrets stay server-side."
        right={
          <>
            <Button variant="ghost" icon={<RotateCcw size={15} />} disabled={!defaults || saving} onClick={() => defaults && setDraft(defaults)}>
              Load defaults
            </Button>
            <Button variant="ghost" icon={<RefreshCw size={15} />} loading={loading} onClick={load}>
              Reload
            </Button>
            <Button variant="primary" icon={<Save size={15} />} loading={saving} disabled={!dirty} onClick={save}>
              {dirty ? "Save changes" : "Saved"}
            </Button>
          </>
        }
      />

      {dirty && (
        <div className="settings-dirty-bar">
          <span><span className="status-led warn" /> You have unsaved changes. Saving applies them to new jobs and renders immediately.</span>
          <div className="settings-dirty-actions">
            <Button variant="ghost" size="sm" disabled={saving} onClick={() => setDraft(saved)}>Discard</Button>
            <Button variant="primary" size="sm" icon={<Save size={14} />} loading={saving} onClick={save}>Save changes</Button>
          </div>
        </div>
      )}

      <div className="settings-grid">
        <div className="settings-main">
          {/* New project defaults */}
          <Card>
            <CardHead title="New project defaults" sub="Pre-fills the Create screen. Each project can still override these in its brief." icon={<Sparkles size={17} />} />
            <div className="settings-rows">
              <div className="settings-row">
                <div className="settings-row-label">
                  <strong>Default format</strong>
                  <span>Target canvas and length for new projects.</span>
                </div>
                <Segmented
                  options={[
                    { value: "reel", label: "Instagram Reel" },
                    { value: "short", label: "YouTube Short" },
                    { value: "long", label: "Long-form" },
                  ]}
                  value={draft.default_format}
                  onChange={(value) => patch({ default_format: value })}
                />
              </div>
              <div className="settings-row">
                <div className="settings-row-label">
                  <strong>Default tone</strong>
                  <span>Editorial voice Gemini uses when scripting.</span>
                </div>
                <select className="select settings-control" value={draft.default_tone} onChange={(event) => patch({ default_tone: event.target.value })}>
                  {TONES.map((tone) => <option value={tone} key={tone}>{titleCase(tone)}</option>)}
                </select>
              </div>
              <div className="settings-row">
                <div className="settings-row-label">
                  <strong>Default target duration</strong>
                  <span>Reels and Shorts: 20–90s · Long-form: 300–600s.</span>
                </div>
                <div className="settings-number">
                  <input className="input" type="number" min={20} max={600} step={5} value={draft.target_duration} onChange={(event) => patch({ target_duration: Number(event.target.value) })} />
                  <span>seconds</span>
                </div>
              </div>
            </div>
          </Card>

          {/* Voice */}
          <Card>
            <CardHead title="Voice defaults" sub="The clone identity is locked. These defaults control delivery for new projects." icon={<Mic size={17} />} />
            <div className="settings-rows">
              <div className="settings-row">
                <div className="settings-row-label">
                  <strong>Voice mode</strong>
                  <span>Clone keeps the exact reference; blend uses the same locked reference with the alternate engine mode.</span>
                </div>
                <Segmented
                  options={[
                    { value: "clone", label: "Voice clone" },
                    { value: "blend", label: "Clone · blend" },
                  ]}
                  value={draft.voice_mode}
                  onChange={(value) => patch({ voice_mode: value })}
                />
              </div>
              <div className="settings-row">
                <div className="settings-row-label">
                  <strong>Default speaking pace <em>{Number(draft.tts_speed).toFixed(2)}×</em></strong>
                  <span>Original channel pace is 1.06×.</span>
                </div>
                <div className="settings-range">
                  <input className="range" type="range" min={0.75} max={1.3} step={0.01} value={draft.tts_speed} onChange={(event) => patch({ tts_speed: Number(event.target.value) })} />
                  <div className="range-scale"><span>0.75×</span><span>1.06×</span><span>1.30×</span></div>
                </div>
              </div>
            </div>
          </Card>

          {/* Visual intelligence */}
          <Card>
            <CardHead title="Visual intelligence" sub="Controls how stock footage, photos and originals are ranked and how many fallbacks are kept." icon={<SlidersHorizontal size={17} />} />
            <div className="settings-rows">
              <div className="settings-row">
                <div className="settings-row-label">
                  <strong>Minimum relevance score <em>{draft.visual_min_score}/100</em></strong>
                  <span>Results below this relevance bar are rejected. If nothing clears it, the scene receives an original chart, map, diagram or abstract graphic instead.</span>
                </div>
                <div className="settings-range">
                  <input className="range" type="range" min={0} max={100} step={1} value={draft.visual_min_score} onChange={(event) => patch({ visual_min_score: Number(event.target.value) })} />
                  <div className="range-scale"><span>0 · permissive</span><span>45 · balanced</span><span>100 · strict</span></div>
                </div>
              </div>
              <div className="settings-row">
                <div className="settings-row-label">
                  <strong>Gemini semantic rerank</strong>
                  <span>Adds an LLM relevance pass over shortlisted candidates. Disable to avoid extra Gemini calls.</span>
                </div>
                <Switch checked={Boolean(draft.visual_rerank)} onChange={(value) => patch({ visual_rerank: value })} label="Rerank shortlisted visuals" />
              </div>
              <div className="settings-row">
                <div className="settings-row-label">
                  <strong>Alternatives kept per scene</strong>
                  <span>How many ranked backup candidates stay available in the storyboard review.</span>
                </div>
                <div className="settings-number">
                  <input className="input" type="number" min={3} max={12} step={1} value={draft.visual_max_alternatives} onChange={(event) => patch({ visual_max_alternatives: Number(event.target.value) })} />
                  <span>candidates</span>
                </div>
              </div>
              <div className="settings-row">
                <div className="settings-row-label">
                  <strong>Provider priority</strong>
                  <span>Search order across stock sources. Local library assets are always considered too.</span>
                </div>
                <div className="provider-order">
                  {(draft.provider_order || []).map((provider: string, index: number) => (
                    <div className="provider-order-row" key={provider}>
                      <span className="provider-order-index">{index + 1}</span>
                      <div className="provider-order-text">
                        <strong>{PROVIDER_NAMES[provider]?.label || titleCase(provider)}</strong>
                        <span>{PROVIDER_NAMES[provider]?.detail || "Stock provider"}</span>
                      </div>
                      {provider === "pexels" && !providers?.pexels?.configured && <Pill tone="muted">No key</Pill>}
                      {provider === "pixabay" && !providers?.pixabay?.configured && <Pill tone="yellow">No key</Pill>}
                      <Button variant="ghost" size="sm" icon={<ArrowUp size={14} />} disabled={index === 0} onClick={() => moveProvider(index, -1)}>
                        Up
                      </Button>
                      <Button variant="ghost" size="sm" icon={<ArrowDown size={14} />} disabled={index === (draft.provider_order || []).length - 1} onClick={() => moveProvider(index, 1)}>
                        Down
                      </Button>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </Card>

          {/* Render */}
          <Card>
            <CardHead title="Render &amp; encoding" sub="Cinematic composition quality and speed. Changes apply to the next render." icon={<Film size={17} />} />
            <div className="settings-rows">
              <div className="settings-row">
                <div className="settings-row-label">
                  <strong>Scene transition</strong>
                  <span>This is the fallback; scene intent can vary adjacent joins to avoid repeating the same transition.</span>
                </div>
                <Segmented
                  options={[
                    { value: "fade", label: "Crossfade" },
                    { value: "slide", label: "Slide" },
                  ]}
                  value={draft.transition}
                  onChange={(value) => patch({ transition: value })}
                />
              </div>
              <div className="settings-row">
                <div className="settings-row-label">
                  <strong>Branded intro &amp; outro</strong>
                  <span>Channel ident with “daily tech intelligence” and the follow outro.</span>
                </div>
                <div className="settings-toggle-pair">
                  <Switch checked={Boolean(draft.intro)} onChange={(value) => patch({ intro: value })} label="Intro" />
                  <Switch checked={Boolean(draft.outro)} onChange={(value) => patch({ outro: value })} label="Outro" />
                </div>
              </div>
              <div className="settings-row">
                <div className="settings-row-label">
                  <strong>H.264 quality (CRF) <em>{draft.render_crf}</em></strong>
                  <span>Lower is higher quality and a larger file. 18–20 is visually transparent for vertical video.</span>
                </div>
                <div className="settings-range">
                  <input className="range" type="range" min={14} max={30} step={1} value={Number(draft.render_crf)} onChange={(event) => patch({ render_crf: String(event.target.value) })} />
                  <div className="range-scale"><span>14 · max quality</span><span>19 · default</span><span>30 · small file</span></div>
                </div>
              </div>
              <div className="settings-row">
                <div className="settings-row-label">
                  <strong>Encoding preset</strong>
                  <span>Slower presets compress better at the same CRF.</span>
                </div>
                <select className="select settings-control" value={draft.render_preset} onChange={(event) => patch({ render_preset: event.target.value })}>
                  {PRESETS.map((preset) => <option value={preset} key={preset}>{titleCase(preset)}</option>)}
                </select>
              </div>
            </div>
          </Card>

          {/* Audio */}
          <Card>
            <CardHead title="Audio &amp; loudness" sub="Music bed ducking, transition SFX and master loudness normalisation." icon={<Volume2 size={17} />} />
            <div className="settings-rows">
              <div className="settings-row">
                <div className="settings-row-label">
                  <strong>Ducked music bed + transition SFX</strong>
                  <span>Procedural music bed automatically ducks under narration, with subtle whooshes at scene boundaries.</span>
                </div>
                <Switch checked={Boolean(draft.music_bed)} onChange={(value) => patch({ music_bed: value })} label="Enable music bed" />
              </div>
              <div className="settings-row">
                <div className="settings-row-label">
                  <strong>Master loudness target <em>{Number(draft.target_lufs).toFixed(1)} LUFS</em></strong>
                  <span>Integrated loudness for the final mix. −14 LUFS suits Instagram, YouTube and TikTok.</span>
                </div>
                <div className="settings-number">
                  <input className="input" type="number" min={-24} max={-10} step={0.5} value={draft.target_lufs} onChange={(event) => patch({ target_lufs: Number(event.target.value) })} />
                  <span>LUFS</span>
                </div>
              </div>
            </div>
          </Card>

          {/* Production gate */}
          <Card>
            <CardHead title="Production gate" sub="Human review keeps compute spend predictable." icon={<ShieldCheck size={17} />} />
            <div className="settings-rows">
              <div className="settings-row">
                <div className="settings-row-label">
                  <strong>Auto-approve storyboards</strong>
                  <span>
                    Off by default. When off, voice synthesis and rendering refuse to run until the storyboard is explicitly approved on the review screen.
                    Leave off when you want a manual gate before every paid step.
                  </span>
                </div>
                <Switch checked={Boolean(draft.auto_approve)} onChange={(value) => patch({ auto_approve: value })} label={draft.auto_approve ? "Auto-approve on" : "Manual approval"} />
              </div>
            </div>
          </Card>
        </div>

        {/* Side column */}
        <div className="settings-side">
          <Card>
            <CardHead title="Provider readiness" sub="Keys are read from the server environment (.env) and never sent to this browser." icon={<KeyRound size={17} />} />
            <div className="provider-rows">
              {providerRows.map((row) => (
                <div className="provider-row settings-provider-row" key={row.key}>
                  <span className={`status-led ${row.ok ? "ok" : "off"}`} />
                  <div className="provider-row-text">
                    <div className="provider-row-name">{row.label}</div>
                    <div className="provider-row-detail">{row.detail}</div>
                    {row.extra && <div className="provider-row-extra">{row.extra}</div>}
                  </div>
                  <Pill tone={row.ok ? "green" : "muted"}>{row.ok ? "Ready" : "Off"}</Pill>
                </div>
              ))}
            </div>
            <div className="settings-note">
              <Lock size={13} />
              <span>
                To change a key, edit <code>.env</code> on the server and restart <code>python -m studio.server</code>. The API only exposes configured flags and a
                masked key hint{providers?.gemini?.key_hint ? ` (${providers.gemini.key_hint})` : ""}.
              </span>
            </div>
          </Card>

          <Card>
            <CardHead title="Studio status" icon={<Server size={17} />} />
            <div className="settings-facts">
              <div><span>Channel</span><strong>{health?.channel || config?.channel || "Silicon Sutra"}</strong></div>
              <div><span>Studio version</span><strong>{health?.version || config?.version || "2.0.0"}</strong></div>
              <div><span>API</span><strong>{health?.status === "ok" ? "Connected" : "Unknown"}</strong></div>
              <div><span>Frontend bundle</span><strong>{health?.web_built === false ? "Dev server" : "Built"}</strong></div>
              <div><span>FFmpeg</span><strong>{health?.ffmpeg ? "Available" : "Unavailable"}</strong></div>
              <div><span>Default canvas</span><strong>1080×1920 · 30 fps</strong></div>
            </div>
          </Card>

          <Card>
            <CardHead title="Locked voice identity" sub="Preserved from the original production pipeline." icon={<Lock size={17} />} />
            <div className="settings-voice">
              <div className="settings-voice-top">
                <span className="voice-orb" />
                <div>
                  <div className="settings-voice-name">{voices?.identity || "Myyownvoice"}</div>
                  <div className="settings-voice-sub">{(voices?.engine || "xtts").toUpperCase()} v2 · identity locked</div>
                </div>
                <Pill tone="yellow"><Lock size={11} /> Locked</Pill>
              </div>
              <div className="settings-facts compact">
                <div><span>Timing</span><strong>{voices?.timing || "faster-whisper word timestamps"}</strong></div>
                <div><span>Modes</span><strong>{(voices?.modes || []).map((mode: any) => mode.label).join(" · ") || "Clone · Blend"}</strong></div>
              </div>
              <div className="voice-ref-list">
                {(voices?.references || []).map((ref: any) => (
                  <div className="voice-ref-row" key={ref.name}>
                    <span className="voice-ref-icon"><Gauge size={15} /></span>
                    <div className="voice-ref-text">
                      <div className="voice-ref-name">{ref.name}</div>
                      <div className="voice-ref-meta">{ref.primary ? "Primary clone reference" : "Alternate reference"}{ref.size ? ` · ${fmtBytes(ref.size)}` : ""}</div>
                    </div>
                    {ref.primary ? <Pill tone="yellow">Primary</Pill> : null}
                  </div>
                ))}
                {!voices?.references?.length && <div className="muted-block"><Database size={14} /> Reference files are read from the voices/ folder.</div>}
              </div>
            </div>
          </Card>

          <Card className="settings-pipeline-card">
            <CardHead title="How settings flow" icon={<Zap size={17} />} />
            <ul className="settings-flow">
              <li><Clapperboard size={15} /><span><strong>New projects</strong> inherit format, tone and duration.</span></li>
              <li><FileText size={15} /><span><strong>Visual search</strong> uses the relevance threshold, rerank flag, provider order and alternative count.</span></li>
              <li><Mic size={15} /><span><strong>Voice jobs</strong> default to the selected mode and pace unless a project overrides them.</span></li>
              <li><Film size={15} /><span><strong>Render &amp; QA</strong> read transition, intro/outro, music, CRF, preset and loudness live when a job starts.</span></li>
            </ul>
          </Card>
        </div>
      </div>
    </>
  );
}
