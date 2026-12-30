"use client";

import { useEffect, useState } from "react";
import { api, type Chapter, type Entity, type EntityVersion } from "@/lib/api";
import {
  baziPillars, jungFunctions, oceanTraits, type CharacterSection, type CharacterStateRecord,
  type CharacterWorkspaceData,
} from "@/lib/character-workspace";

type Context = {
  workspace: CharacterWorkspaceData;
  chapters: Chapter[];
  entities: Entity[];
  navigate: (section: CharacterSection) => void;
};

export function StateContext({ workspace, draft, navigate, chapters, entities }: Context & { draft: CharacterStateRecord }) {
  const { knowledge, relationships, character, appearances } = workspace;
  const chapterName = (id: string | null) => chapters.find(item => item.id === id)?.title;
  const facts = (kind: "known" | "unknown" | "suspected") =>
    knowledge.filter(item => item.awareness === kind).map(item => item.title).join("、");
  const active = relationships.filter(item => item.status === "active").map(item => {
    const left = item.left_character_id === character.id;
    return [left ? item.right_name : item.left_name, item.relation_type, left ? item.left_perception : item.right_perception].filter(Boolean).join(" · ");
  });
  const upcoming = appearances.filter(item => item.appearance_type === "planned")
    .map(item => [chapterName(item.chapter_id), item.story_time, item.role_in_scene].filter(Boolean).join(" · "));
  const recent = entities.find(item => item.id === draft.recent_event_entity_id)?.name;
  const rows: [string, string | undefined, CharacterSection][] = [
    ["当前已知", facts("known") || character.character_profile?.known, "人物知识边界"],
    ["当前未知", facts("unknown") || character.character_profile?.unknown, "人物知识边界"],
    ["尚在怀疑", facts("suspected"), "人物知识边界"],
    ["当前关系", active.join("，"), "人物关系网络"],
    ["最近事件", recent, "人物时间线"],
    ["下一次预计出场", chapterName(draft.next_appearance_chapter_id) || (upcoming.length === 1 ? upcoming[0] : upcoming.length ? "有多条计划，请选择预计章节" : undefined), "出场记录"],
  ];
  return <div className="cast-facts">
    {rows.map(([label, value, section]) => <button key={label} onClick={() => navigate(section)} title={value || section}>
      <small>{label} ↗</small><span>{value || "尚未记录"}</span>
    </button>)}
  </div>;
}

const domainSections = {
  state: "当前剧情状态", appearance: "出场记录", relationship: "人物关系网络", knowledge: "人物知识边界",
} as const;

