import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import React from "react";
import * as jsxRuntime from "react/jsx-runtime";
import { renderToStaticMarkup } from "react-dom/server";
import ts from "typescript";

async function compile(fileName, module = ts.ModuleKind.ESNext) {
  const source = await readFile(new URL("../src/" + fileName, import.meta.url), "utf8");
  const result = ts.transpileModule(source, {
    fileName,
    compilerOptions: { module, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX },
    reportDiagnostics: true,
  });
  assert.deepEqual(result.diagnostics, []);
  return result.outputText;
}

const compiled = await compile("lib/proposal-diff.ts");
const library = await import("data:text/javascript;base64," + Buffer.from(compiled).toString("base64"));
const { buildProposalDiff, proposalSelection, chooseProposalChange, composeProposal, proposalContext, editProposalText } = library;

function checkRoundTrip(original, suggested) {
  const diff = buildProposalDiff(original, suggested);
  assert.equal(proposalSelection(diff).text, suggested);
  assert.equal(proposalSelection(diff, true).text, original);
  assert.equal(diff.changes.length, diff.counts.add + diff.counts.remove + diff.counts.replace);
  for (const change of diff.changes) assert.notEqual(change.original, change.suggested);
  return diff;
}

test("empty, identical and whitespace-only manuscripts round-trip without trimming", () => {
  for (const text of ["", "\r\n\n\r", "　\t  ", "  灯下。\r\n\n巷口。 \r", "🍂\n"]) {
    assert.equal(checkRoundTrip(text, text).changes.length, 0);
    assert.equal(checkRoundTrip("", text).counts.remove, 0);
    assert.equal(checkRoundTrip(text, "").counts.add, 0);
  }
  assert.equal(checkRoundTrip("甲\r\n", "甲\n").counts.replace, 1);
  assert.equal(checkRoundTrip("甲", "甲\n").counts.replace, 1);
});

test("aligned insertions, replacements and removals have line numbers and local context", () => {
  const before = "序\r\n街口\n旧\n门铃\n多余\r尾声";
  const after = "序\r\n　新雨 \n街口\n新\n门铃\n尾声";
  const diff = checkRoundTrip(before, after);
  assert.deepEqual(diff.counts, { add: 1, remove: 1, replace: 1 });
  assert.deepEqual(diff.changes.map(({ kind, originalLine, suggestedLine }) => [kind, originalLine, suggestedLine]), [
    ["add", 2, 2], ["replace", 3, 4], ["remove", 5, 6],
  ]);
  assert.deepEqual(proposalContext(diff, 1), { before: "街口", after: "门铃" });
  assert.equal(composeProposal(diff, new Set([0, 2])), "序\r\n街口\n新\n门铃\n多余\r尾声");
  assert.equal(composeProposal(diff, new Set([1])), "序\r\n　新雨 \n街口\n旧\n门铃\n尾声");
});

test("adjacent edits can be accepted independently, including a new last paragraph", () => {
  const diff = checkRoundTrip("甲\r\n乙", "甲改\r\n乙改\n丙\r\n丁");
  assert.deepEqual(diff.counts, { add: 2, remove: 0, replace: 2 });
  assert.equal(composeProposal(diff, new Set([1, 2])), "甲改\r\n乙\r\n丁");
  assert.equal(composeProposal(diff, new Set([0, 2, 3])), "甲\r\n乙改");
  const append = checkRoundTrip("未完", "未完\r\n续篇");
  assert.deepEqual(append.counts, { add: 1, remove: 0, replace: 0 });
  const remove = checkRoundTrip("未完\n续篇", "未完");
  assert.deepEqual(remove.counts, { add: 0, remove: 1, replace: 0 });
});

test("a repeated empty separator does not displace a real paragraph anchor", () => {
  const diff = checkRoundTrip("甲\n\n乙\n\n丙", "开头\n\n甲\n\n乙改\n\n丙");
  assert.deepEqual(diff.changes.map((change) => [change.original, change.suggested]), [
    ["", "开头\n"], ["", "\n"], ["乙\n", "乙改\n"],
  ]);
  assert.equal(composeProposal(diff, new Set([0, 1])), "甲\n\n乙改\n\n丙");
});

