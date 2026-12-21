import { useEffect } from "react";
import type { ReactNode } from "react";
import { Link, useParams } from "react-router-dom";
import { AlertTriangle, ArrowRight, Check, RefreshCw } from "lucide-react";
import { useProject } from "../lib/useProject";
import { PIPELINE, stepStates, nextStep } from "../lib/format";
import { useStudio } from "../state/StudioContext";
import { Button, Card, ErrorBlock, LoadingBlock, Pill, QaPill, StageBanner, StatusPill } from "./UI";

export const FORMAT_LABEL: Record<string, string> = {
  reel: "Instagram Reel · 9:16 · 1080×1920",
  short: "YouTube Short · 9:16 · 1080×1920",
  long: "Long-form · 16:9 · 1920×1080",
};

export function ProjectGate({
  children,
}: {
  children: (context: { project: any; projectId: string; refresh: () => Promise<void> }) => ReactNode;
}) {
  const { projectId = "" } = useParams();
  const { project, loading, error, refresh } = useProject(projectId);
  const { rememberProject, toast } = useStudio();

  useEffect(() => {
    if (projectId) rememberProject(projectId);
  }, [projectId, rememberProject]);

  const refreshWithToast = async () => {
    await refresh();
    toast("Project refreshed", "info");
  };

  if (loading && !project) {
    return (
      <div className="loading-wrap">
        <LoadingBlock label="Loading project workspace…" />
      </div>
    );
  }
  if (!project) {
    return (
      <ErrorBlock
        title="Project unavailable"
        message={error || "This project could not be loaded."}
        action={
          <Link to="/create" className="btn btn-primary btn-sm">
            Create a new project
          </Link>
        }
      />
    );
  }
  return (
    <>
      <ProjectHeader project={project} onRefresh={refreshWithToast} />
      {children({ project, projectId, refresh })}
    </>
  );
}

export function ProjectHeader({ project, onRefresh }: { project: any; onRefresh: () => void }) {
  const states = stepStates(project);
  const next = nextStep(project);
  const scenes = project.scenes || [];
  const approved = Boolean(project.approval?.approved);
  const summary = project.summary || {};
  const title = project.script?.title || project.topic || "Untitled project";

  return (
    <Card className="project-header">
      <div className="project-header-top">
        <div className="project-header-title">
          <div className="eyebrow">
            Project {project.id} <span className="dot-sep">·</span> {FORMAT_LABEL[project.format] || project.format}
          </div>
          <h1>{title}</h1>
          {project.topic && project.topic !== title && <div className="project-topic">{project.topic}</div>}
          <div className="project-pills">
            <StatusPill status={project.status} />
            <Pill tone={approved ? "yellow" : "muted"}>{approved ? "Storyboard approved" : "Awaiting approval"}</Pill>
            {project.qa ? <QaPill status={project.qa.status} /> : null}
            <Pill tone="muted">
              {scenes.length} scenes · ~{Math.round(summary.words || 0)} words · {Math.round(summary.estimated_duration || 0)}s draft
            </Pill>
            {project.error ? (
              <Pill tone="red" title={project.error}>
                <AlertTriangle size={12} /> Last job error
              </Pill>
            ) : null}
          </div>
        </div>
        <div className="project-header-actions">
          <Button variant="ghost" size="sm" icon={<RefreshCw size={14} />} onClick={onRefresh}>
            Refresh
          </Button>
          {next && (
            <Link to={`/projects/${project.id}/${next.screen}`} className="btn btn-primary btn-sm">
              <span>{next.label}</span>
              <ArrowRight size={15} />
            </Link>
          )}
        </div>
      </div>

      <StageBanner project={project} />

      <div className="pipeline-rail" aria-label="Production pipeline">
        {PIPELINE.map((step, index) => {
          const state = states[step.id];
          return (
            <Link
              key={step.id}
              to={`/projects/${project.id}/${step.screen}`}
              className={`rail-step rail-${state}`}
              title={`${step.label} — ${step.detail}`}
            >
              <span className="rail-dot">
                {state === "done" ? <Check size={12} /> : state === "failed" ? <AlertTriangle size={12} /> : index + 1}
              </span>
              <span className="rail-text">
                <span className="rail-label">{step.label}</span>
                <span className="rail-detail">{step.detail}</span>
              </span>
            </Link>
          );
        })}
      </div>
    </Card>
  );
}
