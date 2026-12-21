import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import main
import news
import render
import scriptgen


class NewsTests(unittest.TestCase):
    def test_clean_removes_html_and_decodes_entities(self):
        self.assertEqual(news._clean("<p>Tech&nbsp;&amp; AI</p>"), "Tech & AI")

    def test_interleave_preserves_source_spread_and_limit(self):
        first = [{"source": "A", "title": str(index)} for index in range(2)]
        second = [{"source": "B", "title": str(index)} for index in range(2)]
        stories = news._interleave({"A": first, "B": second}, 3)
        self.assertEqual([story["source"] for story in stories], ["A", "B", "A"])


class ScriptTests(unittest.TestCase):
    def test_make_shorts_rejects_invalid_source_reference(self):
        response = {
            "shorts": [
                {
                    "source_index": 9,
                    "title": "Short",
                    "scenes": [
                        {
                            "narration": "A hook",
                            "keyword": "phone screen",
                            "headline": "A new change",
                            "context": "A quick explanation",
                            "chapter": "HOOK",
                            "callout": None,
                            "source_index": 0,
                        }
                    ],
                }
            ]
            * scriptgen.NUM_SHORTS
        }
        with patch.object(scriptgen, "gemini_json", return_value=response):
            with self.assertRaisesRegex(ValueError, "valid source_index"):
                scriptgen.make_shorts(
                    [{"source": "Test", "title": "Story", "summary": "Summary"}]
                )

    def test_make_shorts_rejects_invalid_scene_source_reference(self):
        response = {
            "shorts": [
                {
                    "source_index": index,
                    "title": "Short",
                    "scenes": [
                        {
                            "narration": "A hook",
                            "keyword": "phone screen",
                            "headline": "A new change",
                            "context": "A quick explanation",
                            "chapter": "HOOK",
                            "callout": None,
                            "source_index": 9 if index == 0 else index,
                        }
                    ],
                }
                for index in range(scriptgen.NUM_SHORTS)
            ]
        }
        stories = [
            {"source": "Test", "title": f"Story {index}", "summary": "Summary"}
            for index in range(scriptgen.NUM_SHORTS)
        ]
        with patch.object(scriptgen, "gemini_json", return_value=response):
            with self.assertRaisesRegex(ValueError, "valid source_index or null"):
                scriptgen.make_shorts(stories)


    def test_reference_voice_is_always_the_personal_recording(self):
        import voice

        with tempfile.TemporaryDirectory() as directory:
            voices_dir = Path(directory)
            (voices_dir / "Myyownvoice.mp3").touch()
            with patch.object(voice, "VOICES_DIR", voices_dir), patch.object(
                voice, "_run"
            ) as run:
                references = voice.ensure_reference_voices()

        self.assertEqual(references, [voices_dir / "ref_Myyownvoice_clean.wav"])
        self.assertEqual(
            run.call_args.args[0][run.call_args.args[0].index("-i") + 1],
            str(voices_dir / "Myyownvoice.mp3"),
        )

    def test_neural_voice_mode_is_rejected(self):
        import voice

        with self.assertRaisesRegex(voice.VoiceError, "Unknown VOICE_MODE"):
            voice.synth_scene("A test line", Path("test.wav"), mode="edge")


    def test_load_videos_rejects_missing_script(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(main, "OUT", Path(directory)):
                with self.assertRaises(FileNotFoundError):
                    main.load_videos()

    def test_response_json_accepts_fenced_json(self):
        self.assertEqual(scriptgen._response_json('```json\n{"ok": true}\n```'), {"ok": True})

    def test_response_json_rejects_non_object_with_received_type(self):
        with self.assertRaisesRegex(ValueError, "received array"):
            scriptgen._response_json('[]')

    def test_gemini_retry_corrects_non_object_json_response(self):
        first_response = Mock()
        first_response.json.return_value = {
            "candidates": [{"content": {"parts": [{"text": "[]"}]}}]
        }
        second_response = Mock()
        second_response.json.return_value = {
            "candidates": [{"content": {"parts": [{"text": '{"ok": true}'}]}}]
        }

        with patch.object(scriptgen, "GEMINI_API_KEY", "test-key"), \
            patch.object(
                scriptgen.requests,
                "post",
                side_effect=[first_response, second_response],
            ) as post, \
            patch.object(scriptgen.time, "sleep"):
            result = scriptgen.gemini_json(
                "Return a JSON object.",
                retries=2,
                response_schema={"type": "OBJECT", "required": ["shorts"]},
            )

        self.assertEqual(result, {"ok": True})
        self.assertEqual(
            post.call_args.kwargs["json"]["generationConfig"]["responseSchema"],
            {"type": "OBJECT", "required": ["shorts"]},
        )
        prompts = [
            call.kwargs["json"]["contents"][0]["parts"][0]["text"]
            for call in post.call_args_list
        ]
        self.assertNotIn("Correction:", prompts[0])
        self.assertIn("top-level value was array", prompts[1])

    def test_shorts_response_schema_requires_exactly_three_shorts(self):
        shorts_schema = scriptgen.SHORTS_RESPONSE_SCHEMA["properties"]["shorts"]
        self.assertEqual(shorts_schema["minItems"], scriptgen.NUM_SHORTS)
        self.assertEqual(shorts_schema["maxItems"], scriptgen.NUM_SHORTS)
        self.assertIn("shorts", scriptgen.SHORTS_RESPONSE_SCHEMA["required"])
        self.assertEqual(
            shorts_schema["items"]["properties"]["scenes"]["type"], "ARRAY"
        )

    def test_make_shorts_retries_when_strict_word_count_is_too_low(self):
        def response(words_per_scene):
            return {
                "shorts": [
                    {
                        "source_index": index,
                        "title": f"Short {index}",
                        "scenes": [
                            {
                                "narration": " ".join(
                                    ["word"] * words_per_scene
                                ),
                                "keyword": "phone screen",
                                "headline": "A useful change",
                                "context": "A short clear explanation.",
                                "chapter": "HOOK",
                                "callout": None,
                                "source_index": index,
                            }
                            for _ in range(7)
                        ],
                    }
                    for index in range(scriptgen.NUM_SHORTS)
                ]
            }

        with patch.object(
            scriptgen, "gemini_json", side_effect=[response(15), response(20)]
        ) as generate:
            shorts = scriptgen.make_shorts(
                [
                    {"source": "Test", "title": f"Story {index}", "summary": "Summary"}
                    for index in range(scriptgen.NUM_SHORTS)
                ],
                strict=True,
            )

        self.assertEqual(len(shorts), scriptgen.NUM_SHORTS)
        self.assertEqual(generate.call_count, 2)
        self.assertIn("previous response failed validation", generate.call_args.args[0])
        self.assertIn("Short 0", generate.call_args.args[0])

    def test_make_long_retries_when_strict_word_count_is_too_low(self):
        def response(words_per_scene):
            return {
                "title": "Daily tech roundup",
                "source_indices": [0],
                "scenes": [
                    {
                        "narration": " ".join(["word"] * words_per_scene),
                        "keyword": "phone screen",
                        "headline": "A useful change",
                        "context": "A short clear explanation.",
                        "chapter": "WHY IT MATTERS",
                        "callout": None,
                        "source_index": 0,
                    }
                    for _ in range(26)
                ],
            }

        with patch.object(
            scriptgen, "gemini_json", side_effect=[response(15), response(35)]
        ) as generate:
            result = scriptgen.make_long(
                [{"source": "Test", "title": "Story", "summary": "Summary"}],
                [],
                strict=True,
            )

        self.assertEqual(len(result["scenes"]), 26)
        self.assertEqual(generate.call_count, 2)
        self.assertIn("previous response failed validation", generate.call_args.args[0])
        self.assertIn("Daily tech roundup", generate.call_args.args[0])

    def test_caption_has_requested_canvas_size(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "caption.png"
            render.make_caption("A clear test caption", 320, 480, True, path)
            from PIL import Image

            with Image.open(path) as image:
                self.assertEqual(image.size, (320, 480))

    def test_editorial_overlay_supports_portrait_and_landscape(self):
        from PIL import Image

        scene = {
            "headline": "A more useful tech update",
            "context": "The change affects how people use everyday devices.",
            "chapter": "WHY IT MATTERS",
            "callout": {"value": "2x", "label": "faster in the reported test"},
            "narration": "Here is what changed and why it matters to viewers.",
            "source_name": "Example News",
        }
        with tempfile.TemporaryDirectory() as directory:
            for name, size, portrait in (
                ("portrait.png", (1080, 1920), True),
                ("landscape.png", (1920, 1080), False),
            ):
                path = Path(directory) / name
                render.make_editorial_overlay(
                    "A Sample Tech Story", scene, *size, portrait, path
                )
                with Image.open(path) as image:
                    self.assertEqual(image.size, size)
                    self.assertEqual(image.mode, "RGBA")
                    self.assertGreater(image.getchannel("A").getbbox()[2], 0)

            legacy_path = Path(directory) / "legacy.png"
            render.make_editorial_overlay(
                "Legacy script title",
                {"narration": "This older scene has no editorial metadata."},
                1080,
                1920,
                True,
                legacy_path,
            )
            self.assertTrue(legacy_path.is_file())

    def test_video_size_reads_ffprobe_dimensions(self):
        with patch.object(render, "run", return_value="1920,1080\n"):
            self.assertEqual(render.video_size(Path("clip.mp4")), (1920, 1080))

    def test_scene_attribution_uses_the_referenced_story(self):
        video = {
            "scenes": [
                {"narration": "A reported change", "source_index": 1},
                {"narration": "A generic transition", "source_index": None},
            ]
        }
        stories = [
            {"source": "First Publisher", "link": "https://example.com/first"},
            {"source": "Second Publisher", "link": "https://example.com/second"},
        ]
        main.add_scene_attribution(video, stories)
        self.assertEqual(video["scenes"][0]["source_name"], "Second Publisher")
        self.assertEqual(
            video["scenes"][0]["source_url"], "https://example.com/second"
        )
        self.assertNotIn("source_name", video["scenes"][1])

    def test_search_results_are_cached(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(render, "CACHE", Path(directory)):
                fetch = Mock(return_value={"hits": []})
                first = render._cached_json("pixabay:technology", fetch)
                second = render._cached_json("pixabay:technology", fetch)
        self.assertEqual(first, second)
        fetch.assert_called_once_with()

    def test_local_clip_matches_keyword_and_is_not_reused(self):
        with tempfile.TemporaryDirectory() as directory:
            footage = Path(directory)
            generic_clip = footage / "generic.mp4"
            matching_clip = footage / "phone_screen.mp4"
            generic_clip.touch()
            matching_clip.touch()
            used = set()
            with patch.object(render, "FOOTAGE_DIR", footage):
                first = render._local("phone screen", True, used)
                second = render._local("phone screen", True, used)
        self.assertEqual(first, matching_clip)
        self.assertEqual(second, generic_clip)

    def test_pixabay_scorer_prefers_relevant_film_over_animation(self):
        animation_hit = {
            "id": 1,
            "type": "animation",
            "tags": "strawberry, shopping cart, cartoon",
            "duration": 10,
            "downloads": 50000,
            "likes": 900,
            "videos": {"small": {"url": "https://example.com/a.mp4", "width": 1920, "height": 1080}},
        }
        film_hit = {
            "id": 2,
            "type": "film",
            "tags": "laptop, typing, desk, workspace, technology",
            "duration": 14,
            "downloads": 12000,
            "likes": 300,
            "videos": {"small": {"url": "https://example.com/b.mp4", "width": 1920, "height": 1080}},
        }
        bad_score = render._score_pixabay_hit(animation_hit, "laptop typing", False)
        good_score = render._score_pixabay_hit(film_hit, "laptop typing", False)
        self.assertLess(bad_score, 0)
        self.assertGreater(good_score, 60)

    def test_caption_chunks_are_short_and_non_overlapping(self):
        import voice

        timings = voice._estimate_word_timings(
            "Apple just brought back the glowing logo on new laptops.".split(),
            4.0,
        )
        for prev, curr in zip(timings, timings[1:]):
            self.assertLessEqual(prev.end, curr.start + 1e-6)
        portrait_chunks = render._group_caption_chunks(timings, portrait=True)
        self.assertTrue(all(1 <= len(chunk) <= 3 for chunk in portrait_chunks))

    def test_pixabay_scorer_rejects_off_topic_matches(self):
        monkey_hit = {
            "id": 215013,
            "type": "film",
            "tags": "douc langur, monkey, primate, animal, wildlife, hand, turn",
            "duration": 10,
            "downloads": 5000,
            "likes": 100,
            "videos": {"small": {"url": "https://example.com/m.mp4", "width": 1080, "height": 1920}},
        }
        bridge_hit = {
            "id": 197712,
            "type": "film",
            "tags": "bridge, cable-stayed bridge, Belgrade, river, city, cable",
            "duration": 12,
            "downloads": 5000,
            "likes": 100,
            "videos": {"small": {"url": "https://example.com/b.mp4", "width": 1920, "height": 1080}},
        }
        coal_hit = {
            "id": 128310,
            "type": "film",
            "tags": "climate change, industry, power plant, smokestack, pollution, power",
            "duration": 15,
            "downloads": 5000,
            "likes": 100,
            "videos": {"small": {"url": "https://example.com/c.mp4", "width": 1920, "height": 1080}},
        }
        self.assertLess(render._score_pixabay_hit(monkey_hit, "hands turning dial", True), 0)
        self.assertLess(render._score_pixabay_hit(bridge_hit, "charging cable plugged", True), 0)
        self.assertLess(render._score_pixabay_hit(coal_hit, "portable power station", True), 0)

    def test_assemble_preserves_voice_across_all_scenes(self):
        import re
        import shutil
        import subprocess
        import audio_bed

        if not shutil.which("ffmpeg"):
            self.skipTest("ffmpeg not installed")
        with tempfile.TemporaryDirectory() as directory:
            tmp = Path(directory)
            parts = []
            durs = []
            for i in range(3):
                p = tmp / f"s{i}.mp4"
                dur = 4.0
                subprocess.check_call([
                    "ffmpeg", "-v", "error", "-y",
                    "-f", "lavfi", "-i", f"color=c=black:s=320x568:r=15:d={dur}",
                    "-f", "lavfi", "-i", f"sine=f={440 + i * 55}:d={dur}",
                    "-af", "volume=0.25,aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo",
                    "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-shortest", str(p),
                ])
                parts.append(p)
                durs.append(dur)
            total = sum(durs) - 0.24 * 2
            music = tmp / "music.wav"
            sfx = tmp / "sfx.wav"
            audio_bed.build_music(music, total)
            audio_bed.build_sfx(sfx, total, [3.76, 7.52])
            out = tmp / "final.mp4"
            render._assemble(parts, durs, out, "fade", 15, music, sfx, total)
            for start in (0, 4, 8):
                r = subprocess.run(
                    ["ffmpeg", "-hide_banner", "-ss", str(start), "-t", "3", "-i", str(out), "-af", "volumedetect", "-f", "null", "-"],
                    capture_output=True, text=True,
                )
                m = re.search(r"mean_volume:\s*([-\d.]+)\s*dB", r.stderr)
                self.assertIsNotNone(m, f"No mean_volume at t={start}s")
                self.assertGreater(float(m.group(1)), -24.0, f"Audio dropped out at t={start}s: {m.group(1)} dB")


if __name__ == "__main__":
    unittest.main()
