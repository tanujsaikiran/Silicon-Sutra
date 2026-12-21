import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException
from PIL import Image, ImageDraw

from studio import captions, editorial, jobs, qa, render_engine, server, visuals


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


class RenderEditorialGateTests(unittest.TestCase):
    def test_incoherent_existing_script_is_rejected_before_render_preparation(self):
        project = {
            "id": "test-project",
            "research": {"summary": "A model comparison."},
            "scenes": [
                {"scene_id": "s1", "narration": "A price tier saves both from a safety incident."}
            ],
        }
        with patch.object(jobs.store, "load_project", return_value=project), patch.object(
            jobs.editorial,
            "_review_script_coherence",
            return_value=["s1: the price tier is unrelated to the safety incident."],
        ), patch.object(jobs, "_ensure_visuals") as ensure_visuals, patch.object(
            jobs.store, "log"
        ) as log:
            with self.assertRaisesRegex(ValueError, "editorial coherence review"):
                jobs.render_job("test-project")

        ensure_visuals.assert_not_called()
        log.assert_called_once()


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

    def test_running_job_can_be_stopped(self):
        started = threading.Event()

        def wait_until_stopped(_progress):
            started.set()
            while True:
                time.sleep(0.01)
                jobs.check_cancelled()

        with patch.object(jobs.store, "update_project"):
            queued = jobs.submit_job("test-project", "test", wait_until_stopped)
            self.assertTrue(started.wait(2))
            self.assertEqual(jobs.request_stop({"test-project"}), [queued["id"]])
            finished = jobs.wait_job(queued["id"], timeout=2)

        self.assertIsNotNone(finished)
        self.assertEqual(finished["status"], "cancelled")
        self.assertEqual(finished["message"], "Stopped by user")


