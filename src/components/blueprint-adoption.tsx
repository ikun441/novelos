"use client";

import { BookCheck, ChevronDown, RefreshCw } from "lucide-react";
import { useCallback, useEffect, useId, useRef, useState } from "react";
import { GlassButton } from "@/components/liquid-glass/glass-button";
import {
  ADOPTION_LIMIT, ADOPTION_POLICY, RELATION_DETAILS, AdoptionConflict, adoptionGuidance, adoptionHeading, readAdoption,
  type AdoptionChange, type AdoptionItem, type AdoptionPreview,
} from "@/lib/blueprint-adoption";
import type { Blueprint } from "@/lib/blueprint-draft";
import "./blueprint-adoption.css";

type Props = {
  item: Blueprint;
  locked: boolean;
  active: boolean;
  refresh: number;
  onReload: () => void;
  onRequest: (change: AdoptionChange) => void;
};

export function BlueprintAdoption({ item, locked, active, refresh, onReload, onRequest }: Props) {
  const [opened, setOpened] = useState(false);
  const [retry, setRetry] = useState(0);
  const resyncing = useRef(false);
  const onConflict = useCallback(() => {
    if (resyncing.current) return;
    resyncing.current = true;
    onReload();
  }, [onReload]);
  const onReady = useCallback(() => { resyncing.current = false; }, []);
  if (!item.published) return null;
  const version = JSON.stringify([item.novel_id, item.id, item.revision, item.published.revision, refresh, retry]);

  return <details className="bp-card bp-fold bp-adoption" onToggle={event => {
    if (event.currentTarget.open) setOpened(true);
  }}>
    <summary>逐项建档 · 正式快照 r{item.published.revision} <small>仅新增到本书</small></summary>
    {opened && <div className="bp-source">
      <div className="bp-bar">
        <small>{ADOPTION_POLICY}</small>
        <button className="bp-btn" type="button" disabled={locked} onClick={() => {
          resyncing.current = false;
          setRetry(previous => previous + 1);
        }}><RefreshCw size={13} />刷新建档列表</button>
      </div>
      {active && <p className="bp-warning" role="status">当前有生成任务，结束后才能确认建档。</p>}
      <AdoptionList key={version} item={item} locked={locked || active} onRequest={onRequest}
        onConflict={onConflict} onReady={onReady} />
    </div>}
  </details>;
}

function AdoptionList({ item, locked, onRequest, onConflict, onReady }: Pick<Props, "item" | "locked" | "onRequest"> & {
  onConflict: () => void;
  onReady: () => void;
}) {
  const [source] = useState(item);
  const [preview, setPreview] = useState<AdoptionPreview | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    async function read() {
      try {
        const response = await readAdoption(source, signal);
        if (signal.aborted) return;
        setPreview(response);
        onReady();
      } catch (reason) {
        if (signal.aborted) return;
        setError(reason instanceof Error ? reason.message : "无法读取建档列表，请刷新重试。");
        if (reason instanceof AdoptionConflict) onConflict();
      }
    }
    void read();
    return () => controller.abort();
  }, [source, onConflict, onReady]);

  if (error) return <p className="bp-banner bp-danger" role="alert">{error}</p>;
  if (!preview) return <small role="status">正在读取正式快照的建档列表…</small>;
  return <AdoptionChoices preview={preview} locked={locked} onRequest={onRequest} />;
}

