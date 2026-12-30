"use client";

import { useState } from "react";
import { BookOpen, Layers, Trash2, UserRound } from "lucide-react";
import { CreateButton } from "@/components/create-button";
import type { CharacterProfile } from "@/lib/api";

type TextField = Exclude<keyof CharacterProfile, "aliases" | "custom_fields" | "tone">;
type ProfileGroup = {
  section: "基础档案" | "外貌与身份" | "人物弧光";
  title: string;
  eyebrow: string;
  fields: { key: TextField; label: string; limit: number }[];
};

const profileGroups: ProfileGroup[] = [
  { section: "外貌与身份", title: "外貌与身份", eyebrow: "IDENTITY", fields: [
    { key: "role", label: "人物定位", limit: 80 },
    { key: "identity", label: "身份", limit: 1000 },
    { key: "age", label: "年龄", limit: 50 },
    { key: "gender", label: "性别设定", limit: 80 },
    { key: "occupation", label: "职业", limit: 120 },
    { key: "appearance", label: "外貌特征", limit: 2000 },
  ] },
  { section: "外貌与身份", title: "来处与成长", eyebrow: "BACKGROUND", fields: [
    { key: "origin", label: "出身背景", limit: 2000 },
    { key: "family", label: "家庭关系", limit: 2000 },
    { key: "growth", label: "成长经历", limit: 3000 },
    { key: "personality", label: "性格描述", limit: 2000 },
  ] },
  { section: "人物弧光", title: "目标、欲望与矛盾", eyebrow: "MOTIVATION", fields: [
    { key: "core_goal", label: "核心目标", limit: 1000 },
    { key: "external_goal", label: "外在目标", limit: 1000 },
    { key: "core_desire", label: "核心欲望", limit: 1000 },
    { key: "fear", label: "恐惧", limit: 1000 },
    { key: "secret", label: "秘密", limit: 2000 },
    { key: "inner_conflict", label: "内在冲突", limit: 1000 },
    { key: "core_contradiction", label: "核心矛盾", limit: 1000 },
  ] },
  { section: "人物弧光", title: "能力与人物弧光", eyebrow: "CHARACTER ARC", fields: [
    { key: "abilities", label: "能力与特长", limit: 2000 },
    { key: "weaknesses", label: "弱点与限制", limit: 2000 },
    { key: "arc", label: "人物弧光", limit: 2000 },
    { key: "ending", label: "预期结局", limit: 2000 },
  ] },
  { section: "基础档案", title: "声音与认知摘要", eyebrow: "VOICE & KNOWLEDGE", fields: [
    { key: "representative_voice", label: "代表性语气", limit: 1000 },
    { key: "known", label: "已知信息摘要", limit: 2000 },
    { key: "unknown", label: "未知信息摘要", limit: 2000 },
    { key: "notes", label: "作者备注", limit: 6000 },
  ] },
];

