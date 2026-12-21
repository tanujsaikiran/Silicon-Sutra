import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException

from studio import jobs, qa, render_engine, server, visuals


class StoryboardApprovalTests(unittest.TestCase):
    def setUp(self):
        self.project = {
            "id": "test-project",
            "scenes": [{"scene_id": "s1"}],
            "approval": {"approved": False},
        }

    @patch.object(server.store, "load_settings", return_value={"auto_approve": False})
    @patch.object(server, "_project_or_404")
    def test_force_does_not_bypass_voice_approval(self, project, _settings):
        project.return_value = self.project
        with self.assertRaises(HTTPException) as raised:
            server.post_voice("test-project", {"force": True})
        self.assertEqual(raised.exception.status_code, 409)

    @patch.object(server.store, "load_settings", return_value={"auto_approve": False})
    @patch.object(server, "_project_or_404")
    def test_force_does_not_bypass_render_approval(self, project, _settings):
        project.return_value = self.project
        with self.assertRaises(HTTPException) as raised:
            server.post_render("test-project", {"force": True})
        self.assertEqual(raised.exception.status_code, 409)


class HeavyJobTests(unittest.TestCase):
    def test_idle_heavy_worker_starts_without_waiting_on_its_lock(self):
        completed = threading.Event()

        def finish_job(_progress):
            completed.set()
            return {"ok": True}

        with patch.object(jobs, "_HEAVY_LOCK", threading.Lock()):
            queued = jobs.submit_job(
                "test-project",
                "test",
                finish_job,
                heavy=True,
            )
            self.assertTrue(completed.wait(2), "heavy job did not start")
            finished = jobs.wait_job(queued["id"], timeout=2)

        self.assertIsNotNone(finished)
        self.assertEqual(finished["status"], "done")
        self.assertEqual(finished["result"], {"ok": True})


class VisualRelevanceTests(unittest.TestCase):
    def test_search_queries_include_only_scene_matched_product_entities(self):
        project = {
            "research": {
                "entities": [
                    {"name": "Orion Phone X", "type": "product"},
                    {"name": "Northstar Robotics", "type": "company"},
                ]
            }
        }
        scene = {
            "primary_search_query": "phone camera closeup",
            "alternative_search_queries": ["smartphone lens assembly", "mobile device product"],
            "visual_description": "The Orion Phone X camera module in a studio.",
            "narration": "Orion Phone X introduces a new camera system.",
        }

        queries = visuals.build_queries(scene, project)

        self.assertEqual(queries[0], "phone camera closeup")
        self.assertEqual(queries[1], "Orion Phone X phone camera closeup")
        self.assertNotIn("Northstar Robotics phone camera closeup", queries)

    def test_generic_query_overlap_cannot_select_an_unrelated_subject(self):
        scene = {
            "primary_search_query": "luxury electric car parked",
            "alternative_search_queries": [
                "electric vehicle charging",
                "automotive battery installation",
            ],
            "keywords": ["electric car", "battery"],
            "visual_description": "An electric car at a charging station.",
            "caption": "A new test bed",
            "visual_type": "stock_video",
        }
        unrelated = {
            "asset_id": "bathroom-video",
            "provider": "pixabay",
            "kind": "video",
            "title": "Modern bathroom with mountain view Video",
            "description": "A luxury bathroom with a freestanding tub.",
            "tags": ["bathroom", "bathtub", "modern", "luxury", "mountain"],
            "width": 1280,
            "height": 720,
            "duration": 12,
        }

        score = visuals._heuristic_score(unrelated, scene, True, set(), [])

        self.assertFalse(score["subject_match"])
        self.assertLess(score["total"], 45)
        self.assertIn("no core subject terms match the scene", score["reasons"])

    def test_expanded_search_reaches_scene_specific_fallback_queries(self):
        scene = {
            "visual_type": "stock_video",
            "primary_search_query": "chip factory",
            "alternative_search_queries": ["wafer inspection", "semiconductor cleanroom"],
            "keywords": ["chip", "wafer"],
        }
        calls = []

        def fetch(_provider, _kind, query, _portrait):
            calls.append(query)
            return [{"asset_id": "first-result", "kind": "video", "provider": "local"}] if query == "chip factory" else []

        with patch.object(visuals, "_provider_order", return_value=["local"]), patch.object(
            visuals, "_fetch_provider", side_effect=fetch
        ):
            visuals._candidate_assets({}, scene, True)
            initial_queries = list(calls)
            calls.clear()
            visuals._candidate_assets({}, scene, True, expanded=True)

        self.assertEqual(initial_queries, ["chip factory", "wafer inspection"])
        self.assertEqual(
            calls,
            ["chip factory", "wafer inspection", "semiconductor cleanroom"],
        )


class CreativeQualityTests(unittest.TestCase):
    def test_transition_plan_varies_repeated_scene_transitions(self):
        parts = [
            {"kind": "intro"},
            {"kind": "scene", "transition": "fade"},
            {"kind": "scene", "transition": "fade"},
            {"kind": "scene", "transition": "fade"},
            {"kind": "scene", "transition": "none"},
            {"kind": "scene", "transition": "fade"},
        ]

        plan = render_engine.transition_plan(parts, "fade")

        self.assertEqual(
            [item["type"] for item in plan],
            ["fade", "fade", "slide", "none", "fade"],
        )
        self.assertEqual(
            sum(item["duration"] for item in plan),
            4 * render_engine.TRANSITION_SECONDS["fade"],
        )

    def test_freeze_segments_parse_ffmpeg_diagnostics(self):
        with patch.object(
            qa,
            "_run_capture",
            return_value=(
                0,
                "",
                "lavfi.freezedetect.freeze_start: 4.000\n"
                "lavfi.freezedetect.freeze_duration: 4.000\n"
                "lavfi.freezedetect.freeze_end: 8.000\n",
            ),
        ):
            segments, error = qa._freeze_segments(Path("final.mp4"))

        self.assertEqual(error, "")
        self.assertEqual(
            segments,
            [{"start": 4.0, "end": 8.0, "duration": 4.0}],
        )

    def test_creative_report_flags_repetitive_consecutive_visuals(self):
        with tempfile.TemporaryDirectory() as directory:
            project = {
                "id": "test-project",
                "format": "reel",
                "scenes": [
                    {
                        "scene_id": "s1",
                        "visual": {
                            "selected": {
                                "asset_id": "factory-1",
                                "title": "Semiconductor wafer factory production line machines",
                            }
                        },
                    },
                    {
                        "scene_id": "s2",
                        "visual": {
                            "selected": {
                                "asset_id": "factory-2",
                                "title": "Semiconductor wafer factory production line equipment",
                            }
                        },
                    },
                ],
            }
            with patch.object(qa.store, "project_dir", return_value=Path(directory)):
                report = qa._creative_report(project, Path(directory) / "missing.mp4")

        diversity = next(check for check in report["checks"] if check["id"] == "visual_diversity")
        self.assertEqual(diversity["status"], "warn")
        self.assertEqual(diversity["issues"][0]["scene_id"], "s2")


if __name__ == "__main__":
    unittest.main()
