"use client";

import { useId } from "react";
import { ChevronRight } from "lucide-react";
import { plotNodeNoteLimit, type describePlotNodeNotes } from "@/lib/plot-node-notes";
import "./plot-node-notes.css";

type NoteFields = ReturnType<typeof describePlotNodeNotes>;

type PlotNodeNotesPanelProps = {
  fields: NoteFields;
  disabled?: boolean;
  onChange?: (key: NoteFields[number]["key"], value: string) => void;
};

export function PlotNodeNotesPanel({ fields, disabled, onChange }: PlotNodeNotesPanelProps) {
  const prefix = useId();
  const filled = fields.filter((field) => field.value !== "" || field.error);
  const invalid = fields.filter((field) => field.error);
  if (!onChange && !filled.length) return null;

  return <details className="plot-node-notes">
    <summary>
      <ChevronRight size={13} aria-hidden="true" />
      <span>节点备注</span>
      <small className={invalid.length ? "plot-history-error" : "plot-live-muted"} aria-live="polite">
        {invalid.length ? `${invalid.length} 项需修改` : filled.length ? `${filled.length} 项` : "可选"}
      </small>
    </summary>
    {onChange ? <div className="plot-node-notes-editor">
      <small className="plot-live-muted">仅由作者填写。作品备份包含备注，模型取材和剧情图导出不包含。</small>
      {fields.map(({ key, label, placeholder, value, count, error }) => {
        const id = prefix + "-" + key;
        return <div className="plot-node-notes-field" key={key}>
          <div className="plot-node-notes-label">
            <label htmlFor={id}>{label}</label>
            <small id={id + "-count"} className={error ? "plot-history-error" : "plot-live-muted"} title="按 Unicode 码点计数，包含空格和换行">{count} / {plotNodeNoteLimit}</small>
          </div>
          <textarea
            id={id}
            className="story-data-input story-data-textarea"
            rows={2}
            value={value}
            placeholder={placeholder}
            disabled={disabled}
            spellCheck={false}
            autoComplete="off"
            aria-invalid={!!error}
            aria-describedby={id + "-count" + (error ? " " + id + "-error" : "")}
            onChange={(event) => onChange(key, event.target.value)}
          />
          {error && <small id={id + "-error"} className="plot-history-error">{error}</small>}
        </div>;
      })}
    </div> : <dl className="plot-node-notes-list">
      {filled.map(({ key, label, value, error }) => <div key={key}>
        <dt>{label}</dt>
        <dd>{value || error}</dd>
      </div>)}
    </dl>}
  </details>;
}
