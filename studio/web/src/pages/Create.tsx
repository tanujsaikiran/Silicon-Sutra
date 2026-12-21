import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  ArrowRight,
  CheckCircle2,
  CircleAlert,
  Clapperboard,
  FileText,
  Globe2,
  LayoutTemplate,
  Mic,
  MonitorPlay,
  Search,
  Send,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import { errorMessage, post } from "../lib/api";
import { useStudio } from "../state/StudioContext";
import { Button, Card, CardHead, Pill, SectionTitle } from "../components/UI";

const EXAMPLES = [
  "Why AI data centers are straining the power grid",
  "How humanoid robots are entering factories",
  "The EU AI Act's first enforcement wave",
  "Apple's on-device AI strategy, explained",
];

const FORMAT_CARDS = [
  { id: "reel", title: "Instagram Reel", ratio: "9:16", res: "1080×1920", length: "45–60 seconds", note: "Punchy vertical news brief" },
  { id: "short", title: "YouTube Short", ratio: "9:16", res: "1080×1920", length: "45–60 seconds", note: "Same vertical cut, Shorts-first title" },
  { id: "long", title: "Long-form explainer", ratio: "16:9", res: "1920×1080", length: "5–7 minutes", note: "20–30 scene YouTube deep-dive" },
];

const TONES = [
  { id: "authoritative", label: "Authoritative", note: "Calm, factual, newsroom" },
  { id: "conversational", label: "Conversational", note: "Warm, direct, human" },
  { id: "analytical", label: "Analytical", note: "Why it matters, evidence-led" },
  { id: "urgent", label: "Urgent", note: "Fast, high-stakes briefing" },
];

const RUN_STEPS = [
  { icon: Search, title: "Research", text: "Pulls matching articles from trusted RSS feeds and Google News, plus any source URLs you supply. Gemini writes a strictly sourced factual brief." },
  { icon: FileText, title: "Script & fact audit", text: "A structured scene plan with narration, filmable visual descriptions, search queries, visual types, captions and emphasis words — then a second pass fact-checks every claim." },
  { icon: Clapperboard, title: "Visual intelligence", text: "Searches Pixabay and Pexels videos and photos, ranks candidates by relevance, quality, framing and diversity, and keeps alternatives for every scene." },
  { icon: Mic, title: "Locked voice clone", text: "Your existing XTTS v2 voice identity (Myyownvoice) with word-level timestamps for captions." },
  { icon: MonitorPlay, title: "Cinematic render", text: "Full-bleed 9:16 footage with camera motion, animated headlines, word-highlighted captions, branded intro/outro, ducked music bed and −14 LUFS loudness." },
  { icon: ShieldCheck, title: "QA gate", text: "Checks missing, irrelevant or duplicate visuals, aspect ratio, A/V sync, caption overflow, black frames, audio and loudness — then regenerates only failed scenes." },
  { icon: Send, title: "Export", text: "Master MP4, title, caption, hashtags, attribution and source list prepared for publishing." },
];

