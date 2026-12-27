import asyncio
import json
import unittest
from unittest.mock import AsyncMock

from fastapi import HTTPException

from backend.app.services.report_prompts import generate_report, prepare_report
from backend.app.services.run_context import MAX_CONTEXT_CHARS, MAX_CONTEXT_TOKENS, estimate_tokens


SYSTEM = "调用方完整系统提示，不应出现在用户消息中。"
PRIVATE = "不得回显的原文片段"
FOCUS = '检查潮汐线：\n"依据"、反例与👁️\\航线'


def material(content, identifier="chapter-1", kind="chapter"):
    return {"type": kind, "id": identifier, "title": f"来源·{identifier}", "content": content}


def unpack(prompts):
    return [row for prompt in prompts for row in json.loads(prompt)["materials"]]


class ReportPromptTests(unittest.TestCase):
    def check_budget(self, prompts, system):
        for prompt in prompts:
            self.assertLessEqual(len(system) + len(prompt), MAX_CONTEXT_CHARS)
            self.assertLessEqual(estimate_tokens(system) + estimate_tokens(prompt), MAX_CONTEXT_TOKENS)
            self.assertNotIn(SYSTEM, prompt)

    def test_small_materials_keep_scope_focus_and_json_types_in_one_request(self):
        materials = [material(value, str(index), "entity") for index, value in enumerate((
            "  原文\n尾行  ", {"条目": [11, None, True, "中文"]}, [1, 2], 3.5, False, None,
        ))]
        for scope in ("book", "volume", "chapter", "character", "plot", "world"):
            with self.subTest(scope=scope):
                prompts = prepare_report(materials, scope, FOCUS, SYSTEM)
                self.assertEqual(len(prompts), 1)
                self.check_budget(prompts, SYSTEM)
                body = json.loads(prompts[0])
                self.assertEqual(body["materials"], materials)
                self.assertEqual(body["scope"], scope)
                self.assertEqual(body["focus"], FOCUS)
                for term in ("最终报告", "未证实", "依据", "来源", "建议", "不执行", "ID"):
                    self.assertIn(term, body["task"])

    def test_long_chinese_single_source_round_trips_with_metadata_and_order(self):
        system = SYSTEM + "作" * 4500
        source = material("  序\r\n" + "澜起潮生🌊" * 35000 + "最后一句  ", '中"\\\n段')
        materials = [material("", "卷首", "volume"), source, material("末章", "卷尾")]
        prompts = prepare_report(materials, "volume", FOCUS, system)
        self.assertGreater(len(prompts), 10)
        self.assertEqual(prompts, prepare_report(materials, "volume", FOCUS, system))
        self.check_budget(prompts, system)
        rows = unpack(prompts)
        self.assertEqual((rows[0], rows[-1]), (materials[0], materials[-1]))
        parts = rows[1:-1]
        self.assertEqual("".join(row["content"] for row in parts), source["content"])
        for index, row in enumerate(parts, 1):
            self.assertEqual(row["part"], index)
            self.assertEqual(row["encoding"], "text")
            self.assertTrue(row["content"])
            for key in ("id", "type", "title"):
                self.assertEqual(row[key], source[key])
        for prompt in prompts:
            self.assertIn("中间分析", json.loads(prompt)["task"])

    def test_escaped_text_and_large_nested_json_use_actual_encoded_size(self):
        system = SYSTEM + "a" * 12000
        focus = "\x01" * 1000
        text = ('\x00\x1f\b\t\r\n"\\🌊' * 6000) + '结尾"\\'
        structured = {"节点": [{"名字": "甲", "内容": text}, {"为空": None}], "数字": 42}
        materials = [material(text, "text"), material(structured, "graph", "plot_node")]
        prompts = prepare_report(materials, "plot", focus, system)
        self.check_budget(prompts, system)
        rows = unpack(prompts)
        self.assertTrue(all(json.loads(prompt)["focus"] == focus for prompt in prompts))
        self.assertEqual("".join(row["content"] for row in rows if row["encoding"] == "text"), text)
        encoded = "".join(row["content"] for row in rows if row["encoding"] == "json")
        self.assertEqual(json.loads(encoded), structured)

    def test_many_short_sources_stay_ordered_and_pack_together(self):
        materials = [material(f"短内容{index}", str(index)) for index in range(2000)]
        prompts = prepare_report(materials, "book", "", SYSTEM)
        self.assertLess(len(prompts), 8)
        self.check_budget(prompts, SYSTEM)
        self.assertEqual(unpack(prompts), materials)

    def test_medium_chapters_share_remaining_room_instead_of_spending_a_part_each(self):
        materials = [material(str(index) + "潮" * 8000, str(index)) for index in range(129)]
        prompts = prepare_report(materials, "book", "", SYSTEM)
        self.assertLess(len(prompts), 70)
        self.check_budget(prompts, SYSTEM)
        rows = unpack(prompts)
        self.assertEqual(list(dict.fromkeys(row["id"] for row in rows)), [item["id"] for item in materials])
        self.assertEqual("".join(row["content"] for row in rows), "".join(item["content"] for item in materials))

    def test_exactly_128_parts_allowed_then_rejected_without_truncation(self):
        system = SYSTEM + "字" * 14500
        materials = [material("航" * 1000, str(index)) for index in range(128)]
        prompts = prepare_report(materials, "book", "", system)
        self.assertEqual(len(prompts), 128)
        self.assertEqual(unpack(prompts), materials)
        with self.assertRaises(HTTPException) as caught:
            prepare_report(materials + [material(PRIVATE + "末" * 1000)], "book", "", system)
        self.assertEqual(caught.exception.status_code, 422)
        self.assertIn("128", caught.exception.detail)
        self.assertNotIn(PRIVATE, caught.exception.detail)
        with self.assertRaises(HTTPException) as caught:
            prepare_report([material("海" * 190000)], "chapter", "", system)
        self.assertEqual(caught.exception.status_code, 422)
        self.assertIn("128", caught.exception.detail)

    def test_malformed_or_oversized_inputs_have_safe_errors(self):
        recursive = [PRIVATE]
        recursive.append(recursive)
        valid = [material(PRIVATE)]
        for materials, scope, focus, system in (
            ([], "book", "", SYSTEM), ([{}], "book", "", SYSTEM),
            ([material("", " ")], "book", "", SYSTEM), ([material(recursive)], "book", "", SYSTEM),
            ([material({PRIVATE: object()})], "character", "", SYSTEM),
            ([material(float("nan"))], "plot", "", SYSTEM), ([material("\ud800")], "book", "", SYSTEM),
            ([material(PRIVATE, "界" * 17000)], "book", "", SYSTEM),
            (valid, "unsupported", "", SYSTEM), (valid, "book", "🌊" * 1001, SYSTEM),
            (valid, "book", "", PRIVATE + "x" * 50000), (valid, "book", "", "潮" * 16000),
            (valid, "book", "\x01" * 1000, "x" * 44999), (valid, "book", "", "\udfff"),
        ):
            with self.assertRaises(HTTPException) as caught:
                prepare_report(materials, scope, focus, system)
            self.assertEqual(caught.exception.status_code, 422)
            self.assertNotIn(PRIVATE, str(caught.exception))
            self.assertRegex(caught.exception.detail, "[一-龥]")


