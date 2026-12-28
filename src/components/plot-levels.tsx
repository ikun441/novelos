"use client";

import { useCallback, useEffect, useId, useRef, useState } from "react";
import { ArrowDown, ArrowUp, Check, ListOrdered, RotateCcw, X } from "lucide-react";
import {
  GlassDialog, GlassDialogClose, GlassDialogContent, GlassDialogDescription, GlassDialogTitle, GlassDialogTrigger,
} from "@/components/liquid-glass/glass-dialog";
import { GlassSelect } from "@/components/liquid-glass/glass-select";
import type { PlotNodeLevel } from "@/lib/api";
import {
  defaultPlotLevels, movePlotLevel, PlotLevelConflict, plotLevelProblem, plotLevelStyles, requestPlotLevels,
  samePlotLevels, type PlotLevel, type PlotLevelConfig,
} from "@/lib/plot-levels";
import "./plot-levels.css";

type LevelProps = { levels: PlotLevel[] | undefined; code: PlotNodeLevel };
type SettingsProps = { novelId: string; saved: PlotLevelConfig | null; onSaved: (config: PlotLevelConfig) => void };

export function PlotLevelBadge({ code, levels }: LevelProps) {
  const level = levels?.find(item => item.code === code);
  return <span className="plot-level-badge" data-style={level?.style ?? "plain"} title={level ? code + " 级 · " + level.name : code + " 级"}>
    <b>{code}</b>{level && <span>{level.name}</span>}
  </span>;
}

export function PlotLevelSelect({ levels, code, onChange }: LevelProps & { onChange: (value: PlotNodeLevel) => void }) {
  const choices = levels ?? defaultPlotLevels();
  const selected = levels?.find(item => item.code === code);
  return <div className="plot-level-select" data-style={selected?.style} title={selected?.name}>
    <GlassSelect label="等级" value={code} density="compact" className="novel-glass-select"
      options={choices.map(item => ({
        value: item.code,
        label: <span className="plot-level-option" data-style={item.style} title={levels && item.name}>
          {levels ? item.code + " · " + item.name : item.code + " 级"}
        </span>,
      }))}
      onValueChange={value => {
        const chosen = choices.find(item => item.code === value);
        if (chosen) onChange(chosen.code);
      }} />
  </div>;
}

