"use client";

import { useDeferredValue, useId, useState } from "react";
import { MarkdownContent } from "./markdown-content";

/** Source stays in the parent's form state when switching between edit and read. */
export function MarkdownField({ label, value, onChange, rows = 8, required, maxLength }: {
  label: string;
  value: string;
  onChange: (value: string) => void;
  rows?: number;
  required?: boolean;
  maxLength?: number;
}) {
  const [preview, setPreview] = useState(false);
  const id = useId();
  const deferred = useDeferredValue(value);
  return (
    <div className="markdown-field">
      <div className="markdown-field-head">
        <label htmlFor={id}>{label}<small>Markdown</small></label>
        <div className="markdown-field-switch" role="group" aria-label={`${label}视图`}>
          <button type="button" aria-pressed={!preview} onClick={() => setPreview(false)}>编辑</button>
          <button type="button" aria-pressed={preview} onClick={() => setPreview(true)}>预览</button>
        </div>
      </div>
      <textarea id={id} aria-label={label} hidden={preview} value={value} rows={rows} required={required} maxLength={maxLength} onChange={event => onChange(event.target.value)} onInvalid={() => setPreview(false)} placeholder="支持标题、粗体、列表、引用和代码块…" />
      {preview && <div className="markdown-field-preview" role="region" aria-label={`${label}预览`}><MarkdownContent content={deferred || "*还没有内容，切换到编辑写下第一句话。*"} /></div>}
    </div>
  );
}
