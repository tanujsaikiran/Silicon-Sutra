import { useEffect } from "react";
import { BrowserRouter, Navigate, Route, Routes, useLocation, useParams } from "react-router-dom";
import Layout from "./components/Layout";
import { ProjectGate } from "./components/ProjectHeader";
import { ToastHost } from "./components/UI";
import { StudioProvider } from "./state/StudioContext";
import Dashboard from "./pages/Dashboard";
import Create from "./pages/Create";
import Script from "./pages/Script";
import Storyboard from "./pages/Storyboard";
import Voice from "./pages/Voice";
import Timeline from "./pages/Timeline";
import Render from "./pages/Render";
import Export from "./pages/Export";
import Library from "./pages/Library";
import Settings from "./pages/Settings";

const SCREENS: Record<string, any> = {
  script: Script,
  storyboard: Storyboard,
  voice: Voice,
  timeline: Timeline,
  render: Render,
  export: Export,
};

const LEGACY_SCREEN: Record<string, string> = {
  audio: "voice",
  preview: "render",
  publish: "export",
};

function ProjectWorkspace() {
  const { projectId = "", screen = "script" } = useParams();
  const key = LEGACY_SCREEN[screen] || screen;
  const Screen = SCREENS[key];
  if (!Screen) return <Navigate to={`/projects/${projectId}/script`} replace />;
  return <ProjectGate>{(ctx) => <Screen key={key} {...ctx} />}</ProjectGate>;
}

function ScrollToTop() {
  const location = useLocation();
  useEffect(() => {
    window.scrollTo(0, 0);
    document.querySelector(".main")?.scrollTo(0, 0);
  }, [location.pathname]);
  return null;
}

export default function App() {
  return (
    <BrowserRouter>
      <StudioProvider>
        <ScrollToTop />
        <Layout>
          <Routes>
            <Route path="/" element={<Dashboard />} />
            <Route path="/create" element={<Create />} />
            <Route path="/library" element={<Library />} />
            <Route path="/settings" element={<Settings />} />
            <Route path="/projects/:projectId" element={<Navigate to="script" replace />} />
            <Route path="/projects/:projectId/:screen" element={<ProjectWorkspace />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </Layout>
        <ToastHost />
      </StudioProvider>
    </BrowserRouter>
  );
}