export default function Create() {
  const navigate = useNavigate();
  const { config, settings, rememberProject, toast } = useStudio();
  const [topic, setTopic] = useState("");
  const [format, setFormat] = useState<string>(settings?.default_format || "reel");
  const [tone, setTone] = useState<string>(settings?.default_tone || "authoritative");
  const [duration, setDuration] = useState<number>(Number(settings?.target_duration || 55));
  const [sources, setSources] = useState("");
  const [instructions, setInstructions] = useState("");
  const [busy, setBusy] = useState<"research" | "draft" | null>(null);
  const [error, setError] = useState<string | null>(null);

  const maxDuration = format === "long" ? 420 : 90;
  const minDuration = format === "long" ? 300 : 20;
  const durationValue = format === "long" ? Math.max(300, Math.min(420, duration * 6)) : Math.max(20, Math.min(90, duration));

  const providers = config?.providers || {};
  const readyChecks = useMemo(
    () => [
      { label: "Gemini", ok: Boolean(providers?.gemini?.configured), detail: providers?.gemini?.configured ? `${providers.gemini.model} · research, script, rerank` : "Add GEMINI_API_KEY to the server .env" },
      { label: "Stock search", ok: Boolean(providers?.pixabay?.configured || providers?.pexels?.configured), detail: providers?.pixabay?.configured ? "Pixabay video + images" : "Add PIXABAY_API_KEY to the server .env" },
      { label: "FFmpeg", ok: Boolean(providers?.ffmpeg?.installed), detail: providers?.ffmpeg?.installed ? "Compositor, captions, audio analysis" : "Install ffmpeg and ffprobe" },
      { label: "Voice clone", ok: true, detail: "Myyownvoice reference locked in voices/" },
    ],
    [providers],
  );

  const pickFormat = (next: string) => {
    setFormat(next);
    if (next === "long") {
      if (duration < 300) setDuration(360);
    } else if (duration > 90) {
      setDuration(55);
    }
  };

  const submit = async (mode: "research" | "draft") => {
    if (!topic.trim()) {
      setError("Write a topic first — one sentence is enough.");
      return;
    }
    setBusy(mode);
    setError(null);
    try {
      const payload = {
        topic: topic.trim(),
        format,
        tone,
        target_duration: format === "long" ? duration : durationValue,
        sources: sources
          .split(/[\n,]+/)
          .map((item) => item.trim())
          .filter(Boolean),
        instructions: instructions.trim(),
      };
      const created = await post("/api/projects", payload);
      const project = created.project;
      rememberProject(project.id);
      if (mode === "research") {
        await post(`/api/projects/${project.id}/research`, {});
        toast("Project created — research is running", "success");
      } else {
        toast("Draft saved", "success");
      }
      navigate(`/projects/${project.id}/script`);
    } catch (err) {
      setError(errorMessage(err));
      toast(errorMessage(err), "error");
    } finally {
      setBusy(null);
    }
  };

  return (
    <>
      <SectionTitle
        eyebrow="Create"
        title="What should we decode today?"
        sub="Give the studio a topic. It gathers sources, builds a factual brief and structured scene plan, finds the visuals, and holds at a storyboard review before any expensive render."
      />

      <div className="create-grid">
        <Card className="create-form-card">
          <div className="form-block">
            <label className="field-label" htmlFor="topic">
              Topic or story angle
            </label>
            <textarea
              id="topic"
              className="textarea textarea-lg"
              placeholder="e.g. Why AI data centers are straining the power grid"
              value={topic}
              maxLength={220}
              onChange={(event) => setTopic(event.target.value)}
            />
            <div className="field-foot">
              <div className="example-chips">
                <span className="muted-label">Try:</span>
                {EXAMPLES.map((example) => (
                  <button key={example} type="button" className="chip" onClick={() => setTopic(example)}>
                    {example}
                  </button>
                ))}
              </div>
              <span className="char-count">{topic.length}/220</span>
            </div>
          </div>

          <div className="form-block">
            <div className="field-label">Format</div>
            <div className="format-grid">
              {FORMAT_CARDS.map((item) => {
                const active = format === item.id;
                return (
                  <button
                    key={item.id}
                    type="button"
                    className={`format-card ${active ? "active" : ""}`}
                    onClick={() => pickFormat(item.id)}
                  >
                    <span className={`format-frame ${item.id === "long" ? "landscape" : ""}`}>
                      <span />
                    </span>
                    <span className="format-text">
                      <strong>{item.title}</strong>
                      <small>{item.ratio} · {item.res}</small>
                      <small>{item.length} · {item.note}</small>
                    </span>
                    {active && <CheckCircle2 size={17} className="format-check" />}
                  </button>
                );
              })}
            </div>
          </div>

          <div className="form-row">
            <div className="form-block">
              <div className="field-label">Tone</div>
              <div className="tone-grid">
                {TONES.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    className={`tone-card ${tone === item.id ? "active" : ""}`}
                    onClick={() => setTone(item.id)}
                  >
                    <strong>{item.label}</strong>
                    <small>{item.note}</small>
                  </button>
                ))}
              </div>
            </div>
            <div className="form-block">
              <div className="field-label">
                Target duration <span className="field-value">{format === "long" ? `${Math.round(durationValue / 60)} min` : `${durationValue} seconds`}</span>
              </div>
              <input
                type="range"
                className="range"
                min={minDuration}
                max={maxDuration}
                step={format === "long" ? 30 : 5}
                value={format === "long" ? Math.round(durationValue) : durationValue}
                onChange={(event) => setDuration(Number(event.target.value))}
              />
              <div className="range-scale">
                <span>{format === "long" ? "5 min" : "20s"}</span>
                <span>{format === "long" ? "7 min" : "90s"}</span>
              </div>
              <p className="field-hint">
                {format === "long"
                  ? "Long-form scripts run 20–30 scenes. Rendering takes proportionally longer."
                  : "Reels and Shorts land best at 45–60 seconds. The QA gate warns if the final render drifts far from this target."}
              </p>
            </div>
          </div>

          <div className="form-block">
            <label className="field-label" htmlFor="sources">
              Source URLs <span className="field-optional">optional</span>
            </label>
            <textarea
              id="sources"
              className="textarea"
              placeholder={"https://example.com/article-one\nhttps://example.com/article-two"}
              value={sources}
              onChange={(event) => setSources(event.target.value)}
            />
            <p className="field-hint">One per line, up to 6. If left empty, research pulls recent articles from trusted RSS feeds and Google News for the topic.</p>
          </div>

          <div className="form-block">
            <label className="field-label" htmlFor="instructions">
              Creative instructions <span className="field-optional">optional</span>
            </label>
            <textarea
              id="instructions"
              className="textarea"
              placeholder="e.g. Focus on the energy costs and what utilities are doing about it. Avoid hype."
              value={instructions}
              onChange={(event) => setInstructions(event.target.value)}
            />
          </div>

          {error && <div className="inline-error"><CircleAlert size={15} /> {error}</div>}

          <div className="form-actions">
            <Button variant="primary" size="lg" icon={<Sparkles size={17} />} loading={busy === "research"} disabled={busy !== null} onClick={() => submit("research")}>
              Create project &amp; run research
            </Button>
            <Button variant="ghost" size="lg" loading={busy === "draft"} disabled={busy !== null} onClick={() => submit("draft")}>
              Save as draft
            </Button>
          </div>
          <p className="form-note">Nothing is rendered until you approve the storyboard. Research and script use ~1 minute and a few Gemini calls.</p>
        </Card>

        <div className="create-side">
          <Card>
            <CardHead title="Your production run" sub="Fully automated, with a review gate before voice and render." icon={<LayoutTemplate size={17} />} />
            <div className="run-steps">
              {RUN_STEPS.map((step, index) => {
                const Icon = step.icon;
                return (
                  <div className="run-step" key={step.title}>
                    <div className="run-step-index">{String(index + 1).padStart(2, "0")}</div>
                    <div className="run-step-icon"><Icon size={16} /></div>
                    <div className="run-step-text">
                      <strong>{step.title}</strong>
                      <p>{step.text}</p>
                    </div>
                  </div>
                );
              })}
            </div>
          </Card>

          <Card>
            <CardHead title="Studio readiness" sub="Configuration is checked server-side." icon={<Globe2 size={17} />} />
            <div className="readiness-list">
              {readyChecks.map((check) => (
                <div className="readiness-row" key={check.label}>
                  <span className={`status-led ${check.ok ? "ok" : "warn"}`} />
                  <div>
                    <div className="readiness-name">{check.label}</div>
                    <div className="readiness-detail">{check.detail}</div>
                  </div>
                  <Pill tone={check.ok ? "green" : "yellow"}>{check.ok ? "Ready" : "Missing"}</Pill>
                </div>
              ))}
            </div>
          </Card>

          <div className="tip-card">
            <div className="tip-title"><Sparkles size={15} /> Topics that perform</div>
            <ul>
              <li>A concrete, recent development — not a broad explainer.</li>
              <li>Something with real footage: infrastructure, hardware, places, data.</li>
              <li>Numbers and claims that a source can back up.</li>
              <li>One clear question the video answers in under a minute.</li>
            </ul>
          </div>
        </div>
      </div>
    </>
  );
}