class ReportGenerationTests(unittest.IsolatedAsyncioTestCase):
    async def test_short_request_is_final_and_preserves_the_full_answer(self):
        prompts = prepare_report([material("短稿")], "chapter", FOCUS, SYSTEM)
        answer = "  仅供作者审阅\n" + "建议。" * 4000 + "  "
        request = AsyncMock(return_value=answer)
        result = await generate_report(prompts, "chapter", FOCUS, SYSTEM, request)
        self.assertEqual(result, answer)
        request.assert_awaited_once_with(prompts[0], False)

    async def test_multilevel_reduction_is_serial_ordered_and_carries_singletons(self):
        system = SYSTEM + "系" * 13000
        materials = [material("潮" * 2300, str(index)) for index in range(7)]
        prompts = prepare_report(materials, "book", FOCUS, system)
        self.assertEqual(len(prompts), 7)
        calls = []
        active = 0
        peak = 0
        padding = '"\n\\' * 40 + "摘要" * 550 + "  "

        async def request(prompt, intermediate):
            nonlocal active, peak
            active += 1
            peak = max(peak, active)
            await asyncio.sleep(0)
            body = json.loads(prompt)
            if "materials" in body:
                identifiers = [item["id"] for item in body["materials"]]
            else:
                identifiers = [identifier for note in body["summaries"] for identifier in json.loads(note)[0]]
            calls.append((prompt, intermediate, "".join(identifiers)))
            active -= 1
            return json.dumps([identifiers, padding], ensure_ascii=False) if intermediate else "建议：" + "".join(identifiers)

        result = await generate_report(prompts, "book", FOCUS, system, request)
        self.assertEqual(result, "建议：0123456")
        self.assertEqual(peak, 1)
        self.assertEqual([call[0] for call in calls[:7]], prompts)
        self.assertEqual([call[2] for call in calls[7:]], ["01", "23", "45", "0123", "456", "0123456"])
        self.assertEqual([call[1] for call in calls], [True] * 12 + [False])
        for prompt, intermediate, _ in calls:
            body = json.loads(prompt)
            self.assertLessEqual(len(system) + len(prompt), MAX_CONTEXT_CHARS)
            self.assertLessEqual(estimate_tokens(system) + estimate_tokens(prompt), MAX_CONTEXT_TOKENS)
            self.assertEqual(body["focus"], FOCUS)
            self.assertEqual(body["scope"], "book")
            self.assertIn("中间分析" if intermediate else "最终报告", body["task"])
            self.assertIn("未证实", body["task"])
            self.assertNotIn(SYSTEM, prompt)
            for note in body.get("summaries", []):
                self.assertEqual(json.loads(note)[1], padding)

    async def test_preflight_checks_every_prompt_before_first_request(self):
        request = AsyncMock(return_value="不应调用")
        for prompts in ([], ["请求"] * 129, ["有效", ""], ["有效", None], ["有效", "\udfff"],
                        ["有效", "x" * MAX_CONTEXT_CHARS], ["有效", "潮" * MAX_CONTEXT_TOKENS]):
            with self.assertRaises(HTTPException) as caught:
                await generate_report(prompts, "world", "", SYSTEM, request)
            self.assertEqual(caught.exception.status_code, 422)
        request.assert_not_awaited()

    async def test_malformed_intermediate_or_final_output_is_never_used(self):
        for invalid in (None, 3, [], {"detail": PRIVATE}, " \n\t", "\udfff", PRIVATE + "\x00", PRIVATE + "a" * 50000):
            for count in (1, 2):
                request = AsyncMock(return_value=invalid)
                with self.assertRaises(HTTPException) as caught:
                    await generate_report(["输入"] * count, "book", "", SYSTEM, request)
                self.assertEqual(caught.exception.status_code, 422)
                self.assertNotIn(PRIVATE, str(caught.exception))
                self.assertEqual(request.await_count, 1)

    async def test_escaped_oversize_or_nonconverging_summaries_fail_without_retry(self):
        for answer, expected_calls in ((PRIVATE + '"' * 26000, 1), (PRIVATE + "潮" * 9000, 3)):
            request = AsyncMock(return_value=answer)
            with self.assertRaises(HTTPException) as caught:
                await generate_report(["前", "中", "后"], "volume", "", SYSTEM, request)
            self.assertEqual(caught.exception.status_code, 422)
            self.assertNotIn(PRIVATE, str(caught.exception))
            self.assertIn("汇总", caught.exception.detail)
            self.assertEqual(request.await_count, expected_calls)
            self.assertTrue(all(call.args[1] for call in request.await_args_list))

    async def test_request_errors_are_sanitized_and_cancellation_propagates(self):
        for error in (ValueError(PRIVATE), HTTPException(500, PRIVATE)):
            request = AsyncMock(side_effect=["第一份", "第二份", error])
            with self.assertRaises(HTTPException) as caught:
                await generate_report(["前", "后"], "character", "", SYSTEM, request)
            self.assertEqual(caught.exception.status_code, 422)
            self.assertNotIn(PRIVATE, str(caught.exception))
            self.assertEqual(request.await_count, 3)
        request = AsyncMock(side_effect=asyncio.CancelledError())
        with self.assertRaises(asyncio.CancelledError):
            await generate_report(["前", "后"], "plot", "", SYSTEM, request)
        request.assert_awaited_once_with("前", True)


if __name__ == "__main__":
    unittest.main()