test("repeated dialogue aligns around unchanged paragraphs rather than matching the first occurrence", () => {
  const diff = checkRoundTrip("甲\n回声\n旧\n", "回声\n甲\n回声\n新\n");
  assert.deepEqual(diff.changes.map((change) => [change.original, change.suggested]), [
    ["", "回声\n"], ["旧\n", "新\n"],
  ]);
  assert.equal(composeProposal(diff, new Set([1])), "回声\n甲\n回声\n旧\n");
});

test("choices are immutable and cannot replace manual or read-only content", () => {
  const diff = buildProposalDiff("甲\n乙", "丙\n丁");
  const initial = proposalSelection(diff);
  const mixed = chooseProposalChange(diff, initial, initial.text, false, 0, true);
  assert.equal(initial.kept.size, 0);
  assert.equal(mixed.text, "甲\n丁");
  assert.equal(chooseProposalChange(diff, mixed, "作者另写", false, 1, true), null);
  assert.equal(chooseProposalChange(diff, mixed, "", false, 1, true), null);
  assert.equal(chooseProposalChange(diff, mixed, mixed.text, true, 1, true), null);
  assert.equal(chooseProposalChange(diff, mixed, mixed.text, false, 9, true), null);
  assert.equal(chooseProposalChange(diff, mixed, mixed.text, false, 0, true), null);
  assert.equal(chooseProposalChange(diff, mixed, mixed.text, false, 0, false).text, "丙\n丁");
});

test("textarea edits preserve untouched CRLF, CR, LF, whitespace and final breaks", () => {
  const previous = "　甲\r\n乙\r丙\n\t\r\n";
  assert.equal(editProposalText(previous, "　甲\n乙\n丙\n\t\n"), previous);
  assert.equal(editProposalText(previous, "　甲\n📝\n丙\n\t\n"), "　甲\r\n📝\r丙\n\t\r\n");
  assert.equal(editProposalText(previous, "　甲\n乙丙\n\t\n"), "　甲\r\n乙丙\n\t\r\n");
  assert.equal(editProposalText("甲\r\n乙", "甲\n乙\n丙"), "甲\r\n乙\r\n丙");
  assert.equal(editProposalText(previous, "\n　甲\n乙\n丙\n\t\n"), "\r\n" + previous);
  assert.equal(editProposalText(previous, "　甲\n新\n段\n\t\n"), "　甲\r\n新\r段\n\t\r\n");
  assert.equal(editProposalText(previous, ""), "");
  assert.equal(editProposalText("甲\r删掉\n乙", "甲\n\n乙"), "甲\r\r\n乙");
  assert.equal(editProposalText("前\r文字\n后", "新\n\n尾"), "新\r\r\n尾");
  const diff = checkRoundTrip("甲\r中\n乙", "开头\n\n乙");
  assert.equal(composeProposal(diff, new Set([0])), "甲\r\r\n乙");
  assert.equal(editProposalText("甲", "  \n  乙 \n"), "  \n  乙 \n");
});

test("mixed delimiters and repeated lines survive arbitrary combinations of source and target", () => {
  const parts = ["", "\n", "\r\n", "\r", " ", "甲", "乙\n", "\t\r", "甲\n", "🍃"];
  const texts = parts.flatMap((first) => parts.map((last) => first + last));
  for (const original of texts) {
    for (const suggested of texts) {
      checkRoundTrip(original, suggested);
      const input = suggested.replace(/\r\n?/g, "\n");
      assert.equal(editProposalText(original, input).replace(/\r\n?/g, "\n"), input);
    }
  }
});

