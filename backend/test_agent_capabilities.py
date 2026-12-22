import unittest

from backend.app.services.agent_capabilities import (
    capabilities_for_context, filter_agent_context, profile_capabilities, validate_capability_values,
)


class AgentCapabilityFilteringTests(unittest.TestCase):
    def test_missing_or_malformed_profile_grants_deny_all(self):
        self.assertEqual(profile_capabilities({}), set())
        self.assertEqual(profile_capabilities({"capabilities": "read_project"}), set())
        self.assertEqual(profile_capabilities({"capabilities": ["read_unknown"]}), set())

    def test_context_is_filtered_per_source_and_sensitive_character_fields(self):
        sources = [
            {"type": "project", "content": {"title": "作品"}},
            {"type": "chapter", "content": {"content": "正文"}},
            {"type": "entity", "content": {
                "kind": "角色", "name": "主角", "content": "人物说明",
                "character_profile": {"secret": "秘密"}, "relationships": [{"name": "同伴"}],
            }},
            {"type": "entity", "content": {"kind": "地点", "name": "旧站", "content": "世界设定"}},
            {"type": "character_domain", "content": {
                "knowledge_boundary": [{"title": "所知"}],
                "current_state": {"mental_state": "焦虑"},
                "relationships": [{"type": "同盟"}],
                "appearances_and_story_nodes": [{"summary": "进入旧站"}],
            }},
        ]
        filtered = filter_agent_context(sources, {"read_characters", "read_relationships"})
        self.assertEqual([item["type"] for item in filtered], ["entity", "character_domain"])
        self.assertEqual(filtered[0]["content"], {"kind": "角色", "name": "主角", "relationships": [{"name": "同伴"}]})
        self.assertEqual(filtered[1]["content"], {
            "knowledge_boundary": [{"title": "所知"}], "relationships": [{"type": "同盟"}],
        })

    def test_capability_dependencies_are_validated(self):
        self.assertEqual(
            validate_capability_values(["read_character_psychology", "read_characters"]),
            ["read_character_psychology", "read_characters"],
        )
        with self.assertRaises(ValueError):
            validate_capability_values(["read_character_psychology"])
        self.assertEqual(validate_capability_values(["read_story_graph"]), ["read_story_graph"])

    def test_story_graph_access_does_not_expose_character_profile_data(self):
        sources = [
            {"type": "entity", "content": {"kind": "角色", "name": "主角", "content": "私密档案"}},
            {"type": "character_domain", "content": {
                "knowledge_boundary": [{"secret": "私密认知"}],
                "current_state": {"mental_state": "焦虑"},
                "appearances_and_story_nodes": [{"summary": "公开剧情节点"}],
            }},
        ]

        filtered = filter_agent_context(sources, {"read_story_graph"})

        self.assertEqual(filtered, [{
            "type": "character_domain",
            "content": {"appearances_and_story_nodes": [{"summary": "公开剧情节点"}]},
        }])
        self.assertEqual(capabilities_for_context(filtered), {"read_story_graph"})


if __name__ == "__main__":
    unittest.main()
