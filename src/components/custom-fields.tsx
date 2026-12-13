"use client";

import { ProjectTypeField } from "@/lib/api";
import { api } from "@/lib/api";
import { useEffect, useState } from "react";

export function customFieldsToDrafts(fields: ProjectTypeField[], values: Record<string, unknown>) {
  const drafts = { ...values };
  for (const field of fields) {
    if (field.type === "json" && Object.hasOwn(values, field.key)) {
      drafts[field.key] = JSON.stringify(values[field.key], null, 2);
    }
  }
  return drafts;
}

export function prepareCustomFields(fields: ProjectTypeField[], values: Record<string, unknown>) {
  const result = { ...values };
  for (const field of fields) {
    if (field.type === "boolean") result[field.key] = Boolean(values[field.key]);
    if (field.type === "json" && typeof values[field.key] === "string" && (values[field.key] as string).trim()) {
      try { result[field.key] = JSON.parse(values[field.key] as string); }
      catch { throw new Error(`${field.label}需要有效的 JSON。`); }
    } else if (field.type === "json" && typeof values[field.key] === "string") {
      delete result[field.key];
    }
  }
  return result;
}

export function CustomFields({ fields, values, onChange, novelId }: {
  fields: ProjectTypeField[];
  values: Record<string, unknown>;
  onChange: (next: Record<string, unknown>) => void;
  novelId?: string;
}) {
  const [references, setReferences] = useState<{ id: string; label: string }[]>([]);
  const [referenceError, setReferenceError] = useState("");
  const needsReferences = fields.some(field => field.type === "relation");
  useEffect(() => {
    if (!needsReferences) return;
    setReferenceError("");
    let active = true;
    void api<{ id: string; label: string }[]>(`/project-types/references${novelId ? `?novel_id=${encodeURIComponent(novelId)}` : ""}`)
      .then(items => { if (active) setReferences(items); }).catch(error => { if (active) setReferenceError((error as Error).message); });
    return () => { active = false; };
  }, [needsReferences, novelId]);
  const change = (key: string, value: unknown) => onChange({ ...values, [key]: value });
  return <div className="custom-fields">{fields.map(field => {
    const label = `${field.label}${field.required ? " *" : ""}`;
    const value = values[field.key];
    if (field.type === "boolean") return <label className="project-type-boolean" key={field.key}><input type="checkbox" checked={Boolean(value)} onChange={event => change(field.key, event.target.checked)}/>{label}</label>;
    if (field.type === "multi_select") return <fieldset key={field.key}><legend>{label}</legend><div className="project-type-options">{field.options.map(option => {
      const selected = Array.isArray(value) ? value as string[] : [];
      return <label key={option}><input type="checkbox" checked={selected.includes(option)} onChange={event => change(field.key, event.target.checked ? [...selected, option] : selected.filter(item => item !== option))}/>{option}</label>;
    })}</div></fieldset>;
    if (field.type === "select") return <label key={field.key}>{label}<select required={field.required} value={String(value ?? "")} onChange={event => change(field.key, event.target.value)}><option value="">请选择</option>{field.options.map(option => <option key={option}>{option}</option>)}</select></label>;
    if (field.type === "relation") return <label key={field.key}>{label}<select required={field.required} value={String(value ?? "")} onChange={event => change(field.key, event.target.value)}><option value="">关联作品或当前作品资料</option>{references.map(item => <option value={item.id} key={item.id}>{item.label}</option>)}</select>{referenceError && <small role="alert">{referenceError}</small>}</label>;
    if (field.type === "text" || field.type === "json") return <label key={field.key}>{label}<textarea required={field.required} rows={3} value={typeof value === "object" && value !== null ? JSON.stringify(value, null, 2) : String(value ?? "")} onChange={event => change(field.key, event.target.value)} placeholder={field.type === "json" ? "输入有效 JSON" : ""}/></label>;
    return <label key={field.key}>{label}<input required={field.required} type={field.type === "number" ? "number" : field.type === "date" ? "date" : "text"} step={field.type === "number" ? "any" : undefined} value={String(value ?? "")} onChange={event => change(field.key, field.type === "number" && event.target.value !== "" ? Number(event.target.value) : event.target.value)}/></label>;
  })}</div>;
}
