import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import React from "react";
import * as jsxRuntime from "react/jsx-runtime";
import * as ReactDOM from "react-dom";
import { renderToStaticMarkup } from "react-dom/server";
import * as icons from "lucide-react";
import ts from "typescript";

async function component(name, dependencies = {}) {
  const fileName = `${name}.tsx`;
  const source = await readFile(new URL("../src/components/" + fileName, import.meta.url), "utf8");
  const result = ts.transpileModule(source, {
    fileName, reportDiagnostics: true,
    compilerOptions: { module: ts.ModuleKind.CommonJS, target: ts.ScriptTarget.ES2022, jsx: ts.JsxEmit.ReactJSX },
  });
  assert.deepEqual(result.diagnostics, []);
  const modules = {
    react: React, "react/jsx-runtime": jsxRuntime, "react-dom": ReactDOM, "lucide-react": icons,
    "@/components/liquid-glass/glass-button": { GlassButton: ({ children, type }) => React.createElement("button", { type }, children) },
    "./workspace-access.css": {}, ...dependencies,
  };
  const exports = {};
  new Function("require", "exports", result.outputText)(id => modules[id], exports);
  return exports;
}

const reader = await component("reading-room");
const { WorkspaceAccess, LoginPanel } = await component("workspace-access", { "./reading-room": reader });

test("首次渲染等待服务端确认，不挂载作者工作台", () => {
  function Workspace() { assert.fail("未取得登录状态时不能加载工作台"); }
  const html = renderToStaticMarkup(React.createElement(WorkspaceAccess, null, React.createElement(Workspace)));
  assert.match(html, /role="status"/);
  assert.doesNotMatch(html, /<form|工作台|退出登录/);
});

test("登录表单仅收集账号和密码，支持密码管理器，不提供网页认领入口", () => {
  const html = renderToStaticMarkup(React.createElement(LoginPanel));
  assert.match(html, /method="post"/);
  const fields = html.match(/<input\b[^>]*>/g);
  assert.equal(fields.length, 2);
  assert.match(fields[0], /name="username"/);
  assert.match(fields[0], /autocomplete="username"/i);
  assert.match(fields[1], /name="password"/);
  assert.match(fields[1], /type="password"/);
  assert.match(fields[1], /autocomplete="current-password"/i);
  assert.doesNotMatch(html, /注册|初始化|api_key|name="role"/);
});

test("只读书架首次渲染只提供目录和阅读区", () => {
  const html = renderToStaticMarkup(React.createElement(reader.ReadingRoom));
  assert.match(html, /授权作品与章节/);
  assert.match(html, /<article/);
  assert.doesNotMatch(html, /<input|<textarea|contenteditable|模型|备份|作者资料/i);
});
