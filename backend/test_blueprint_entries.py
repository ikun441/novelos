import json
import unittest
from types import SimpleNamespace
from typing import get_args

from backend.app.schemas.blueprints import MODULE_LIMIT, STAGES
from backend.app.schemas.plot import PlotEdgeKind, PlotLineCreate, PlotLineKind
from backend.app.schemas.writing import CharacterProfile, EntityCreate, JungProfile, OceanProfile
from backend.app.services.blueprint_entries import MAX_MODULE_ENTRIES, MAX_MODULE_LINES, parse_entries
from backend.app.services.blueprint_runtime import stage_prompt


class BlueprintEntryTests(unittest.TestCase):
    def test_preview_shape_order_and_original_body(self):
        body = "  雾来时船只不得离港。  \r\n\r\n### 例外\r\n- 引航船\r\n- 救生艇"
        modules = {
            "plot": "## 悬疑线 | 灯塔谜团\n值守者消失。",
            "world": f"## 世界规则｜闭港令\r\n{body}\r\n\r\n## 地点 | 港口\n身份：旧军港",
            "characters": "## 人物｜阿水\n职业：引航员",
        }
        items, warnings = parse_entries(modules)
        self.assertEqual(warnings, [])
        self.assertEqual(items, [
            {"key": "world-1", "stage": "world", "kind": "世界规则", "name": "闭港令",
             "content": body, "fields": {}, "blocked": None},
            {"key": "world-2", "stage": "world", "kind": "地点", "name": "港口",
             "content": "身份：旧军港", "fields": {}, "blocked": None},
            {"key": "characters-1", "stage": "characters", "kind": "角色", "name": "阿水",
             "content": "职业：引航员", "fields": {"职业": "引航员"}, "blocked": None},
            {"key": "plot-1", "stage": "plot", "kind": "悬疑线", "name": "灯塔谜团",
             "content": "值守者消失。", "fields": {}, "blocked": None},
        ])
        self.assertEqual(parse_entries(dict(reversed(modules.items()))), (items, warnings))

    def test_old_bare_headings_and_repeated_names_keep_separate_keys(self):
        modules = {
            "world": "## 岸灯\n海上导航。",
            "characters": "  ## 岸灯 ###\n守灯人的代号。\n## 岸灯\n另一位守灯人。",
            "plot": "##\t岸灯\n灯灭了。",
        }
        items, warnings = parse_entries(modules)
        self.assertEqual(warnings, [])
        self.assertEqual([item["kind"] for item in items], ["设定", "角色", "角色", "支线"])
        self.assertEqual([item["name"] for item in items], ["岸灯"] * 4)
        self.assertEqual(len({item["key"] for item in items}), 4)
        self.assertTrue(all(item["blocked"] is None and not item["fields"] for item in items))

    def test_only_supported_published_text_modules_are_eligible(self):
        self.assertEqual(parse_entries({}), ([], []))
        other_stages = {stage: "## 误选\n不能建档" for stage in ("concept", "chapters", "review")}
        self.assertEqual(parse_entries(other_stages), ([], []))
        for source in ("", " \t\n", "人物：阿水\n职业：引航员", "# 阿水\n### 职业\n引航员", "##阿水\n旧格式"):
            with self.subTest(source=source):
                items, warnings = parse_entries({"characters": source})
                self.assertEqual(items, [])
                self.assertTrue(warnings)
        draft = json.loads('{"characters": {"content": "## 阿水\\n草稿", "decision": "accepted"}}')
        items, warnings = parse_entries(draft)
        self.assertEqual(items, [])
        self.assertTrue(warnings)

    def test_introductory_text_and_invalid_sections_do_not_contaminate_neighbors(self):
        items, warnings = parse_entries({
            "world": "简介：海边的城市。\n## 世界观简介\n风俗概述\n## 地点｜码头\n船只停靠。\n"
                     "## 未知分类|旧城\n应跳过。\n## 城墙\n砖石结构。\n# 附录\n其他文字。",
        })
        self.assertEqual([(item["name"], item["content"]) for item in items], [
            ("码头", "船只停靠。"), ("城墙", "砖石结构。"),
        ])
        self.assertTrue(any("简介" in warning for warning in warnings))
        self.assertTrue(any("第 6 行" in warning and "分类" in warning for warning in warnings))

    def test_explicit_categories_are_stage_specific(self):
        for stage, kinds in (("world", ("世界规则", "地点", "势力", "历史", "设定", "组织")),
                             ("plot", get_args(PlotLineKind))):
            with self.subTest(stage=stage):
                source = "\n".join(f"## {kind}｜条目{index}\n内容" for index, kind in enumerate(kinds))
                items, warnings = parse_entries({stage: source})
                self.assertEqual(warnings, [])
                self.assertEqual([item["kind"] for item in items], list(kinds))
        for stage, title in (("world", "角色|阿水"), ("characters", "地点｜码头"), ("plot", "剧情线|灯塔"),
                             ("world", "｜旧城"), ("world", "组织｜"), ("plot", "主线|线名｜副题")):
            with self.subTest(stage=stage, title=title):
                items, warnings = parse_entries({stage: f"## {title}\n正文"})
                self.assertEqual(items, [])
                self.assertTrue(warnings)

    def test_extract_only_character_labels_and_keep_the_full_text(self):
        body = (
            "身份： 船长 \n- 职业: 远航水手\n核心目标：找到家人\n恐惧：黑暗\n人物弧光：从逃避到面对\n"
            "荣格八维：Ni: 直觉敏锐\n大五人格：开放性高\n别名：潮声\n传闻中的身份：海盗\n"
            "> 职业：不可信\n    恐惧：缩进代码"
        )
        items, warnings = parse_entries({"characters": f"## 角色|阿水\n{body}\n## 阿灯\n没有档案字段。"})
        self.assertEqual(warnings, [])
        self.assertEqual(items[0]["fields"], {
            "身份": "船长", "职业": "远航水手", "核心目标": "找到家人", "恐惧": "黑暗",
            "人物弧光": "从逃避到面对", "荣格八维": "Ni: 直觉敏锐", "大五人格": "开放性高",
        })
        self.assertEqual(items[0]["content"], body)
        self.assertEqual(items[1]["fields"], {})

    def test_fences_hide_headings_and_fields_without_stripping_body(self):
        for opening, closing in (("````markdown", "`````"), ("  ~~~~ 示例", " ~~~~")):
            with self.subTest(opening=opening):
                body = f"身份：船长\n{opening}\n## 假标题\n```\n~~~\n{closing} 未关闭\n职业：伪造\n{closing}\n职业：水手"
                items, warnings = parse_entries({"characters": f"## 阿水\n{body}\n## 小舟\n正文"})
                self.assertEqual(warnings, [])
                self.assertEqual([item["name"] for item in items], ["阿水", "小舟"])
                self.assertEqual(items[0]["content"], body)
                self.assertEqual(items[0]["fields"], {"身份": "船长", "职业": "水手"})
        for source in ("```md\n## 示例\n内容\n```", "~~~\n## 未关闭\n正文", "    ## 缩进\n正文"):
            with self.subTest(source=source):
                items, warnings = parse_entries({"plot": source})
                self.assertEqual(items, [])
                self.assertTrue(warnings)

    def test_empty_or_ambiguous_entries_are_skipped_as_a_whole(self):
        for invalid in ("##\n正文", "## 阿水", "## 阿水\n \t", "## 阿水\n身份：", "## 阿水\n职业：水手\n职业：医师"):
            with self.subTest(invalid=invalid):
                items, warnings = parse_entries({"characters": f"{invalid}\n## 小舟\n正文"})
                self.assertEqual([item["name"] for item in items], ["小舟"])
                self.assertEqual(len(warnings), 1)

    def test_entity_and_plot_name_and_body_boundaries(self):
        for stage, name_limit, body_limit in (("world", 80, 20000), ("characters", 80, 20000), ("plot", 120, 4000)):
            with self.subTest(stage=stage):
                name = "名" * name_limit
                body = "文" * body_limit
                items, warnings = parse_entries({stage: f"## {name}\n{body}"})
                self.assertEqual(warnings, [])
                self.assertEqual((items[0]["name"], items[0]["content"]), (name, body))
                if stage == "plot":
                    PlotLineCreate.model_validate({"name": name, "kind": items[0]["kind"], "description": body})
                else:
                    EntityCreate.model_validate({"name": name, "kind": items[0]["kind"], "content": body})
                for invalid in (f"## {name}长\n正文", f"## 名\n{body}长", "## " + "名" * 1000 + "\n正文"):
                    items, warnings = parse_entries({stage: f"{invalid}\n## 另一项\n保留"})
                    self.assertEqual([item["content"] for item in items], ["保留"])
                    self.assertEqual(len(warnings), 1)
                    self.assertIn("超过", warnings[0])

    def test_character_field_limits_match_destination_profiles(self):
        for label, profile, attribute, limit in (
            ("身份", CharacterProfile, "role", 80), ("职业", CharacterProfile, "occupation", 120),
            ("核心目标", CharacterProfile, "external_goal", 1000), ("恐惧", CharacterProfile, "fear", 1000),
            ("人物弧光", CharacterProfile, "arc", 2000), ("荣格八维", JungProfile, "notes", 6000),
            ("大五人格", OceanProfile, "notes", 6000),
        ):
            with self.subTest(label=label):
                value = "字" * limit
                source = f"## 阿水\n{label}：{value}"
                items, warnings = parse_entries({"characters": source})
                self.assertEqual(warnings, [])
                self.assertEqual(items[0]["fields"], {label: value})
                profile.model_validate({attribute: items[0]["fields"][label]})
                items, warnings = parse_entries({"characters": source + "长\n## 阿灯\n保留"})
                self.assertEqual([item["name"] for item in items], ["阿灯"])
                self.assertIn(label, warnings[0])
                self.assertNotIn(value, warnings[0])

    def test_module_and_entry_limits_are_explicit_and_isolated(self):
        for source in ("## 首项\n" + "字" * MODULE_LIMIT, "## 首项\n" + "行\n" * MAX_MODULE_LINES):
            with self.subTest(length=len(source)):
                items, warnings = parse_entries({"world": source, "plot": "## 线名\n保留"})
                self.assertEqual([item["stage"] for item in items], ["plot"])
                self.assertIn("整个模块", warnings[0])
        source = "\n".join(f"## 岛{index}\n岛屿" for index in range(MAX_MODULE_ENTRIES))
        expected, warnings = parse_entries({"world": source})
        self.assertEqual(len(expected), MAX_MODULE_ENTRIES)
        self.assertEqual(warnings, [])
        items, warnings = parse_entries({"world": source + "\n## 超限\n不得混入末项", "plot": "## 另一个阶段\n保留"})
        self.assertEqual(items[:-1], expected)
        self.assertEqual(items[-1]["content"], "保留")
        self.assertIn(str(MAX_MODULE_ENTRIES), warnings[0])

    def test_stage_prompts_request_parseable_sections(self):
        blueprint = SimpleNamespace(
            name="雾港", idea="灯灭了", synopsis="", world="", characters="", requirements="",
            modules_json=json.dumps({stage: {"content": ""} for stage in STAGES}),
        )
        for stage, heading, labels in (
            ("world", "## 分类｜名称", ("世界规则", "地点", "势力", "历史", "设定", "组织", "## 地图｜", "区域：", "地点：", "绑定地点：")),
            ("characters", "## 姓名", ("身份：", "职业：", "核心目标：", "恐惧：", "人物弧光：", "荣格八维：", "大五人格：")),
            ("plot", "## 分类｜线名", (*get_args(PlotLineKind), "## 剧情节点｜", "节点类型：", "等级：", "说明：", "剧情线：",
                                    "## 剧情连线｜", *get_args(PlotEdgeKind), "起点：", "终点：", "条件说明：",
                                    "## 故事事件｜", "世界时间：", "顺序：", "叙事模式：", "叙事时间：", "作者时间：",
                                    "## 时间线｜", "类型：", "范围：", "事件：", "## 伏笔｜", "描述：", "表层含义：", "真实含义：",
                                    "重要程度：", "关联人物：", "关联事件：", "关联时间线：", "埋设章节：", "计划回收章节：")),
            ("chapters", "## 分卷｜", ("## 章节｜", "所属卷：", "摘要：", "## 章节分配｜", "剧情节点：", "人物出场：", "故事事件：")),
        ):
            with self.subTest(stage=stage):
                prompt = stage_prompt(blueprint, stage)
                self.assertIn(heading, prompt)
                self.assertIn("Markdown 二级标题", prompt)
                for label in labels:
                    self.assertIn(label, prompt)