export function CharacterProfilePanel({ profile, editing, onUpdate, section }: {
  section: ProfileGroup["section"];
  profile: CharacterProfile;
  editing: boolean;
  onUpdate: <Field extends keyof CharacterProfile>(field: Field, value: CharacterProfile[Field]) => void;
}) {
  const [customName, setCustomName] = useState("");
  const [renaming, setRenaming] = useState<string | null>(null);
  const [newName, setNewName] = useState("");
  const names = Object.keys(profile.custom_fields);
  const nameExists = (name: string, except?: string) => names.some(key => key !== except && key.trim() === name.trim());
  function renameField(from: string) {
    if (!newName.trim() || nameExists(newName, from)) return;
    onUpdate("custom_fields", Object.fromEntries(Object.entries(profile.custom_fields).map(
      ([key, value]) => [key === from ? newName.trim() : key, value],
    )));
    setRenaming(null);
  }

  function addCustomField() {
    const name = customName.trim();
    if (!name || nameExists(name) || names.length >= 100) return;
    onUpdate("custom_fields", { ...profile.custom_fields, [name]: "" });
    setCustomName("");
  }

  return <div className="character-info-grid">
    {section === "基础档案" && <section className="planning-surface">
      <div className="planning-panel-title"><div><span className="planning-eyebrow">NAMES</span><h3>姓名与别名</h3></div><UserRound size={17} /></div>
      <label className="character-form-field"><span>别名 / 称谓（每行一项）</span>{editing
        ? <textarea rows={3} maxLength={4000} value={profile.aliases.join("\n")} onChange={(event) => onUpdate("aliases", event.target.value.split("\n"))} />
        : <p>{profile.aliases.filter(Boolean).join(" · ") || "尚未填写"}</p>}</label>
      <p className="planning-footnote">姓名和简介在上方编辑。可按姓名、别名、身份或职业检索人物。</p>
      <p className="planning-footnote">角色定位、年龄、性别和成长经历在「外貌与身份」中维护。目标、秘密与结局在「人物弧光」中维护。</p>
    </section>}
    {profileGroups.filter(group => group.section === section).map((group) => <section className="planning-surface" key={group.eyebrow}>
      <div className="planning-panel-title"><div><span className="planning-eyebrow">{group.eyebrow}</span><h3>{group.title}</h3></div><BookOpen size={17} /></div>
      <div className="character-profile-fields">{group.fields.map((field) => <label className="character-form-field" key={field.key}>
        <span>{field.label}</span>{editing
          ? field.limit <= 120
            ? <input maxLength={field.limit} value={profile[field.key] ?? ""} onChange={(event) => onUpdate(field.key, event.target.value)} />
            : <textarea rows={2} maxLength={field.limit} value={profile[field.key] ?? ""} onChange={(event) => onUpdate(field.key, event.target.value)} />
          : <p>{profile[field.key] || "尚未填写"}</p>}
      </label>)}</div>
    </section>)}
    {section === "基础档案" && <section className="planning-surface character-extensions">
      <div className="planning-panel-title"><div><span className="planning-eyebrow">CUSTOM FIELDS</span><h3>扩展档案</h3></div><Layers size={17} /></div>
      {Object.entries(profile.custom_fields).map(([name, value]) => <div className="character-custom-field" key={name}>
        <label className="character-form-field"><span>{name}</span>{editing
          ? <textarea rows={2} maxLength={3000} value={value} onChange={(event) => onUpdate("custom_fields", { ...profile.custom_fields, [name]: event.target.value })} />
          : <p>{value || "尚未填写"}</p>}</label>
        {editing && (renaming === name ? <div className="cast-inline">
          <input aria-label={"新名称 · " + name} maxLength={80} value={newName} onChange={event => setNewName(event.target.value)} />
          <button className="planning-secondary" disabled={!newName.trim() || nameExists(newName, name)} onClick={() => renameField(name)}>确认</button>
          <button className="planning-secondary" onClick={() => setRenaming(null)}>取消</button>
        </div> : <button className="planning-secondary" onClick={() => { setRenaming(name); setNewName(name); }}>改名</button>)}
        {editing && <button className="planning-icon-button" aria-label={"移除扩展字段：" + name} onClick={() => {
          const fields = { ...profile.custom_fields };
          delete fields[name];
          onUpdate("custom_fields", fields);
        }}><Trash2 size={14} /></button>}
      </div>)}
      {editing && <div className="character-custom-field">
        <label className="character-form-field"><span>新字段名称</span><input maxLength={80} value={customName} onChange={(event) => setCustomName(event.target.value)} placeholder="例如：随身物品" /></label>
        <CreateButton size="sm" disabled={!customName.trim() || nameExists(customName) || names.length >= 100} onClick={addCustomField}>添加字段</CreateButton>
      </div>}
      {editing && (names.length >= 100 || nameExists(customName)) && <p role="status" className="planning-footnote">{names.length >= 100 ? "最多可添加 100 个字段。" : "已有同名字段，请更换名称。"}</p>}
      {!editing && !names.length && <p className="planning-footnote">编辑档案时可添加自定义资料字段。</p>}
    </section>}
  </div>;
}
