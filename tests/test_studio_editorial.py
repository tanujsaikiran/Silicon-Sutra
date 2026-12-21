import unittest
from unittest.mock import patch

from studio import editorial


class ScriptGenerationTests(unittest.TestCase):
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
            ],
        ) as generate, patch.object(editorial.store, "set_stage"), patch.object(
            editorial.store, "update_project"
        ) as update_project, patch.object(editorial.store, "log"):
            result = editorial.generate_script(project)

        self.assertEqual(result["title"], "A technology update")
        self.assertEqual(generate.call_count, 4)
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


if __name__ == "__main__":
    unittest.main()