class VideoPackTests(unittest.TestCase):
    def test_batch_candidates_are_unique_and_can_be_filled_from_source_list(self):
        discovery = {
            "candidates": [
                {"topic": "AI chip launch", "url": "https://news.example/chips"},
                {"topic": "AI chip launch", "url": "https://news.example/chips-copy"},
            ],
            "sources": [
                {"title": "AI chip launch", "url": "https://news.example/chips"},
                {"title": "Robotics funding", "url": "https://news.example/robots"},
                {"title": "Cloud data center expansion", "url": "https://news.example/cloud"},
            ],
        }

        candidates = jobs._batch_candidates(discovery)

        self.assertEqual(len(candidates), 3)
        self.assertEqual(
            [item["topic"] for item in candidates],
            ["AI chip launch", "Robotics funding", "Cloud data center expansion"],
        )

    @patch.object(jobs, "check_cancelled")
    @patch.object(jobs, "auto_pipeline_job")
    @patch.object(jobs.editorial, "discover_trending_topics")
    @patch.object(jobs.store, "set_stage")
    @patch.object(jobs.store, "save_project")
    @patch.object(jobs.store, "create_project")
    @patch.object(jobs.store, "update_project")
    @patch.object(jobs.store, "load_project")
    def test_default_package_runs_three_shorts_then_long_roundup(
        self, load, _update, create, _save, _stage, discover, run_video, _cancel
    ):
        root = {
            "id": "p_root",
            "topic": "latest AI news",
            "search_request": "latest AI news",
            "tone": "authoritative",
            "target_duration": 360,
            "instructions": "",
            "sources_input": [],
            "qa": {"status": "pass"},
        }
        stories = [
            {"topic": f"AI story {index}", "url": f"https://news.example/{index}"}
            for index in range(3)
        ]
        load.side_effect = [root, root, root]
        create.side_effect = [
            {"id": f"p_short{index}", "topic": story["topic"]}
            for index, story in enumerate(stories, 1)
        ]
        discover.return_value = {"focus": "AI", "candidates": stories, "sources": []}

        result = jobs.batch_pipeline_job("p_root")

        self.assertEqual(result["shorts"], ["p_short1", "p_short2", "p_short3"])
        self.assertEqual(result["long"], "p_root")
        self.assertEqual(
            [call.args[0] for call in run_video.call_args_list],
            ["p_short1", "p_short2", "p_short3", "p_root"],
        )
        self.assertTrue(all(call.kwargs["fmt"] == "short" for call in create.call_args_list))
        self.assertTrue(all(call.kwargs["target_duration"] == 50 for call in create.call_args_list))

    @patch.object(server, "project_view", side_effect=lambda project: project)
    @patch.object(server.store, "create_project", return_value={"id": "p_default", "format": "long"})
    def test_default_pack_creates_long_form_container(self, create, _project_view):
        result = server.create_project(
            {"topic": "latest AI news", "request_mode": "search", "video_pack": "default"}
        )

        self.assertEqual(result["project"]["id"], "p_default")
        self.assertEqual(create.call_args.kwargs["fmt"], "long")
        self.assertEqual(create.call_args.kwargs["target_duration"], 360)
        self.assertEqual(create.call_args.kwargs["video_pack"], "default")

    @patch.object(server.store, "update_project")
    @patch.object(server.jobs, "request_stop", return_value=["j_active"])
    @patch.object(server, "_project_or_404")
    def test_stop_from_batch_child_targets_the_batch_root(self, load_project, request_stop, _update):
        load_project.side_effect = [
            {"id": "p_short", "batch_root_id": "p_root"},
            {"id": "p_root", "batch_projects": ["p_short", "p_root"]},
        ]

        result = server.post_stop_project("p_short")

        self.assertEqual(result["batch_root_id"], "p_root")
        request_stop.assert_called_once_with({"p_short", "p_root"})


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

        self.assertEqual(queries[0], "Orion Phone X phone camera closeup")
        self.assertEqual(queries[1], "phone camera closeup")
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
    def test_lower_third_uses_only_a_named_entity_in_scene_context(self):
        project = {
            "research": {
                "entities": [
                    {"name": "Orion Phone X", "type": "product"},
                    {"name": "Northstar Robotics", "type": "company"},
                ]
            }
        }
        scene = {
            "narration": "The Orion Phone X introduces a new camera system.",
            "visual_description": "Close-up of the Orion Phone X camera.",
        }

        lower_third = render_engine._editorial_lower_third(project, scene)

        self.assertEqual(lower_third, {"label": "product", "title": "Orion Phone X"})
        self.assertIsNone(render_engine._editorial_lower_third(project, {"narration": "A generic robot arm."}))

    def test_lower_third_renders_as_an_animated_card(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "scene.ass"
            captions.build_scene_ass(
                {
                    "scene_id": "s1",
                    "narration": "Orion Phone X changes the market.",
                    "caption": "A new camera system",
                    "editorial_lower_third": {"label": "product", "title": "Orion Phone X"},
                },
                [],
                path=path,
                width=1080,
                height=1920,
                duration=6,
                portrait=True,
            )
            text = path.read_text(encoding="utf-8")

        self.assertIn("Style: LowerThird", text)
        self.assertIn("PRODUCT", text)
        self.assertIn("Orion Phone X", text)
        self.assertIn("\\move(", text)

    def test_export_writes_a_separate_creative_quality_report(self):
        with tempfile.TemporaryDirectory() as directory:
            project_dir = Path(directory)
            final_video = project_dir / "render" / "final.mp4"
            final_video.parent.mkdir()
            final_video.write_bytes(b"synthetic-video")
            project = {
                "id": "test-project",
                "topic": "Test topic",
                "render": {
                    "path": "render/final.mp4",
                    "width": 1080,
                    "height": 1920,
                    "fps": 30,
                    "duration": 12,
                },
                "qa": {
                    "status": "warn",
                    "score": 92,
                    "creative_report": {"status": "warn", "checks": [{"id": "pacing", "status": "warn"}]},
                },
                "script": {"title": "Test report export"},
                "scenes": [],
                "research": {"sources": []},
            }

            def update_project(_project_id, mutate):
                mutate(project)
                return project

            with (
                patch.object(jobs.store, "load_project", return_value=project),
                patch.object(jobs.store, "project_file", return_value=final_video),
                patch.object(jobs.store, "project_dir", return_value=project_dir),
                patch.object(jobs.store, "relative_path", side_effect=lambda path: str(path)),
                patch.object(jobs.store, "log"),
                patch.object(jobs.store, "update_project", side_effect=update_project),
            ):
                exported = jobs.export_job("test-project")

            report_path = project_dir / "exports" / "creative_quality.json"
            metadata = json.loads((project_dir / "exports" / "metadata.json").read_text(encoding="utf-8"))
            report = json.loads(report_path.read_text(encoding="utf-8"))

        self.assertEqual(exported["creative_quality_url"], "/api/projects/test-project/exports/creative_quality.json")
        self.assertEqual(metadata["creative_quality"], report)
        self.assertEqual(report["checks"][0]["id"], "pacing")

    def test_caption_region_metrics_detect_bright_backgrounds(self):
        frame = Image.new("RGB", (320, 180), (12, 16, 24))
        draw = ImageDraw.Draw(frame)
        draw.rectangle((38, 118, 282, 132), fill=(245, 245, 245))

        stats = qa._caption_region_stats(frame, 0.70)

        self.assertGreaterEqual(stats["p90_luma"], 190)
        self.assertGreaterEqual(stats["bright_ratio"], 0.18)

    def test_color_region_metrics_measure_exposure_and_color_cast(self):
        neutral = qa._color_region_stats(Image.new("RGB", (320, 180), (100, 100, 100)))
        warm = qa._color_region_stats(Image.new("RGB", (320, 180), (180, 90, 60)))

        self.assertAlmostEqual(neutral["red_blue_bias"], 0)
        self.assertGreater(warm["luma"], neutral["luma"] + 6)
        self.assertGreater(warm["red_blue_bias"], 100)

    def test_creative_report_flags_sharp_adjacent_color_changes(self):
        with tempfile.TemporaryDirectory() as directory:
            project_dir = Path(directory)
            part_paths = [project_dir / "s1.mp4", project_dir / "s2.mp4"]
            for path in part_paths:
                path.write_bytes(b"scene-part")
            project = {
                "id": "test-project",
                "format": "reel",
                "scenes": [
                    {"scene_id": "s1", "render": {"part": "s1.mp4", "duration": 8}},
                    {"scene_id": "s2", "render": {"part": "s2.mp4", "duration": 8}},
                ],
            }
            with (
                patch.object(qa.store, "project_dir", return_value=project_dir),
                patch.object(qa.store, "project_file", side_effect=lambda _project_id, name: project_dir / name),
                patch.object(
                    qa,
                    "_sample_color_region",
                    side_effect=[
                        ({"luma": 40, "red_blue_bias": 0}, ""),
                        ({"luma": 90, "red_blue_bias": 30}, ""),
                    ],
                ),
            ):
                report = qa._creative_report(project, project_dir / "missing.mp4")

        color = next(check for check in report["checks"] if check["id"] == "color_continuity")
        self.assertEqual(color["status"], "warn")
        self.assertEqual(color["issues"][0]["scene_id"], "s2")

    def test_motion_uses_a_restrained_zoom_range(self):
        zoom_in, _, _ = render_engine._motion_expr("slow_push", 180, True)
        zoom_out, _, _ = render_engine._motion_expr("slow_pull", 180, False)

        self.assertIn("1.02", zoom_in)
        self.assertIn("1.08", zoom_in)
        self.assertIn("1.08", zoom_out)
        self.assertIn("1.02", zoom_out)

    def test_chart_stats_are_animated_and_anchored_to_spoken_label(self):
        scene = {
            "scene_id": "s1",
            "narration": "Orion revenue reached twelve billion dollars.",
            "caption": "Revenue climbs",
            "chapter": "THE NUMBERS",
            "visual_type": "chart",
            "source_refs": ["S1"],
            "chart_data": [{"label": "Revenue", "value": "$12B"}],
        }
        words = [
            {"word": "Orion", "start": 0.1, "end": 0.4},
            {"word": "revenue", "start": 0.5, "end": 0.9},
            {"word": "reached", "start": 1.0, "end": 1.3},
            {"word": "twelve", "start": 1.4, "end": 1.8},
            {"word": "billion", "start": 1.9, "end": 2.2},
            {"word": "dollars.", "start": 2.3, "end": 2.7},
        ]
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "scene.ass"
            captions.build_scene_ass(
                scene,
                words,
                path=path,
                width=1080,
                height=1920,
                duration=3.12,
                portrait=True,
            )
            text = path.read_text(encoding="utf-8")

        self.assertIn("Style: Stat", text)
        self.assertIn("Revenue", text)
        self.assertIn("$12B", text)
        self.assertIn("0:00:00.38,0:00:02.80,Stat", text)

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

    def test_creative_report_flags_explicit_core_subject_mismatch(self):
        with tempfile.TemporaryDirectory() as directory:
            project = {
                "id": "test-project",
                "format": "reel",
                "scenes": [
                    {
                        "scene_id": "s1",
                        "visual_type": "stock_video",
                        "visual": {
                            "selected": {
                                "asset_id": "unrelated-video",
                                "kind": "video",
                                "score": {"total": 82, "subject_match": False},
                            }
                        },
                    }
                ],
            }
            with patch.object(qa.store, "project_dir", return_value=Path(directory)):
                report = qa._creative_report(project, Path(directory) / "missing.mp4")

        relevance = next(check for check in report["checks"] if check["id"] == "visual_relevance")
        self.assertEqual(relevance["status"], "warn")
        self.assertEqual(relevance["issues"][0]["code"], "creative_subject_mismatch")
        self.assertEqual(relevance["issues"][0]["scene_id"], "s1")

    def test_creative_report_detects_repetition_across_non_adjacent_scenes(self):
        with tempfile.TemporaryDirectory() as directory:
            project = {
                "id": "test-project",
                "format": "reel",
                "scenes": [
                    {
                        "scene_id": "s1",
                        "visual": {"selected": {"asset_id": "factory-1", "title": "Semiconductor wafer factory production line machines"}},
                    },
                    {
                        "scene_id": "s2",
                        "visual": {"selected": {"asset_id": "city-1", "title": "Downtown city traffic intersection at night"}},
                    },
                    {
                        "scene_id": "s3",
                        "visual": {"selected": {"asset_id": "factory-2", "title": "Semiconductor wafer factory production line equipment"}},
                    },
                ],
            }
            with patch.object(qa.store, "project_dir", return_value=Path(directory)):
                report = qa._creative_report(project, Path(directory) / "missing.mp4")

        diversity = next(check for check in report["checks"] if check["id"] == "visual_diversity")
        self.assertEqual(diversity["status"], "warn")
        self.assertEqual(diversity["issues"][0]["scene_id"], "s3")
        self.assertIn("earlier scene s1", diversity["issues"][0]["message"])

    def test_creative_report_flags_scenes_longer_than_twelve_seconds(self):
        with tempfile.TemporaryDirectory() as directory:
            project = {
                "id": "test-project",
                "format": "reel",
                "scenes": [
                    {"scene_id": "s1", "render": {"duration": 12.1}},
                    {"scene_id": "s2", "render": {"duration": 12.0}},
                ],
            }
            with patch.object(qa.store, "project_dir", return_value=Path(directory)):
                report = qa._creative_report(project, Path(directory) / "missing.mp4")

        pacing = next(check for check in report["checks"] if check["id"] == "pacing")
        self.assertEqual(pacing["status"], "warn")
        self.assertEqual([issue["scene_id"] for issue in pacing["issues"]], ["s1"])

    def test_creative_report_flags_long_mid_sentence_pauses_only(self):
        with tempfile.TemporaryDirectory() as directory:
            project = {
                "id": "test-project",
                "format": "reel",
                "scenes": [
                    {
                        "scene_id": "s1",
                        "voice": {
                            "words": [
                                {"word": "The", "start": 0.0, "end": 0.2},
                                {"word": "system", "start": 2.4, "end": 2.8},
                                {"word": "works.", "start": 4.0, "end": 4.4},
                                {"word": "today", "start": 6.5, "end": 6.9},
                            ]
                        },
                    }
                ],
            }
            with patch.object(qa.store, "project_dir", return_value=Path(directory)):
                report = qa._creative_report(project, Path(directory) / "missing.mp4")

        rhythm = next(check for check in report["checks"] if check["id"] == "narration_rhythm")
        self.assertEqual(rhythm["status"], "warn")
        self.assertEqual(len(rhythm["issues"]), 1)
        self.assertIn("between 'The' and 'system'", rhythm["issues"][0]["message"])


class QualitySprintTests(unittest.TestCase):
    def test_generated_graphics_support_landscape_and_animated_sequences(self):
        from studio import graphics

        scene = {
            "scene_id": "s1",
            "caption": "2nm Node Ramp",
            "keywords": ["TSMC", "EUV", "Wafer", "Yield"],
            "location": "Hsinchu, Taiwan",
            "chart_data": [
                {"label": "2025", "value": "42%"},
                {"label": "2026", "value": "78%"},
            ],
        }
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            chart_frames = graphics.make_chart_frames(scene, root / "chart", width=1920, height=1080, fps=30, duration=0.2)
            map_frames = graphics.make_map_frames(scene, root / "map", width=1080, height=1920, fps=30, duration=0.2)
            diag_frames = graphics.make_diagram_frames(scene, root / "diag", width=1080, height=1920, fps=30, duration=0.2)
            chapter_frames = graphics.make_chapter_frames(root / "ch", "Supply Chain", chapter_index=2, width=1920, height=1080, fps=30, duration=0.2)
            callout_path = graphics.make_callout_graphic(scene, root / "callout.png", width=1080, height=1920, label="Chip Node", title="2nm GAA")
            self.assertGreaterEqual(len(chart_frames), 2)
            self.assertGreaterEqual(len(map_frames), 2)
            self.assertGreaterEqual(len(diag_frames), 2)
            self.assertGreaterEqual(len(chapter_frames), 2)
            with Image.open(chart_frames[0]) as img:
                self.assertEqual(img.size, (1920, 1080))
            with Image.open(callout_path) as img:
                self.assertEqual(img.size, (1080, 1920))

    def test_transition_plan_rotates_and_uses_fadeblack_for_chapters(self):
        parts = [
            {"kind": "intro"},
            {"kind": "scene", "transition": "fade"},
            {"kind": "scene", "transition": "fade"},
            {"kind": "scene", "transition": "fade"},
            {"kind": "chapter", "transition": "fadeblack"},
            {"kind": "scene", "transition": "fade"},
        ]
        plan = render_engine.transition_plan(parts, "fade")
        self.assertEqual(len(plan), 5)
        self.assertEqual(plan[2]["type"], "slide")
        self.assertEqual(plan[3]["type"], "fadeblack")

    def test_visual_chain_includes_eased_motion_color_balance_and_unsharp(self):
        zoom, x_expr, y_expr = render_engine._motion_expr("slow_push", 120, True)
        self.assertIn("cos(", zoom)
        chain = render_engine._visual_chain(0, "bg", 1080, 1920, 120, "pan_right")
        self.assertIn("colorbalance=", chain)
        self.assertIn("unsharp=", chain)
        self.assertTrue(x_expr and y_expr)

    def test_audio_bed_generates_48khz_music_and_sfx(self):
        import wave
        import audio_bed

        with tempfile.TemporaryDirectory() as directory:
            music = Path(directory) / "music.wav"
            sfx = Path(directory) / "sfx.wav"
            audio_bed.build_music(music, 1.0)
            audio_bed.build_sfx(sfx, 2.0, [0.5, 1.2], chapter_times=[0.8], chart_times=[1.5])
            with wave.open(str(music), "rb") as w:
                self.assertEqual(w.getframerate(), 48000)
            with wave.open(str(sfx), "rb") as w:
                self.assertEqual(w.getframerate(), 48000)

    def test_voice_prepare_tts_text_expands_units_and_symbols(self):
        import voice

        spoken = voice.prepare_tts_text("A 2nm chip at 5.4GHz uses 45TDP and cuts power by 30% — ₹12000.")
        self.assertIn("2 nanometer", spoken)
        self.assertIn("5.4 gigahertz", spoken)
        self.assertIn("45 watts TDP", spoken)
        self.assertIn("30 percent", spoken)
        self.assertIn("rupees", spoken)

    def test_build_queries_includes_location_entities(self):
        project = {
            "research": {
                "entities": [
                    {"name": "Taiwan", "type": "location"},
                    {"name": "TSMC", "type": "company"},
                ]
            }
        }
        scene = {
            "primary_search_query": "semiconductor fab exterior",
            "alternative_search_queries": ["silicon wafer cleanroom", "chip factory aerial"],
            "location": "Hsinchu, Taiwan",
            "narration": "TSMC operates major fabs in Taiwan.",
        }
        queries = visuals.build_queries(scene, project)
        self.assertEqual(queries[0], "TSMC semiconductor fab exterior")
        self.assertTrue(any("Taiwan" in q for q in queries))

    def test_creative_report_checks_transition_variety_and_attribution(self):
        with tempfile.TemporaryDirectory() as directory:
            project = {
                "id": "test-project",
                "format": "long",
                "timeline": {
                    "transitions": [
                        {"type": "fade", "duration": 0.28},
                        {"type": "fade", "duration": 0.28},
                    ]
                },
                "scenes": [
                    {
                        "scene_id": "s1",
                        "visual": {"selected": {"asset_id": "a1", "kind": "video", "attribution": {}}},
                    }
                ],
            }
            with patch.object(qa.store, "project_dir", return_value=Path(directory)):
                report = qa._creative_report(project, Path(directory) / "missing.mp4")

        tr_check = next(c for c in report["checks"] if c["id"] == "transition_variety")
        attr_check = next(c for c in report["checks"] if c["id"] == "media_attribution")
        self.assertEqual(tr_check["status"], "warn")
        self.assertEqual(attr_check["status"], "warn")
        self.assertGreaterEqual(len(report["recommendations"]), 2)


if __name__ == "__main__":
    unittest.main()