export function CharacterHistory({ workspace, chapters, entities, locked, navigate, onRestore }: Context & {
  locked: boolean;
  onRestore: (fields: Partial<Pick<Entity, "name" | "content" | "character_profile" | "jung" | "bazi" | "ocean">>, label: string) => Promise<void>;
}) {
  const { character, history } = workspace;
  const [versions, setVersions] = useState<EntityVersion[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let active = true;
    setLoading(true);
    setError("");
    void api<EntityVersion[]>("/entities/" + character.id + "/versions").then(items => {
      if (active) setVersions(items.filter(item => item.snapshot.kind === "角色"));
    }).catch(() => {
      if (active) setError("无法加载档案历史。");
    }).finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [character.id, character.revision, attempt]);
  const chapter = (id: unknown) => chapters.find(item => item.id === id)?.title;
  const entity = (id: unknown) => entities.find(item => item.id === id)?.name;
  return <section className="planning-surface cast-history">
    <div className="planning-panel-title"><div><span className="planning-eyebrow">REVISION HISTORY</span><h3>历史修改记录</h3></div>
      <span className="planning-chip">当前档案 v{character.revision}</span>
    </div>
    <p className="planning-footnote">分项恢复只替换所选资料。状态、认知、出场和关系可在各自分区恢复。</p>
    {loading ? <p className="planning-empty">读取历史版本…</p> : error ?
      <button className="planning-secondary" onClick={() => setAttempt(value => value + 1)}>{error}重试</button>
      : !versions.length && <p className="planning-empty">修改并保存人物档案后，可在此回看历史版本。</p>}
    {versions.map(({ id, snapshot, revision, created_at }) => {
      const { character_profile: profile, name, content, jung, bazi, ocean } = snapshot;
      return <details key={id} className="cast-row">
        <summary>档案 v{revision} · {name} · {new Date(created_at).toLocaleString()}</summary>
        <p>{content}</p>
        <p>{[profile?.role, profile?.identity, profile?.core_goal ?? profile?.external_goal, profile?.arc, profile?.ending].filter(Boolean).join(" · ")}</p>
        {profile && <div className="cast-profile-preview">{Object.entries(profile.custom_fields ?? {}).map(([field, value]) =>
          <small key={field}>{field} · {value}</small>)}</div>}
        <button className="planning-secondary" disabled={locked} onClick={() => void onRestore({ name, content, character_profile: profile ?? null }, "姓名、简介和档案")}>恢复档案</button>
        <h4>荣格八维</h4>
        {jungFunctions.map(({ key, name: label }) => {
          const item = jung?.functions?.[key];
          if (!item) return null;
          return <p key={key}><b>{key} · {label}</b> {[item.strength ?? "未记录", item.description, item.preference, item.evidence, item.notes].filter(value => value === 0 || value).join(" · ")}</p>;
        })}
        <p>{[jung?.preference, jung?.notes].filter(Boolean).join(" · ") || "无整体偏好或备注"}</p>
        <button className="planning-secondary" disabled={locked || !("jung" in snapshot)} onClick={() => void onRestore({ jung: jung ?? null }, "荣格八维")}>恢复八维</button>
        <h4>大五人格</h4>
        {oceanTraits.map(({ key, name: label }) => {
          const item = ocean?.[key];
          if (!item) return null;
          return <p key={key}><b>{label}</b> {[item.score ?? "未记录", item.description, item.behavior, item.evidence, chapter(item.chapter_id)].filter(value => value === 0 || value).join(" · ")}</p>;
        })}
        <p>{ocean?.notes}</p>
        <button className="planning-secondary" disabled={locked || !("ocean" in snapshot)} onClick={() => void onRestore({ ocean: ocean ?? null }, "大五人格")}>恢复大五</button>
        <h4>生辰记录</h4>
        {bazi ? <>
          <p>{[bazi.calendar, bazi.birthDate, bazi.birthTime || "时刻不详", bazi.timeZone, bazi.notes].filter(Boolean).join(" · ")}</p>
          <p>{baziPillars.map(({ key, label }) => {
            const pillar = bazi.pillars?.[key];
            return [label, pillar?.stem, pillar?.branch, pillar?.tenGod].filter(Boolean).join(" ");
          }).join(" · ")}</p>
          <p>{Object.entries(bazi.elements ?? {}).map(([key, value]) => key + (value ?? "—")).join(" · ")}</p>
        </> : <p>无出生记录</p>}
        <button className="planning-secondary" disabled={locked || !("bazi" in snapshot)} onClick={() => void onRestore({ bazi: bazi ?? null }, "生辰记录")}>恢复生辰</button>
      </details>;
    })}
    <h4>状态、认知、出场与关系 · {history.length}</h4>
    {history.map(item => {
      const record = item.snapshot;
      const section = domainSections[item.record_type];
      const details = [
        chapter(record.trigger_chapter_id ?? record.chapter_id ?? record.source_chapter_id),
        entity(record.recent_event_entity_id ?? record.event_entity_id), record.story_time,
        record.title, record.description, record.summary, record.role_in_scene,
        entity(record.location_entity_id), entity(record.faction_entity_id), record.action, record.goal, record.mental_state,
        entity(record.left_character_id), record.relation_type, entity(record.right_character_id),
        record.left_perception, record.right_perception, item.reason,
      ].filter(value => typeof value === "string" && value);
      return <article key={item.id} className="character-history-row"><div>
        <strong>{section} · v{item.revision}</strong><small>{new Date(item.created_at).toLocaleString()}</small>
        <p>{details.join(" · ")}</p>
      </div><button className="planning-secondary" onClick={() => navigate(section)}>前往{section}</button></article>;
    })}
  </section>;
}
