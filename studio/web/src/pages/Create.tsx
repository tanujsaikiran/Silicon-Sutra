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

const TOPIC_EXAMPLES = [
  "Why AI data centers are straining the power grid",
  "How humanoid robots are entering factories",
  "The EU AI Act's first enforcement wave",
  "Apple's on-device AI strategy, explained",
];

const SEARCH_EXAMPLES = [
  "Search trending AI topics online and generate a video",
  "Top breaking tech news today",
  "Latest semiconductor and GPU chip news",
  "Trending robotics or autonomous vehicle story",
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
  const [requestMode, setRequestMode] = useState<"search" | "topic">("search");
  const [topic, setTopic] = useState("");
  const [videoPack, setVideoPack] = useState<"default" | "single">("default");
  const [format, setFormat] = useState<string>(settings?.default_format || "reel");
  const [tone, setTone] = useState<string>(settings?.default_tone || "authoritative");
  const [duration, setDuration] = useState<number>(Number(settings?.target_duration || 55));
  const [sources, setSources] = useState("");
  const [instructions, setInstructions] = useState("");
  const [busy, setBusy] = useState<"auto" | "research" | "draft" | "discover" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [discovered, setDiscovered] = useState<{ best_topic?: string; reasoning?: string; candidates?: any[] } | null>(null);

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

  const discoverTopics = async () => {
    setBusy("discover");
    setError(null);
    try {
      const result = await post("/api/topics/discover", {
        query: topic.trim() || "trending technology news today",
        limit: 5,
      });
      setDiscovered(result);
      if (result?.candidates?.length) {
        toast(`Found ${result.candidates.length} trending topics`, "success");
      } else {
        toast("No live trending headlines found — try a different query", "info");
      }
    } catch (err) {
      setError(errorMessage(err));
      toast(errorMessage(err), "error");
    } finally {
      setBusy(null);
    }
  };

  const pickDiscoveredTopic = (candidate: any) => {
    setTopic(candidate.topic || "");
    if (candidate.url) {
      setSources((prev) => {
        const existing = prev.split(/[\n,]+/).map((item) => item.trim()).filter(Boolean);
        return existing.includes(candidate.url) ? prev : [candidate.url, ...existing].slice(0, 6).join("\n");
      });
    }
    setRequestMode("topic");
    toast("Topic selected — ready to generate", "success");
  };

  const submit = async (mode: "auto" | "research" | "draft") => {
    if (!topic.trim()) {
      setError(
        requestMode === "search"
          ? "Enter what you want AI to search for — e.g. 'trending AI topics today'."
          : "Write a topic first — one sentence is enough.",
      );
      return;
    }
    setBusy(mode);
    setError(null);
    try {
      const payload = {
        topic: topic.trim(),
        request_mode: requestMode,
        search_request: requestMode === "search" ? topic.trim() : "",
        video_pack: videoPack,
        format: videoPack === "default" ? "long" : format,
        tone,
        target_duration: videoPack === "default" ? 360 : format === "long" ? duration : durationValue,
        sources: sources
          .split(/[\n,]+/)
          .map((item) => item.trim())
          .filter(Boolean),
        instructions: instructions.trim(),
      };
      const created = await post("/api/projects", payload);
      const project = created.project;
      rememberProject(project.id);
      if (mode === "auto") {
        await post(`/api/projects/${project.id}/auto-run`, {});
        toast("Automated pipeline started — running straight through Render & QA", "success");
        navigate(`/projects/${project.id}/render`);
      } else if (mode === "research") {
        await post(`/api/projects/${project.id}/research`, {});
        toast("Project created — research is running", "success");
        navigate(`/projects/${project.id}/script`);
      } else {
        toast("Draft saved", "success");
        navigate(`/projects/${project.id}/script`);
      }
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
        sub="Choose Search to have AI find trending topics online, or enter your own Topic. The pipeline runs automatically straight through Render & Preview — jump into any section afterward if you want changes."
      />

      <div className="create-grid">
        <Card className="create-form-card">
          <div className="form-block">
            <div className="field-label">Input mode</div>
            <div className="mode-grid">
              <button
                type="button"
                className={`mode-card ${requestMode === "search" ? "active" : ""}`}
                onClick={() => {
                  setRequestMode("search");
                  setError(null);
                }}
              >
                <span className="mode-icon"><Search size={18} /></span>
                <span className="mode-text">
                  <strong>1. Search</strong>
                  <small>AI searches trending topics online &amp; generates</small>
                </span>
                {requestMode === "search" && <CheckCircle2 size={17} className="format-check" />}
              </button>
              <button
                type="button"
                className={`mode-card ${requestMode === "topic" ? "active" : ""}`}
                onClick={() => {
                  setRequestMode("topic");
                  setError(null);
                }}
              >
                <span className="mode-icon"><FileText size={18} /></span>
                <span className="mode-text">
                  <strong>2. Topic</strong>
                  <small>Use a specific topic or story angle you provide</small>
                </span>
                {requestMode === "topic" && <CheckCircle2 size={17} className="format-check" />}
              </button>
            </div>
          </div>

          <div className="form-block">
            <div className="field-label-row">
              <label className="field-label" htmlFor="topic">
                {requestMode === "search" ? "Search request (trending / online)" : "Topic or story angle"}
              </label>
              {requestMode === "search" && (
                <Button variant="soft" size="sm" icon={<Search size={14} />} loading={busy === "discover"} disabled={busy !== null} onClick={discoverTopics}>
                  Find trending topics
                </Button>
              )}
            </div>
            <textarea
              id="topic"
              className="textarea textarea-lg"
              placeholder={
                requestMode === "search"
                  ? "e.g. Search trending AI topics online and generate a video"
                  : "e.g. Why AI data centers are straining the power grid"
              }
              value={topic}
              maxLength={220}
              onChange={(event) => setTopic(event.target.value)}
            />
            <div className="field-foot">
              <div className="example-chips">
                <span className="muted-label">Try:</span>
                {(requestMode === "search" ? SEARCH_EXAMPLES : TOPIC_EXAMPLES).map((example) => (
                  <button key={example} type="button" className="chip" onClick={() => setTopic(example)}>
                    {example}
                  </button>
                ))}
              </div>
              <span className="char-count">{topic.length}/220</span>
            </div>

            {requestMode === "search" && discovered && (
              <div className="discover-panel">
                <div className="discover-head">
                  <Sparkles size={15} />
                  <span>
                    <strong>Live trending picks</strong>
                    {discovered.reasoning ? ` — ${discovered.reasoning}` : ""}
                  </span>
                </div>
                {discovered.candidates?.length ? (
                  <div className="discover-list">
                    {discovered.candidates.map((item, index) => (
                      <div className="discover-item" key={`${item.url || item.topic}-${index}`}>
                        <div className="discover-item-text">
                          <strong>{item.topic}</strong>
                          <small>
                            {item.publisher ? `${item.publisher} · ` : ""}
                            {item.why_trending || item.summary}
                          </small>
                        </div>
                        <Button variant="ghost" size="sm" icon={<ArrowRight size={13} />} onClick={() => pickDiscoveredTopic(item)}>
                          Use
                        </Button>
                      </div>
                    ))}
                  </div>
                ) : (
                  <p className="field-hint">No candidates returned — you can still click Generate video automatically and AI will search directly.</p>
                )}
              </div>
            )}
          </div>

          <div className="form-block">
            <div className="field-label">Video count</div>
            <div className="mode-grid">
              <button
                type="button"
                className={`mode-card ${videoPack === "default" ? "active" : ""}`}
                onClick={() => setVideoPack("default")}
              >
                <span className="mode-icon"><Clapperboard size={18} /></span>
                <span className="mode-text">
                  <strong>Default · 4 videos</strong>
                  <small>3 news Shorts (up to 60 seconds) + 1 longer multi-story roundup</small>
                </span>
                {videoPack === "default" && <CheckCircle2 size={17} className="format-check" />}
              </button>
              <button
                type="button"
                className={`mode-card ${videoPack === "single" ? "active" : ""}`}
                onClick={() => setVideoPack("single")}
              >
                <span className="mode-icon"><MonitorPlay size={18} /></span>
                <span className="mode-text">
                  <strong>1 video</strong>
                  <small>Create one video using the selected format</small>
                </span>
                {videoPack === "single" && <CheckCircle2 size={17} className="format-check" />}
              </button>
            </div>
            {videoPack === "default" && (
              <p className="field-hint">
                Searches for three distinct current stories, makes one Short per story, then creates a longer video that covers more news.
              </p>
            )}
          </div>

          {videoPack === "single" && (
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
          )}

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
            {videoPack === "single" && <div className="form-block">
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
            </div>}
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
            <Button variant="primary" size="lg" icon={<Sparkles size={17} />} loading={busy === "auto"} disabled={busy !== null} onClick={() => submit("auto")}>
              {videoPack === "default" ? "Generate 4 videos automatically" : "Generate video automatically"}
            </Button>
            <Button variant="soft" size="lg" loading={busy === "research"} disabled={busy !== null || videoPack === "default"} onClick={() => submit("research")}>
              Step-by-step (Script)
            </Button>
            <Button variant="ghost" size="lg" loading={busy === "draft"} disabled={busy !== null || videoPack === "default"} onClick={() => submit("draft")}>
              Save as draft
            </Button>
          </div>
          <p className="form-note">
            {videoPack === "default"
              ? "The package runs each video through research, scripting, visuals, voice, render and QA. You can stop the run from the render screen."
              : <>Automated run goes straight through {requestMode === "search" ? "Trending Search → " : ""}Research → Script → Visuals → Voice → Render &amp; QA with no manual pauses. Once rendered, jump to any section to make edits.</>}
          </p>
        </Card>

        <div className="create-side">
          <Card>
            <CardHead title="Your production run" sub="Runs automatically through Render & Preview — edit any section after if needed." icon={<LayoutTemplate size={17} />} />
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
