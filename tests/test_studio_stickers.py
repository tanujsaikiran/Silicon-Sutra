from io import BytesIO
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from pydantic import ValidationError
from PIL import Image

from fastapi import HTTPException

from studio import editorial, qa, render_engine, server, stickers


class StickerCatalogueTests(unittest.TestCase):
    def test_catalogue_covers_requested_subject_areas_and_mascot_poses(self):
        expected_categories = {
            "ai_ml",
            "hardware",
            "cloud_infrastructure",
            "cybersecurity",
            "robotics_automation",
            "consumer_technology",
            "business_finance",
            "mascot",
        }

        self.assertTrue(expected_categories.issubset({asset.category for asset in stickers.STICKERS.values()}))
        self.assertEqual(len([asset for asset in stickers.STICKERS.values() if asset.category == "mascot"]), 10)
        self.assertIn("gpu", stickers.STICKERS)
        self.assertIn("neural_network", stickers.STICKERS)
        self.assertIn("server_rack", stickers.STICKERS)
        self.assertIn("company_acquisition", stickers.STICKERS)

    def test_metadata_rejects_executable_or_unlisted_values_and_falls_back_to_relevant_asset(self):
        with self.assertRaises(ValidationError):
            stickers.VisualMetadata(
                scene_id="s1",
                narration="A GPU accelerates model inference.",
                narration_start=0,
                narration_end=3,
                sticker_id="arbitrary_javascript",
            )

        metadata = stickers.build_metadata(
            {
                "sticker_id": "unlisted_asset",
                "animation_type": "execute",
            },
            scene_id="s1",
            narration="A GPU accelerates model inference on the new chip.",
            context={"narration": "A GPU accelerates model inference on the new chip."},
        )

        self.assertEqual(metadata.sticker_id, "gpu")
        self.assertEqual(metadata.sticker_category, "hardware")
        self.assertEqual(metadata.animation_type, "glow_emphasis")

    def test_intentionally_empty_scene_stays_sticker_free(self):
        metadata = stickers.build_metadata(
            {
                "sticker_id": "none",
                "sticker_category": "none",
                "animation_type": "none",
            },
            scene_id="s2",
            narration="The company has not provided further comment.",
        )

        self.assertEqual(metadata.sticker_id, "none")
        self.assertFalse(stickers.visible_at(metadata, 0.5, 5))

    def test_script_validation_adds_controlled_topic_metadata_and_absolute_timing(self):
        scene = {
            "scene_id": "s1",
            "narration": "The GPU processes parallel workloads inside an AI server.",
            "visual_description": "A graphics processor installed in a server.",
            "primary_search_query": "GPU server hardware",
            "alternative_search_queries": ["computer processor", "data centre servers"],
            "visual_type": "stock_video",
            "keywords": ["GPU", "server"],
            "camera_motion": "slow_push",
            "transition": "fade",
            "caption": "GPU processing",
            "emphasis_words": [],
            "factual_visual_requirements": "Use genuine contextual footage.",
            "source_refs": [],
        }

        validated = editorial.validate_scene(scene, {"sources": []}, 0)
        editorial._apply_estimates([validated])
        metadata = validated["visual_metadata"]

        self.assertEqual(metadata["scene_id"], "s1")
        self.assertEqual(metadata["narration"], validated["narration"])
        self.assertEqual(metadata["sticker_id"], "gpu")
        self.assertEqual(metadata["narration_start"], validated["start_time"])
        self.assertEqual(metadata["narration_end"], validated["end_time"])
        self.assertLessEqual(metadata["exit_time"], validated["end_time"] - validated["start_time"])

    def test_sticker_animation_frames_are_transparent_and_change_over_time(self):
        first = stickers.render_sticker_frame("smartphone", "slide_in", 0, 900, 192, "")
        later = stickers.render_sticker_frame("smartphone", "slide_in", 700, 900, 192, "")

        self.assertEqual(first.mode, "RGBA")
        self.assertLess(first.getchannel("A").getextrema()[0], 255)
        self.assertNotEqual(first.tobytes(), later.tobytes())

    def test_position_expressions_adapt_to_both_canvas_orientations(self):
        portrait = stickers.position_expressions("upper_right", landscape=False)
        landscape = stickers.position_expressions("upper_right", landscape=True)

        self.assertEqual(portrait[0], landscape[0])
        self.assertNotEqual(portrait[1], landscape[1])

    def test_ffmpeg_sticker_frame_cache_is_transparent_and_reused(self):
        metadata = stickers.VisualMetadata(
            scene_id="s1",
            narration="A GPU processes the data.",
            narration_start=0,
            narration_end=1,
            sticker_id="gpu",
            sticker_category="hardware",
            animation_type="pulse",
            entrance_time=0.1,
            exit_time=0.6,
        )
        with tempfile.TemporaryDirectory() as directory, patch.object(
            render_engine.config, "MEDIA", Path(directory)
        ):
            pattern, cache_key = render_engine._ensure_sticker_frames(
                metadata,
                width=1080,
                height=1920,
                fps=12,
                duration=1,
            )
            frame_paths = sorted((Path(directory) / "sticker-cache" / cache_key).glob("f*.png"))
            first_mtime = frame_paths[0].stat().st_mtime_ns
            second_pattern, second_key = render_engine._ensure_sticker_frames(
                metadata,
                width=1080,
                height=1920,
                fps=12,
                duration=1,
            )

            with Image.open(frame_paths[2]) as frame:
                self.assertEqual(frame.mode, "RGBA")
                self.assertLess(frame.getchannel("A").getextrema()[0], 255)
            self.assertEqual(pattern, second_pattern)
            self.assertEqual(cache_key, second_key)
            self.assertEqual(len(frame_paths), 9)
            self.assertEqual(frame_paths[0].stat().st_mtime_ns, first_mtime)

    def test_preview_endpoint_serves_controlled_animated_gif(self):
        response = server.get_sticker_preview(
            "gpu",
            animation_type="glow_emphasis",
            sequence_id="ai_training",
        )
        preview = Image.open(BytesIO(response.body))

        self.assertEqual(response.media_type, "image/gif")
        self.assertGreater(preview.n_frames, 1)

        with self.assertRaises(HTTPException) as raised:
            server.get_sticker_preview("gpu", animation_type="run_code")
        self.assertEqual(raised.exception.status_code, 400)

    @patch.object(server, "patch_scene", return_value={"scene": {}})
    @patch.object(server, "_project_or_404")
    def test_regenerate_illustration_chooses_another_relevant_catalogue_asset(self, load, patch_scene):
        load.return_value = {
            "id": "p_test",
            "topic": "Graphics hardware",
            "scenes": [
                {
                    "scene_id": "s1",
                    "narration": "The GPU and graphics card render graphics workloads.",
                    "visual_description": "A graphics card rendering a compute workload.",
                    "keywords": ["GPU", "graphics card"],
                    "visual_metadata": {"sticker_id": "gpu"},
                }
            ],
        }

        server.post_sticker_regenerate("p_test", "s1")

        metadata = patch_scene.call_args.args[2]["visual_metadata"]
        self.assertEqual(metadata["sticker_id"], "graphics_card")
        self.assertTrue(metadata["enabled"])

    def test_quality_gate_skips_scenes_that_intentionally_have_no_sticker(self):
        project = {
            "id": "p_no_sticker",
            "format": "reel",
            "scenes": [
                {
                    "scene_id": "s1",
                    "narration": "The company has not provided further comment.",
                    "visual_metadata": {"sticker_id": "none", "enabled": True},
                }
            ],
        }
        with tempfile.TemporaryDirectory() as directory, patch.object(
            qa.store, "project_dir", return_value=Path(directory)
        ), patch.object(qa.store, "load_settings", return_value={}), patch.object(
            qa.store, "project_file", return_value=None
        ), patch.object(qa.store, "resolve_asset_path", return_value=None):
            report = qa.evaluate(project)

        sticker_checks = [
            check for check in report["checks"] if check["id"].startswith("sticker_")
        ]
        self.assertTrue(sticker_checks)
        self.assertTrue(all(check["status"] == "skip" for check in sticker_checks))
        self.assertFalse(any(issue["check"].startswith("sticker_") for issue in report["issues"]))

    def test_quality_gate_flags_unknown_catalogue_asset(self):
        project = {
            "id": "p_bad_sticker",
            "format": "reel",
            "scenes": [
                {
                    "scene_id": "s1",
                    "narration": "A GPU processes the data.",
                    "visual_metadata": {
                        "sticker_id": "unknown_asset",
                        "sticker_category": "hardware",
                        "enabled": True,
                    },
                }
            ],
        }
        with tempfile.TemporaryDirectory() as directory, patch.object(
            qa.store, "project_dir", return_value=Path(directory)
        ), patch.object(qa.store, "load_settings", return_value={}), patch.object(
            qa.store, "project_file", return_value=None
        ), patch.object(qa.store, "resolve_asset_path", return_value=None):
            report = qa.evaluate(project)

        asset_check = next(check for check in report["checks"] if check["id"] == "sticker_assets")
        self.assertEqual(asset_check["status"], "fail")
        self.assertEqual(asset_check["issues"][0]["code"], "sticker_asset_missing")


if __name__ == "__main__":
    unittest.main()
