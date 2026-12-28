import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import ts from "typescript";

const source = await readFile(new URL("../src/lib/foreshadowing-links.ts", import.meta.url), "utf8");
const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { foreshadowingPlotLinks } = await import("data:text/javascript;base64," + Buffer.from(compiled).toString("base64"));

test("剧情联动合并直接与反向关联，按节点顺序去重且拒绝异书和同编号其他类型", () => {
  const reference = { target_type: "foreshadowing", target_id: "clue" };
  const record = { id: "clue", novel_id: "book", links: [
    { target_type: "plot_node", target_id: "direct" }, { target_type: "entity", target_id: "unrelated" },
    { target_type: "plot_line", target_id: "line", target_name: "归港" },
  ] };
  const nodes = [
    { id: "reverse", novel_id: "book", references: [reference] },
    { id: "direct", novel_id: "book", references: [reference] },
    { id: "unrelated", novel_id: "book", references: [] },
    { id: "direct", novel_id: "foreign", references: [reference] },
  ];
  const result = foreshadowingPlotLinks(record, nodes);
  assert.deepEqual(result.nodes, nodes.slice(0, 2));
  assert.deepEqual(result.lineNames, ["归港"]);
  assert.equal(nodes.length, 4);
});

test("只关联剧情线不伪造剧情节点，缺关联返回空列表", () => {
  const record = { id: "clue", novel_id: "book", links: [{ target_type: "plot_line", target_id: "line", target_name: "归港" }] };
  const nodes = [{ id: "line", novel_id: "book", references: [] }];
  assert.deepEqual(foreshadowingPlotLinks(record, nodes), { nodes: [], lineNames: ["归港"] });
  assert.deepEqual(foreshadowingPlotLinks({ ...record, links: [] }, nodes), { nodes: [], lineNames: [] });
});
