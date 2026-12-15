"use client";

import { forwardRef, useEffect, useImperativeHandle, useRef } from "react";
import { EditorContent, useEditor } from "@tiptap/react";
import StarterKit from "@tiptap/starter-kit";
import { Markdown } from "@tiptap/markdown";
import { TableKit } from "@tiptap/extension-table";
import TaskList from "@tiptap/extension-task-list";
import TaskItem from "@tiptap/extension-task-item";
import Image from "@tiptap/extension-image";
import Placeholder from "@tiptap/extension-placeholder";
import { markdownUrl } from "./markdown-content";
import type { MarkdownAction } from "@/lib/markdown-edit";

export type MarkdownEditorHandle = {
  format: (action: MarkdownAction) => void;
  undo: () => void;
  redo: () => void;
  getSelection: () => { text: string; from: number; to: number } | null;
  getTextRange: (from: number, to: number) => string | null;
  replaceRange: (from: number, to: number, text: string) => boolean;
};

export const MarkdownEditor = forwardRef<MarkdownEditorHandle, {
  content: string;
  onChange: (content: string) => void;
  onHistoryChange: (state: { undo: boolean; redo: boolean }) => void;
  onSelectionChange?: (selection: { text: string; from: number; to: number } | null) => void;
}>(function MarkdownEditor({ content, onChange, onHistoryChange, onSelectionChange }, ref) {
  // Opening or switching views never serializes the source. Only edits emit Markdown.
  const emitted = useRef(content);
  const callbacks = useRef({ onChange, onHistoryChange, onSelectionChange });
  callbacks.current = { onChange, onHistoryChange, onSelectionChange };
  const editor = useEditor({
    immediatelyRender: false,
    shouldRerenderOnTransaction: false,
    extensions: [
      StarterKit.configure({ link: { openOnClick: false, autolink: true, protocols: ["http", "https", "mailto"] } }),
      Markdown.configure({ markedOptions: { gfm: true, breaks: true } }),
      TableKit.configure({ table: { resizable: false, renderWrapper: true } }),
      TaskList,
      TaskItem.configure({ nested: true }),
      Image.configure({ allowBase64: false, HTMLAttributes: { loading: "lazy", referrerpolicy: "no-referrer" } }),
      Placeholder.configure({ placeholder: "在这里写下故事。输入 ## 空格、> 空格或 - 空格，即时呈现 Markdown 排版…" }),
    ],
    content,
    contentType: "markdown",
    editorProps: {
      attributes: { class: "markdown-content manuscript-preview rich-manuscript", role: "textbox", "aria-label": "小说正文", "aria-multiline": "true", spellcheck: "false" },
    },
    onUpdate: ({ editor: current }) => {
      emitted.current = current.getMarkdown();
      callbacks.current.onChange(emitted.current);
    },
    onTransaction: ({ editor: current }) => {
      callbacks.current.onHistoryChange({ undo: current.can().undo(), redo: current.can().redo() });
    },
    onSelectionUpdate: ({ editor: current }) => {
      const { from, to } = current.state.selection;
      callbacks.current.onSelectionChange?.(from === to ? null : { text: current.state.doc.textBetween(from, to, "\n\n", "\n"), from, to });
    },
  });

  useEffect(() => {
    if (!editor || content === emitted.current) return;
    emitted.current = content;
    editor.commands.setContent(content, { contentType: "markdown", emitUpdate: false });
  }, [content, editor]);

  useImperativeHandle(ref, () => ({
    undo: () => { editor?.chain().focus().undo().run(); },
    redo: () => { editor?.chain().focus().redo().run(); },
    getSelection: () => {
      if (!editor || editor.state.selection.empty) return null;
      const { from, to } = editor.state.selection;
      return { text: editor.state.doc.textBetween(from, to, "\n\n", "\n"), from, to };
    },
    getTextRange: (from, to) => editor ? editor.state.doc.textBetween(from, to, "\n\n", "\n") : null,
    replaceRange: (from, to, text) => {
      if (!editor) return false;
      return editor.chain().focus().insertContentAt({ from, to }, text, { contentType: "markdown" }).run();
    },
    format: action => {
      if (!editor) return;
      const chain = editor.chain().focus();
      if (action === "bold") chain.toggleBold().run();
      else if (action === "italic") chain.toggleItalic().run();
      else if (action === "heading") chain.toggleHeading({ level: 2 }).run();
      else if (action === "quote") chain.toggleBlockquote().run();
      else if (action === "list") chain.toggleBulletList().run();
      else if (action === "code") {
        if (editor.state.selection.empty) chain.toggleCodeBlock().run();
        else chain.toggleCode().run();
      } else if (action === "link") {
        const value = window.prompt("链接地址", editor.getAttributes("link").href || "https://");
        if (value === null) return;
        if (!value.trim()) chain.extendMarkRange("link").unsetLink().run();
        else if (markdownUrl(value.trim())) chain.extendMarkRange("link").setLink({ href: value.trim() }).run();
      }
    },
  }), [editor]);

  return <EditorContent editor={editor} className="rich-markdown-editor" />;
});
