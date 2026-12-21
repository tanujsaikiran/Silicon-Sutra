import { useEffect, useMemo, useState } from "react";
import { ImagePlus, Play, RefreshCw, Search, Sparkles } from "lucide-react";
import { errorMessage, get, patch, post } from "../lib/api";
import { useAction } from "../lib/useAction";
import { Button, Pill } from "./UI";

type StickerAsset = {
  id: string;
  category: string;
  label: string;
  keywords: string[];
  default_animation: string;
  preview_url: string;
};

type StickerCatalogue = {
  categories: { id: string; label: string }[];
  animations: string[];
  sequences: { id: string; label: string }[];
  positions: string[];
  stickers: StickerAsset[];
};

type Props = {
  projectId: string;
  scene: any;
  disabled?: boolean;
  onPreview: (scene: any) => void;
  refresh: () => Promise<void>;
};

const LABELS: Record<string, string> = {
  fade_in: "Fade in",
  scale_in: "Scale in",
  pop_bounce: "Pop / bounce",
  slide_in: "Slide in",
  float: "Float",
  rotate: "Rotate",
  pulse: "Pulse",
  draw_on: "Draw on",
  glow_emphasis: "Glow emphasis",
  connection: "Connection",
  fade_out: "Fade out",
  none: "No motion",
};

