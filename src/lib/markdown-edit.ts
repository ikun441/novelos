export type MarkdownAction = "bold" | "italic" | "heading" | "quote" | "list" | "link" | "code";

export function formatMarkdown(value: string, start: number, end: number, action: MarkdownAction) {
  const selected = value.slice(start, end);
  if (action === "heading" || action === "quote" || action === "list") {
    const from = value.lastIndexOf("\n", start - 1) + 1;
    // A selection ending at the next line's start only includes the prior line.
    const next = value.indexOf("\n", end > start && value[end - 1] === "\n" ? end - 1 : end);
    const to = next === -1 ? value.length : next;
    const prefix = action === "heading" ? "## " : action === "quote" ? "> " : "- ";
    const lines = value.slice(from, to).split("\n");
    const remove = lines.every(line => line.startsWith(prefix));
    const content = lines.map(line => remove ? line.slice(prefix.length) : prefix + line).join("\n");
    return { value: value.slice(0, from) + content + value.slice(to), start: from, end: from + content.length };
  }
  const text = selected || (action === "link" ? "链接文字" : action === "code" ? "代码" : "文字");
  const [before, after] = action === "bold" ? ["**", "**"] : action === "italic" ? ["*", "*"] : action === "link" ? ["[", "](https://example.com)"] : text.includes("\n") ? ["\n```\n", "\n```\n"] : ["`", "`"];
  const selectionStart = start + before.length;
  const urlStart = selectionStart + text.length + 2;
  return {
    value: value.slice(0, start) + before + text + after + value.slice(end),
    start: action === "link" ? urlStart : selectionStart,
    end: action === "link" ? urlStart + "https://example.com".length : selectionStart + text.length,
  };
}