export function PlotLevelSettings({ novelId, saved, onSaved }: SettingsProps) {
  const [draft, setDraft] = useState<PlotLevel[] | null>(null);
  const [conflict, setConflict] = useState<number | null>(null);
  const [busy, setBusy] = useState<"loading" | "saving" | "">("loading");
  const [error, setError] = useState("");
  const [note, setNote] = useState("");
  const request = useRef<AbortController | null>(null);
  const problemId = useId();
  const levels = draft ?? saved?.levels ?? [];
  const dirty = !!saved && !samePlotLevels(saved.levels, levels);
  const problem = saved && plotLevelProblem(levels);
  const canSave = dirty && !busy && !problem && conflict === null;

  const load = useCallback(async (after: number | null = null) => {
    if (!novelId) return;
    request.current?.abort();
    const controller = new AbortController();
    request.current = controller;
    setBusy("loading");
    setError("");
    try {
      const config = await requestPlotLevels(novelId, controller.signal);
      if (controller.signal.aborted) return;
      if (after !== null && config.revision <= after) throw new Error("尚未读到新版等级配置。");
      onSaved(config);
    } catch (reason) {
      if (!controller.signal.aborted) setError(reason instanceof Error ? reason.message : "等级配置读取失败。");
    } finally {
      if (!controller.signal.aborted) {
        request.current = null;
        setBusy("");
      }
    }
  }, [novelId, onSaved]);

  useEffect(() => {
    void load();
    return () => request.current?.abort();
  }, [load]);

  function edit(next: PlotLevel[] | null, message = "") {
    setDraft(next);
    setNote(message);
    if (conflict === null) setError("");
  }

  async function save() {
    if (!saved || !canSave || request.current) return;
    const controller = new AbortController();
    request.current = controller;
    setBusy("saving");
    setError("");
    setNote("");
    try {
      const config = await requestPlotLevels(novelId, controller.signal, { revision: saved.revision, levels });
      if (controller.signal.aborted) return;
      onSaved(config);
      edit(null, "本书的节点等级已保存。");
    } catch (reason) {
      if (controller.signal.aborted) return;
      if (reason instanceof PlotLevelConflict) {
        setConflict(saved.revision);
        await load(saved.revision);
      } else setError(reason instanceof Error ? reason.message : "保存失败，请重试。");
    } finally {
      if (!controller.signal.aborted) {
        request.current = null;
        setBusy("");
      }
    }
  }

  const retry = !saved || (conflict !== null && saved.revision === conflict);
  const status = conflict !== null ? " · 冲突" : error ? " · 出错" : dirty ? " · 未保存" : "";
  return <GlassDialog>
    <GlassDialogTrigger asChild>
      <button type="button" className="planning-secondary plot-level-trigger" disabled={!novelId}>
        <ListOrdered size={12} aria-hidden />节点等级{status}
      </button>
    </GlassDialogTrigger>
    <GlassDialogContent className="plot-level-dialog" onKeyDown={event => {
      if ((event.metaKey || event.ctrlKey) && ["z", "y"].includes(event.key.toLowerCase())) event.stopPropagation();
    }}>
      <div className="plot-level-bar">
        <GlassDialogTitle className="plot-level-title">本书节点等级</GlassDialogTitle>
        {saved && <span>r{saved.revision} · {dirty ? "未保存" : saved.revision ? "已保存" : "默认"}</span>}
        <GlassDialogClose className="plot-level-close" aria-label="关闭等级设置"><X size={14} aria-hidden /></GlassDialogClose>
      </div>
      <div className="plot-level-scroll" aria-busy={!!busy}>
        <GlassDialogDescription className="plot-level-help">优先级从高到低。名称限 1–16 个字符。保存只影响本书的展示，不改节点代码、条件或历史。</GlassDialogDescription>
        {saved && <>
          <ol className="plot-level-list">
            {levels.map((level, index) => {
              const invalid = problem?.codes.includes(level.code);
              function change(fields: Partial<Pick<PlotLevel, "name" | "style">>) {
                edit(levels.map(item => item.code === level.code ? { ...item, ...fields } : item));
              }
              return <li key={level.code} className="plot-level-row">
                <span className="plot-level-rank">{index + 1}</span>
                <b className="plot-level-sample" data-style={level.style}>{level.code}</b>
                <input className="story-data-input" value={level.name} disabled={!!busy} aria-label={level.code + " 级名称"}
                  aria-invalid={invalid} aria-describedby={invalid ? problemId : undefined} onChange={event => change({ name: event.target.value })} />
                <GlassSelect label={<span className="sr-only">{level.code} 级样式</span>} density="compact" className="novel-glass-select"
                  disabled={!!busy} value={level.style} options={plotLevelStyles} onValueChange={value => {
                    const option = plotLevelStyles.find(item => item.value === value);
                    if (option) change({ style: option.value });
                  }} />
                <div className="plot-level-arrows">
                  <button type="button" aria-label={"上移 " + level.code + " 级"} disabled={!!busy} aria-disabled={index === 0}
                    onClick={() => index > 0 && edit(movePlotLevel(levels, level.code, -1))}><ArrowUp size={13} aria-hidden /></button>
                  <button type="button" aria-label={"下移 " + level.code + " 级"} disabled={!!busy} aria-disabled={index === levels.length - 1}
                    onClick={() => index < levels.length - 1 && edit(movePlotLevel(levels, level.code, 1))}><ArrowDown size={13} aria-hidden /></button>
                </div>
              </li>;
            })}
          </ol>
          <span className="sr-only" role="status">优先级：{levels.map(level => level.code).join("、")}</span>
          {problem && <p id={problemId} role="alert">{problem.message}</p>}
          {conflict !== null && <div className="plot-level-conflict">
            <p role="alert">保存冲突，已保留你的草稿。{!retry && "请核对新版，保留草稿后仍需手动保存才会覆盖全部五级。"}</p>
            {!retry && <>
              <div className="plot-level-latest">新版 r{saved.revision}：{saved.levels.map(level => (
                <span key={level.code}>{level.code} · {level.name}（{plotLevelStyles.find(option => option.value === level.style)?.label}）</span>
              ))}</div>
              <div className="plot-level-actions">
                <button type="button" onClick={() => { setConflict(null); edit(null, "已采用新版。"); }}>放弃草稿，采用新版</button>
                <button type="button" onClick={() => { setConflict(null); edit(levels, "已保留草稿，保存将以新版为基准。"); }}>保留草稿，继续编辑</button>
              </div>
            </>}
          </div>}
        </>}
        {error && <p role="alert">{error}{draft && " 草稿已保留。"}</p>}
        {retry && !busy && <button type="button" onClick={() => void load(conflict)}>重新读取等级</button>}
        <p role="status">{busy === "loading" ? "正在读取等级…" : busy === "saving" ? "正在保存…" : note}</p>
      </div>
      {saved && <div className="plot-level-actions">
        <button type="button" disabled={!!busy || conflict !== null} onClick={() => edit(defaultPlotLevels(), "已填入默认等级，保存后生效。")}><RotateCcw size={12} aria-hidden />恢复默认</button>
        <button type="button" disabled={!draft || !!busy || conflict !== null} onClick={() => edit(null)}>撤销修改</button>
        <button type="button" className="plot-level-save" disabled={!canSave} onClick={() => void save()}><Check size={13} aria-hidden />保存等级</button>
      </div>}
    </GlassDialogContent>
  </GlassDialog>;
}