export default function StickerStudio({ projectId, scene, disabled = false, onPreview, refresh }: Props) {
  const { busy, run } = useAction();
  const [catalogue, setCatalogue] = useState<StickerCatalogue | null>(null);
  const [libraryOpen, setLibraryOpen] = useState(false);
  const [category, setCategory] = useState("all");
  const [query, setQuery] = useState("");
  const [loadError, setLoadError] = useState("");
  const metadata = scene.visual_metadata || {
    sticker_id: "none",
    sticker_category: "none",
    animation_type: "none",
    sequence_id: "none",
    screen_position: "upper_right",
    scale: 1,
    enabled: false,
  };
  const selected = catalogue?.stickers.find((item) => item.id === metadata.sticker_id);
  const previewSrc = metadata.sticker_id && metadata.sticker_id !== "none"
    ? `/api/stickers/${metadata.sticker_id}/preview?animation_type=${encodeURIComponent(metadata.animation_type || "fade_in")}&sequence_id=${encodeURIComponent(metadata.sequence_id || "none")}`
    : "";

  useEffect(() => {
    const controller = new AbortController();
    get<StickerCatalogue>("/api/stickers", controller.signal)
      .then(setCatalogue)
      .catch((error: unknown) => {
        if (!(error instanceof Error) || error.name !== "AbortError") setLoadError(errorMessage(error));
      });
    return () => controller.abort();
  }, []);

  const filtered = useMemo(() => {
    const assets = catalogue?.stickers || [];
    const term = query.trim().toLowerCase();
    return assets.filter((asset) => {
      if (category !== "all" && asset.category !== category) return false;
      if (!term) return true;
      return [asset.id, asset.label, ...asset.keywords].join(" ").toLowerCase().includes(term);
    });
  }, [catalogue, category, query]);

  const save = (changes: Record<string, unknown>, success: string) =>
    run(
      `sticker:${scene.scene_id}`,
      async () => {
        await patch(`/api/projects/${projectId}/scenes/${scene.scene_id}`, {
          visual_metadata: { ...metadata, ...changes },
        });
        await refresh();
      },
      success,
    );

  const choose = (asset: StickerAsset) => {
    void save(
      {
        sticker_id: asset.id,
        sticker_category: asset.category,
        animation_type: asset.default_animation,
        sequence_id: "none",
        enabled: true,
      },
      `${asset.label} selected`,
    );
    setLibraryOpen(false);
  };

  const regenerate = () =>
    run(
      `regenerate:${scene.scene_id}`,
      async () => {
        await post(`/api/projects/${projectId}/scenes/${scene.scene_id}/sticker/regenerate`, {});
        await refresh();
      },
      "Scene illustration replaced with a relevant original asset",
    );

  return (
    <section className="sticker-editor" aria-label={`Animated illustration for ${scene.scene_id}`}>
      <div className="sticker-editor-heading">
        <div>
          <strong>Animated illustration</strong>
          <span>{selected?.label || "No sticker selected"}</span>
        </div>
        {selected ? <Pill tone="cyan">{selected.category.replace(/_/g, " ")}</Pill> : <Pill tone="muted">Optional</Pill>}
      </div>

      <div className="sticker-editor-preview">
        {previewSrc ? (
          <img src={previewSrc} alt={`${selected?.label || "Sticker"} animation preview`} />
        ) : (
          <div className="sticker-editor-empty"><Sparkles size={16} /> Choose a scene illustration</div>
        )}
        <div className="sticker-editor-actions">
          <Button variant="soft" size="sm" icon={<ImagePlus size={13} />} disabled={disabled || !catalogue} onClick={() => setLibraryOpen((value) => !value)}>
            {selected ? "Replace sticker" : "Browse library"}
          </Button>
          <Button variant="ghost" size="sm" icon={<Play size={13} />} disabled={disabled} onClick={() => onPreview(scene)}>
            Preview scene
          </Button>
          <Button variant="ghost" size="sm" icon={<RefreshCw size={13} />} loading={busy === `regenerate:${scene.scene_id}`} disabled={disabled} onClick={regenerate}>
            Regenerate illustration
          </Button>
        </div>
      </div>

      {loadError && <p className="sticker-editor-error">{loadError}</p>}

      {libraryOpen && (
        <div className="sticker-library">
          <label className="sticker-search">
            <Search size={14} />
            <input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search a concept or sticker" />
          </label>
          <label className="sticker-category">
            <span>Category</span>
            <select value={category} onChange={(event) => setCategory(event.target.value)}>
              <option value="all">All categories</option>
              {(catalogue?.categories || []).map((item) => (
                <option key={item.id} value={item.id}>{item.label}</option>
              ))}
            </select>
          </label>
          <div className="sticker-library-grid">
            {filtered.map((asset) => (
              <button
                type="button"
                className={`sticker-library-item ${metadata.sticker_id === asset.id ? "selected" : ""}`}
                key={asset.id}
                onClick={() => choose(asset)}
                disabled={disabled || busy === `sticker:${scene.scene_id}`}
              >
                <img
                  src={`${asset.preview_url}?animation_type=${encodeURIComponent(asset.default_animation)}`}
                  alt=""
                  loading="lazy"
                />
                <span>{asset.label}</span>
              </button>
            ))}
            {!filtered.length && <div className="sticker-library-empty">No catalogue illustrations match this search.</div>}
          </div>
        </div>
      )}

      <div className="sticker-editor-controls">
        <label className="sticker-toggle">
          <input
            type="checkbox"
            checked={Boolean(metadata.enabled && metadata.sticker_id !== "none")}
            disabled={disabled || metadata.sticker_id === "none"}
            onChange={(event) => void save({ enabled: event.target.checked }, event.target.checked ? "Sticker enabled" : "Sticker disabled")}
          />
          <span>Show in this scene</span>
        </label>
        <label>
          <span>Animation</span>
          <select
            value={metadata.animation_type || "none"}
            disabled={disabled || metadata.sticker_id === "none"}
            onChange={(event) => void save({ animation_type: event.target.value }, "Sticker animation updated")}
          >
            {(catalogue?.animations || []).map((value) => <option value={value} key={value}>{LABELS[value] || value}</option>)}
          </select>
        </label>
        <label>
          <span>Sequence</span>
          <select
            value={metadata.sequence_id || "none"}
            disabled={disabled || metadata.sticker_id === "none"}
            onChange={(event) => void save({ sequence_id: event.target.value }, "Explanatory sequence updated")}
          >
            {(catalogue?.sequences || []).map((item) => <option value={item.id} key={item.id}>{item.label}</option>)}
          </select>
        </label>
        <label>
          <span>Position</span>
          <select
            value={metadata.screen_position || "upper_right"}
            disabled={disabled || metadata.sticker_id === "none"}
            onChange={(event) => void save({ screen_position: event.target.value }, "Sticker position updated")}
          >
            {(catalogue?.positions || []).map((value) => <option value={value} key={value}>{value.replace(/_/g, " ")}</option>)}
          </select>
        </label>
        <label className="sticker-scale">
          <span>Scale <b>{Number(metadata.scale || 1).toFixed(2)}×</b></span>
          <input
            type="range"
            min="0.55"
            max="1.25"
            step="0.05"
            value={Number(metadata.scale || 1)}
            disabled={disabled || metadata.sticker_id === "none"}
            onChange={(event) => void save({ scale: Number(event.target.value) }, "Sticker scale updated")}
          />
        </label>
        <label>
          <span>Label (optional)</span>
          <input
            type="text"
            maxLength={40}
            value={metadata.optional_label || ""}
            disabled={disabled || metadata.sticker_id === "none"}
            placeholder="Short factual label"
            onBlur={(event) => {
              if (event.target.value !== (metadata.optional_label || "")) {
                void save({ optional_label: event.target.value }, "Sticker label updated");
              }
            }}
          />
        </label>
      </div>
    </section>
  );
}
