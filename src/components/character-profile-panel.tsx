"use client";

import { useState } from "react";
import { BookOpen, Layers, Trash2, UserRound } from "lucide-react";
import { CreateButton } from "@/components/create-button";
import type { CharacterProfile } from "@/lib/api";

type TextField = Exclude<keyof CharacterProfile, "aliases" | "custom_fields" | "tone">;
type ProfileGroup = {
  title: string;
  eyebrow: string;
  fields: { key: TextField; label: string; limit: number }[];
};

const profileGroups: ProfileGroup[] = [
  { title: "外貌与身份", eyebrow: "IDENTITY", fields: [
    { key: "role", label: "人物身份", limit: 80 },
    { key: "age", label: "年龄", limit: 50 },
    { key: "gender", label: "性别", limit: 80 },
    { key: "occupation", label: "职业", limit: 120 },
    { key: "appearance", label: "外貌特征", limit: 2000 },
  ] },
  { title: "来处与成长", eyebrow: "BACKGROUND", fields: [
    { key: "origin", label: "出身背景", limit: 2000 },
    { key: "family", label: "家庭关系", limit: 2000 },
    { key: "growth", label: "成长经历", limit: 3000 },
    { key: "personality", label: "性格底色", limit: 2000 },
  ] },
  { title: "欲望与矛盾", eyebrow: "MOTIVATION", fields: [
    { key: "external_goal", label: "外在目标", limit: 1000 },
    { key: "core_desire", label: "核心欲望", limit: 1000 },
    { key: "fear", label: "恐惧", limit: 1000 },
    { key: "secret", label: "秘密", limit: 2000 },
    { key: "inner_conflict", label: "内在冲突", limit: 1000 },
    { key: "core_contradiction", label: "核心矛盾", limit: 1000 },
  ] },
  { title: "能力与人物弧光", eyebrow: "CHARACTER ARC", fields: [
    { key: "abilities", label: "能力与特长", limit: 2000 },
    { key: "weaknesses", label: "弱点与限制", limit: 2000 },
    { key: "arc", label: "人物弧光", limit: 2000 },
    { key: "ending", label: "预期结局", limit: 2000 },
  ] },
  { title: "声音与认知摘要", eyebrow: "VOICE & KNOWLEDGE", fields: [
    { key: "representative_voice", label: "代表性语气", limit: 1000 },
    { key: "known", label: "已知信息摘要", limit: 2000 },
    { key: "unknown", label: "未知信息摘要", limit: 2000 },
    { key: "notes", label: "作者备注", limit: 6000 },
  ] },
];

export function CharacterProfilePanel({ profile, editing, onUpdate }: {
  profile: CharacterProfile;
  editing: boolean;
  onUpdate: <Field extends keyof CharacterProfile>(field: Field, value: CharacterProfile[Field]) => void;
}) {
  const [customName, setCustomName] = useState("");
  const nameExists = Object.prototype.hasOwnProperty.call(profile.custom_fields, customName.trim());

  function addCustomField() {
    const name = customName.trim();
    if (!name || nameExists || Object.keys(profile.custom_fields).length >= 100) return;
    onUpdate("custom_fields", { ...profile.custom_fields, [name]: "" });
    setCustomName("");
  }

  return <div className="character-info-grid">
    <section className="planning-surface">
      <div className="planning-panel-title"><div><span className="planning-eyebrow">NAMES</span><h3>姓名与别名</h3></div><UserRound size={17} /></div>
      <label className="character-form-field"><span>别名 / 称谓（每行一项）</span>{editing
        ? <textarea rows={3} maxLength={4000} value={profile.aliases.join("\n")} onChange={(event) => onUpdate("aliases", event.target.value.split("\n").slice(0, 50))} />
        : <p>{profile.aliases.filter(Boolean).join(" · ") || "尚未填写"}</p>}</label>
      <p className="planning-footnote">心理模型描述长期倾向；状态时间线记录短期心理与剧情变化，两者独立保存。</p>
    </section>
    {profileGroups.map((group) => <section className="planning-surface" key={group.eyebrow}>
      <div className="planning-panel-title"><div><span className="planning-eyebrow">{group.eyebrow}</span><h3>{group.title}</h3></div><BookOpen size={17} /></div>
      <div className="character-profile-fields">{group.fields.map((field) => <label className="character-form-field" key={field.key}>
        <span>{field.label}</span>{editing
          ? field.limit <= 120
            ? <input maxLength={field.limit} value={profile[field.key]} onChange={(event) => onUpdate(field.key, event.target.value)} />
            : <textarea rows={2} maxLength={field.limit} value={profile[field.key]} onChange={(event) => onUpdate(field.key, event.target.value)} />
          : <p>{profile[field.key] || "尚未填写"}</p>}
      </label>)}</div>
    </section>)}
    <section className="planning-surface">
      <div className="planning-panel-title"><div><span className="planning-eyebrow">CUSTOM FIELDS</span><h3>扩展档案</h3></div><Layers size={17} /></div>
      {Object.entries(profile.custom_fields).map(([name, value]) => <div className="character-custom-field" key={name}>
        <label className="character-form-field"><span>{name}</span>{editing
          ? <textarea rows={2} maxLength={3000} value={value} onChange={(event) => onUpdate("custom_fields", { ...profile.custom_fields, [name]: event.target.value })} />
          : <p>{value || "尚未填写"}</p>}</label>
        {editing && <button className="planning-icon-button" aria-label={"移除扩展字段：" + name} onClick={() => {
          const fields = { ...profile.custom_fields };
          delete fields[name];
          onUpdate("custom_fields", fields);
        }}><Trash2 size={14} /></button>}
      </div>)}
      {editing && <div className="character-custom-field">
        <label className="character-form-field"><span>新字段名称</span><input maxLength={80} value={customName} onChange={(event) => setCustomName(event.target.value)} placeholder="例如：随身物品" /></label>
        <CreateButton size="sm" disabled={!customName.trim() || nameExists || Object.keys(profile.custom_fields).length >= 100} onClick={addCustomField}>添加字段</CreateButton>
      </div>}
      {!editing && !Object.keys(profile.custom_fields).length && <p className="planning-footnote">编辑档案时可添加自定义资料字段。</p>}
    </section>
  </div>;
}
