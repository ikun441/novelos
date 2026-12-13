"use client";

import { useEffect, useState } from "react";
import { Archive, Check, Loader2, Pencil, Plus, Trash2, X } from "lucide-react";
import { api, ProjectType, ProjectTypeField } from "@/lib/api";

const emptyField = { key: "", label: "", type: "string" as ProjectTypeField["type"], required: false, options: [] as string[] };

export function ProjectTypeManager({ notify }: { notify: (text: string, error?: boolean) => void }) {
  const [types, setTypes] = useState<ProjectType[]>([]);
  const [editing, setEditing] = useState<ProjectType | null>(null);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [fields, setFields] = useState<ProjectTypeField[]>([]);
  const [field, setField] = useState(emptyField);
  const [busy, setBusy] = useState(false);
  const [fieldError, setFieldError] = useState("");
  const [showArchived, setShowArchived] = useState(false);
  async function load() {
    setTypes(await api<ProjectType[]>(`/project-types${showArchived ? "?include_archived=true" : ""}`));
  }
  useEffect(() => { void load().catch(error => notify((error as Error).message, true)); }, [showArchived]);

  function reset() { setEditing(null); setName(""); setDescription(""); setFields([]); setField(emptyField); }
  function startEdit(item: ProjectType) {
    setEditing(item); setName(item.name); setDescription(item.description); setFields(item.fields); setField(emptyField);
  }
  async function save() {
    if (!name.trim()) return;
    setBusy(true);
    try {
      await api<ProjectType>(editing?.id ? `/project-types/${editing.id}` : "/project-types", {
        method: editing?.id ? "PUT" : "POST",
        body: JSON.stringify({ name, description, fields, ...(editing?.id ? { revision: editing.revision } : {}) }),
      });
      await load(); reset(); notify(editing?.id ? "作品模板已更新。" : "作品模板已创建。");
    } catch (error) { notify((error as Error).message, true); }
    finally { setBusy(false); }
  }
  async function archive(item: ProjectType) {
    setBusy(true);
    try { await api(`/project-types/${item.id}`, { method: "PATCH", body: JSON.stringify({ archived: !item.archived, revision: item.revision }) }); await load(); notify(item.archived ? "模板已恢复。" : "模板已归档，既有作品数据仍会保留。"); }
    catch (error) { notify((error as Error).message, true); }
    finally { setBusy(false); }
  }
  async function addField() {
    const key = field.key.trim(); const label = field.label.trim();
    if (!key || !label || !/^[a-z][a-z0-9_]*$/.test(key)) { setFieldError("字段标识须以小写字母开头，仅使用小写字母、数字和下划线。"); return; }
    if (fields.some(item => item.key === key)) { setFieldError("字段标识已存在，请使用不同标识。"); return; }
    const options = field.options.map(value => value.trim()).filter(Boolean);
    if (["select", "multi_select"].includes(field.type) && !options.length) { setFieldError("请为选择字段提供至少一个选项。"); return; }
    setFields([...fields, { ...field, key, label, options }]); setField(emptyField); setFieldError("");
  }

  return <div className="project-type-manager">
    <div className="project-type-toolbar">
      <div><strong>作品模板</strong><span>定义作品资料与字段结构，创作题材在作品设置中选择。</span></div>
      <button type="button" className="quiet-button" onClick={() => setShowArchived(!showArchived)}><Archive size={14}/>{showArchived ? "查看启用模板" : "查看已归档"}</button>
    </div>
    {editing ? <section className="project-type-editor">
      <div className="project-type-editor-head"><strong>{editing.id ? "编辑作品模板" : "新建作品模板"}</strong><button type="button" className="icon-button" aria-label="取消编辑" onClick={reset}><X size={15}/></button></div>
      <label>模板名称<input maxLength={60} value={name} onChange={event => setName(event.target.value)} placeholder="例如：推理案件档案"/></label>
      <label>模板说明<textarea rows={2} maxLength={500} value={description} onChange={event => setDescription(event.target.value)} placeholder="描述适用的创作形式"/></label>
      <div className="project-type-field-list"><strong>自定义字段 · {fields.length}/40</strong>
        {fields.map(item => <div className="project-type-field-row" key={item.key}><span>{item.label}<small>{item.key} · {item.type}{item.required ? " · 必填" : ""}</small></span><button type="button" className="icon-button" aria-label={`移除${item.label}`} onClick={() => setFields(fields.filter(value => value.key !== item.key))}><Trash2 size={13}/></button></div>)}
      </div>
      <div className="project-type-new-field">
        <label>字段名<input value={field.label} onChange={event => setField({ ...field, label: event.target.value, key: field.key || event.target.value.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_|_$/g, "") })} placeholder="案件名称"/></label>
        <label>字段标识<input value={field.key} onChange={event => setField({ ...field, key: event.target.value })} placeholder="case_name"/></label>
        <div className="form-two-col">
          <label>类型<select value={field.type} onChange={event => setField({ ...field, type: event.target.value as ProjectTypeField["type"], options: [] })}>{[["string","短文本"],["text","长文本"],["number","数字"],["boolean","开关"],["date","日期"],["select","单选"],["multi_select","多选"],["relation","关联"],["json","JSON"]].map(([value,label]) => <option key={value} value={value}>{label}</option>)}</select></label>
          <label className="project-type-required"><input type="checkbox" checked={field.required} onChange={event => setField({ ...field, required: event.target.checked })}/>必填</label>
        </div>
        {["select", "multi_select"].includes(field.type) && <label>选项（使用英文逗号分隔）<input value={field.options.join(",")} onChange={event => setField({ ...field, options: event.target.value.split(",") })} placeholder="证据,嫌疑人,线索"/></label>}
        {fieldError && <p className="form-error" role="alert">{fieldError}</p>}
        <button type="button" className="outline-button" disabled={fields.length >= 40 || !field.key || !field.label} onClick={() => void addField()}><Plus size={14}/>添加字段</button>
      </div>
      <div className="project-type-editor-actions"><button type="button" className="quiet-button" onClick={reset}>取消</button><button type="button" className="outline-button" disabled={busy} onClick={() => void save()}>{busy ? <Loader2 size={14} className="spin"/> : <Check size={14}/>}保存模板</button></div>
    </section> : <>
      <div className="project-type-list">{types.filter(item => showArchived ? item.archived : !item.archived).map(item => <article className={`project-type-card ${item.archived ? "is-archived" : ""}`} key={item.id}>
        <div className="project-type-card-mark">{item.name.slice(0,1)}</div><div className="project-type-card-copy"><strong>{item.name}{item.builtin && <small>内置</small>}</strong><span>{item.description || "暂无说明"}</span><small>{item.fields.length} 个自定义字段{item.archived ? " · 已归档" : ""}</small></div>
        {!item.builtin && <div className="project-type-card-actions"><button type="button" className="icon-button" aria-label={`编辑${item.name}`} onClick={() => startEdit(item)}><Pencil size={14}/></button><button type="button" className="icon-button" aria-label={`${item.archived ? "恢复" : "归档"}${item.name}`} disabled={busy} onClick={() => void archive(item)}><Archive size={14}/></button></div>}
      </article>)}</div>
      {!showArchived && <button type="button" className="outline-button project-type-add" onClick={() => { reset(); setEditing({ id: "", name: "", description: "", fields: [], revision: 0, archived: false, builtin: false }); }}><Plus size={15}/>创建自定义模板</button>}
    </>}
  </div>;
}
