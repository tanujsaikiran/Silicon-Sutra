import unittest
from unittest.mock import patch

from studio import editorial


class ScriptGenerationTests(unittest.TestCase):
    def test_batch_short_prompt_targets_under_one_minute(self):
        prompt = editorial._script_prompt(
            {
                "id": "test-short",
                "topic": "A technology update",
                "format": "short",
                "target_duration": 50,
                "batch_root_id": "test-package",
            },
            {},
        )

        self.assertIn("TARGET: 50 seconds", prompt)
        self.assertIn("120 to 140 spoken words", prompt)
        self.assertIn("one clear central question or takeaway", prompt)
        self.assertIn("compare the same capability or evidence", prompt)

    def test_coherence_review_flags_unrelated_comparison_claims(self):
        project = {
            "id": "test-project",
            "topic": "Claude versus ChatGPT",
        }
        scenes = [
            {"scene_id": "s1", "narration": "Can a new price tier save both models from a safety incident?"},
            {"scene_id": "s2", "narration": "The companies also announced unrelated biology programs."},
        ]
        with patch.object(
            editorial.gemini,
            "generate_json",
            return_value={
                "status": "revise",
                "issues": ["s1: the price tier is not connected to the safety incident."],
            },
        ) as generate:
            issues = editorial._review_script_coherence(
                project, {"key_facts": []}, scenes
            )

        self.assertEqual(
            issues,
            ["s1: the price tier is not connected to the safety incident."],
        )
        self.assertIn("Claude versus ChatGPT", generate.call_args.args[0])
        self.assertIn("one meaningful", generate.call_args.args[0])

    def test_chart_data_requires_a_valid_source_reference(self):
        raw = {
            "narration": "Revenue rose from ten billion to twelve billion dollars.",
            "primary_search_query": "revenue growth chart",
            "alternative_search_queries": ["company revenue history", "annual revenue chart"],
            "visual_type": "chart",
            "chart_data": [{"label": "Revenue", "value": "$12B"}],
        }

        without_source = editorial.validate_scene(raw, {"sources": []}, 0)
        with_source = editorial.validate_scene(
            {**raw, "source_refs": ["S1"]},
            {"sources": [{"id": "S1"}]},
            0,
        )

        self.assertEqual(without_source["chart_data"], [])
        self.assertEqual(with_source["chart_data"], [{"label": "Revenue", "value": "$12B"}])

    @staticmethod
    def _response(words_per_scene):
        narration = " ".join(f"word{index}" for index in range(words_per_scene))
        return {
            "title": "A technology update",
            "hook": "A new development is taking shape.",
            "description": "A concise explainer.",
            "tags": ["technology"],
            "scenes": [
                {
                    "scene_id": f"s{index}",
                    "narration": narration,
                    "visual_description": "A close view of a technology workspace.",
                    "primary_search_query": "technology workspace",
                    "alternative_search_queries": [
                        "computer desk",
                        "engineer working",
                    ],
                    "visual_type": "stock_video",
                    "keywords": ["technology", "workspace"],
                    "camera_motion": "slow_push",
                    "transition": "fade",
                    "caption": "A technology update",
                    "emphasis_words": [],
                    "factual_visual_requirements": "Use genuine contextual footage.",
                    "source_refs": [],
                }
                for index in range(1, 7)
            ],
        }

    @staticmethod
    def _expanded_response():
        narration = " ".join(f"expanded{index}" for index in range(20))
        return {
            "scenes": [
                {"scene_id": f"s{index}", "narration": narration}
                for index in range(1, 7)
            ]
        }

    def test_script_generation_retries_short_output_with_word_count_target(self):
        project = {
            "id": "test-project",
            "topic": "A technology update",
            "format": "reel",
            "research": {"sources": []},
        }
        with patch.object(
            editorial.gemini,
            "generate_json",
            side_effect=[
                self._response(17),
                self._response(18),
                self._response(18),
                self._expanded_response(),
                {"status": "pass", "issues": []},
            ],
        ) as generate, patch.object(editorial.store, "set_stage"), patch.object(
            editorial.store, "update_project"
        ) as update_project, patch.object(editorial.store, "log"):
            result = editorial.generate_script(project)

        self.assertEqual(result["title"], "A technology update")
        self.assertEqual(generate.call_count, 5)
        retry_prompt = generate.call_args_list[1].args[0]
        self.assertIn("target 145-165 spoken words", retry_prompt)
        self.assertIn("expected 115-195 spoken words, got 102", retry_prompt)
        self.assertEqual(
            generate.call_args_list[3].kwargs["cache_scope"], "script-expand"
        )
        self.assertEqual(update_project.call_args.args[0], "test-project")
        persisted = dict(project)
        update_project.call_args.args[1](persisted)
        self.assertEqual(len(persisted["scenes"]), 6)

    def test_script_generation_retries_when_coherence_review_fails(self):
        project = {
            "id": "test-project",
            "topic": "Claude versus ChatGPT",
            "format": "reel",
            "research": {"sources": []},
        }
        with patch.object(
            editorial.gemini,
            "generate_json",
            side_effect=[self._response(20), self._response(20)],
        ) as generate, patch.object(
            editorial,
            "_review_script_coherence",
            side_effect=[
                ["s1: the hook connects pricing to an unrelated safety incident."],
                [],
            ],
        ), patch.object(editorial.store, "set_stage"), patch.object(
            editorial.store, "update_project"
        ), patch.object(editorial.store, "log"):
            result = editorial.generate_script(project)

        self.assertEqual(result["title"], "A technology update")
        self.assertEqual(generate.call_count, 2)
        self.assertIn("editorial coherence review failed", generate.call_args.args[0])
        self.assertIn("one clear throughline", generate.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