test("long chapters bound context and retain every independently selectable change", () => {
  const same = "序".repeat(5000);
  const original = same + "\n" + "甲\n间\n".repeat(39999) + "甲\n" + same;
  const suggested = same + "\n" + "乙\n间\n".repeat(39999) + "乙\n" + same;
  const diff = checkRoundTrip(original, suggested);
  assert.equal(diff.counts.replace, 40000);
  assert.equal(proposalContext(diff, 0).before.length, 161);
  assert.equal(proposalContext(diff, 39999).after.length, 161);
  assert.equal(composeProposal(diff, new Set([39999])), same + "\n" + "乙\n间\n".repeat(39999) + "甲\n" + same);
  assert.equal(checkRoundTrip("\n".repeat(100000), "\r".repeat(100000)).changes.length, 100000);
});

const component = await compile("components/proposal-comparison.tsx", ts.ModuleKind.CommonJS);
const dependencies = {
  react: React,
  "react/jsx-runtime": jsxRuntime,
  "@/lib/proposal-diff": library,
  "@/components/liquid-glass/glass-tabs": { GlassTabs: () => null },
  "@/components/liquid-glass/glass-select": { GlassSelect: ({ options }) => options.map((item) => item.label).join(" | ") },
  "./proposal-comparison.css": {},
};
const exports = {};
new Function("require", "exports", component)((name) => dependencies[name], exports);
function render(props) {
  return renderToStaticMarkup(React.createElement(exports.ProposalComparison, {
    original: "旧", suggested: "新", value: "新", disabled: false,
    onChange: () => assert.fail("rendering must not write"), ...props,
  }));
}

test("read-only review exposes the accepted result and even an empty current draft without mutation controls", () => {
  const html = render({ value: "已采用的手工正文", current: "", disabled: true });
  assert.match(html, /当前稿 → 建议/);
  assert.match(html, /原文 → 当前稿/);
  assert.match(html, /原文 → 最终稿/);
  assert.match(html, /<textarea[^>]+readOnly[^>]*>已采用的手工正文<\/textarea>/i);
  assert.doesNotMatch(html, /保留原文|采用建议|放弃手改/);
});

test("manual text stays controlled and blocks both choices until explicitly discarded", () => {
  const html = render({ value: "手写的 <结尾>" });
  assert.match(html, /手写的 &lt;结尾&gt;/);
  assert.match(html, /放弃手改，恢复逐段稿/);
  assert.equal(html.match(/<button[^>]*disabled/g)?.length, 2);
  assert.doesNotMatch(html, /<textarea[^>]+readOnly/i);
});

test("the component paginates thousands of edits instead of rendering every paragraph", () => {
  const html = render({ original: "旧\n".repeat(10000), suggested: "新\n".repeat(10000), value: "新\n".repeat(10000) });
  assert.match(html, /10000 处变更/);
  assert.match(html, /下一页/);
  assert.equal(html.match(/<article/g)?.length, 4);
  assert.equal(html.match(/aria-pressed="true"/g)?.length, 4);
});

test("a very long single paragraph has a bounded preview and a complete final draft", () => {
  const original = "甲".repeat(200000);
  const suggested = "🌟".repeat(100000);
  const html = render({ original, suggested, value: suggested });
  assert.match(html, /中段省略，请查看全文对照/);
  assert.match(html, /100000 字符/);
  assert.ok(html.includes(">" + suggested + "</textarea>"));
  assert.ok(html.length < suggested.length + 6000);
  assert.doesNotMatch(html, /\uFFFD/);
});

test("line-ending changes remain legible, and over-limit drafts warn rather than truncate", () => {
  const html = render({ original: "结尾\r\n", suggested: "结尾\n", value: "稿".repeat(200001) });
  assert.match(html, /⟨CRLF⟩/);
  assert.match(html, /⟨LF⟩/);
  assert.match(html, /最终稿超过 200000 字符/);
  assert.match(html, /aria-invalid="true"/);
  assert.ok(html.includes("稿".repeat(200001)));
  assert.match(render({ value: "　\t" }), /最终稿不能为空/);
});