export function AdoptionChoices({ preview, locked, onRequest }: Pick<Props, "locked" | "onRequest"> & {
  preview: AdoptionPreview;
}) {
  const [keys, setKeys] = useState<string[]>([]);
  const available = preview.items.filter(entry => entry.blocked === null).length;
  const guidance = adoptionGuidance(preview.items);
  const full = keys.length >= ADOPTION_LIMIT;
  return <>
    {!!preview.warnings.length && <ul className="bp-banner bp-warning bp-adoption-warnings" aria-label="未导入内容">
      {preview.warnings.map((warning, index) => <li key={index}>{warning}</li>)}
    </ul>}
    {guidance.length === 1 && <small>{guidance[0]}</small>}
    {guidance.length > 1 && <details className="bp-fold">
      <summary>分批建档顺序与说明</summary>
      {guidance.map(rule => <small key={rule}>{rule}</small>)}
    </details>}
    {!preview.items.length ? <p className="bp-banner" role="status">
      正式快照中没有可建档条目。请用「## 分类｜名称」分隔设定、地图、人物、剧情线、节点、连线、故事事件、时间线、伏笔、分卷、章节或章节分配，核对后重新发布。
    </p> : <>
      <div className="bp-adoption-list" role="group" aria-label="选择要新增的条目">
        {preview.items.map(entry => {
          const checked = keys.includes(entry.key);
          return <AdoptionRow key={entry.key} entry={entry} checked={checked}
            disabled={locked || entry.blocked !== null || (full && !checked)}
            onCheck={next => setKeys(previous => {
              if (!next) return previous.filter(key => key !== entry.key);
              if (locked || entry.blocked !== null || previous.length >= ADOPTION_LIMIT || previous.includes(entry.key)) return previous;
              return [...previous, entry.key];
            })} />;
        })}
      </div>
      <div className="bp-bar bp-rule">
        <small role="status">{available ? "已选 " + keys.length + " / " + ADOPTION_LIMIT + " · 可选 " + available + " 项" : "所有条目均无法建档，请核对冲突原因。"}
          {full && " · 已达单次上限，请分批建档。"}</small>
        <div className="bp-tools">
          <button className="bp-btn" type="button" disabled={locked || !keys.length} onClick={() => setKeys([])}>清空勾选</button>
          <GlassButton size="sm" material="tinted" className="glass-primary" icon={<BookCheck size={14} />} iconPosition="start"
            disabled={locked || !keys.length} onClick={() => onRequest({ kind: "adoption", preview, keys })}>为所选项建档</GlassButton>
        </div>
      </div>
    </>}
  </>;
}

function detailFields(entry: AdoptionItem) {
  if (entry.kind === "章节分配") return Object.entries(entry.fields);
  if (entry.stage === "chapters") return entry.fields.摘要 ? [["摘要", entry.fields.摘要]] : [];
  if (entry.kind === "伏笔") {
    return Object.entries(entry.fields).filter(([label]) => label === "埋设章节" || label.startsWith("关联"));
  }
  if (entry.kind === "故事事件") {
    return Object.entries(entry.fields).filter(([label]) => !["世界时间", "顺序", "叙事模式", "说明"].includes(label));
  }
  if (entry.kind === "时间线") return [["事件顺序", entry.fields.事件.split("、").join(" → ")]];
  if (entry.kind === "地图" || entry.kind === "剧情节点") return [];
  if (entry.kind === "剧情连线") return entry.fields.条件说明 ? [["条件说明", entry.fields.条件说明]] : [];
  if (entry.kind !== "人物关系") return Object.entries(entry.fields);
  return RELATION_DETAILS.filter(field => Object.hasOwn(entry.fields, field)).map(field => [field, entry.fields[field]]);
}

function AdoptionRow({ entry, checked, disabled, onCheck }: {
  entry: AdoptionItem; checked: boolean; disabled: boolean; onCheck: (next: boolean) => void;
}) {
  const id = useId();
  const [expanded, setExpanded] = useState(false);
  const { label, title, detail } = adoptionHeading(entry);
  const fields = detailFields(entry);
  return <div className="bp-adoption-row">
    <label>
      <input type="checkbox" disabled={disabled} checked={checked} aria-describedby={entry.blocked ? id + "-reason" : undefined}
        onChange={event => onCheck(event.target.checked)} />
      <span className="bp-state">{label}</span>
      <span className="bp-adoption-heading"><strong>{title}</strong>{detail && <small>{detail}</small>}</span>
    </label>
    <button className="bp-link" type="button" aria-expanded={expanded} aria-controls={id} aria-label={"条目原文：" + title}
      onClick={() => setExpanded(previous => !previous)}>条目原文<ChevronDown size={13} /></button>
    {entry.blocked !== null && <p id={id + "-reason"} className="bp-warning">不可建档：{entry.blocked}</p>}
    {!!fields.length && <dl tabIndex={0} aria-label={title + "的建档字段"}>{fields.map(([label, value]) => <div key={label}>
      <dt>{label}</dt><dd>{value}</dd>
    </div>)}</dl>}
    <p className="bp-plain" id={id} hidden={!expanded} tabIndex={0}>{entry.content}</p>
  </div>;
}
