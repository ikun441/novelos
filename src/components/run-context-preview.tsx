"use client";

import { useEffect, useState } from "react";
import { api, formatNumber, type RunContextOptions, type RunContextPreview, type RunContextSelection } from "@/lib/api";

type Directory = RunContextOptions["available"];
type PreviewState = {
  novelId: string;
  selection: RunContextSelection;
  available?: Directory;
  preview?: RunContextPreview;
  issue?: string;
};

export function useContextPreview(novelId: string, selection: RunContextSelection) {
  const [state, setState] = useState<PreviewState>();
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    const path = "/novels/" + encodeURIComponent(novelId);
    async function refresh() {
      try {
        const result = await api<RunContextOptions>(path + "/context-preview", {
          method: "POST", body: JSON.stringify(selection), signal,
        });
        if (!signal.aborted) setState({ novelId, selection, ...result });
      } catch (error) {
        if (signal.aborted) return;
        const issue = error instanceof Error ? error.message : "暂时无法读取上下文预览。";
        const available = await api<Directory>(path + "/context-options", { signal }).catch(() => undefined);
        if (!signal.aborted) setState(previous => ({
          novelId, selection, issue, available: available ?? (previous?.novelId === novelId ? previous.available : undefined),
        }));
      }
    }
    const timer = window.setTimeout(() => void refresh(), 120);
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [novelId, selection]);
  const sameBook = state?.novelId === novelId ? state : undefined;
  const current = sameBook?.selection === selection ? sameBook : undefined;
  return { available: sameBook?.available, preview: current?.preview, issue: current?.issue, loading: !current };
}

export function ContextPreview({ preview, issue, refresh, reset }: {
  preview?: RunContextPreview;
  issue?: string;
  refresh: () => void;
  reset: () => void;
}) {
  const selected = preview?.selected ?? [];
  return <div className="agent-context-preview" aria-live="polite">
    {issue ? <strong className="agent-context-error" role="alert">{issue}</strong> : !preview ?
      <span>正在核对作品内资料与上下文容量…</span> : <>
        <div><strong>已选择 {selected.length} 项</strong><span>{formatNumber(preview.chars)} 字符 · 估算 {formatNumber(preview.estimated_tokens)} tokens</span></div>
        <p>各角色只接收获准的资料，以下为权限过滤前的合计。</p>
        <p>{selected.slice(0, 8).map(item => item.source).join("、")}</p>
        {selected.length > 8 && <details>
          <summary>查看其余 {selected.length - 8} 项来源</summary>
          <p>{selected.slice(8).map(item => item.source).join("、")}</p>
        </details>}
        {preview.excluded_count > 0 && <details open={preview.excluded_capacity_count > 0}>
          <summary>未选或超出容量 {preview.excluded_count} 项{preview.excluded_capacity_count > 0 && " · 超限 " + preview.excluded_capacity_count + " 项"}</summary>
          <div className="agent-context-overflow">{preview.excluded.map(item => <span key={item.type + "-" + item.id}>{item.source} · {item.reason}</span>)}
            {preview.exclusion_list_truncated && <span>仅展示前 {preview.excluded.length} 项</span>}
          </div>
        </details>}
        {!preview.can_run && <strong className="agent-context-error">减少所选内容后才能启动。</strong>}
      </>}
    {(issue || preview) && <div className="story-context-actions">
      <button type="button" className="planning-secondary" onClick={refresh}>刷新预览</button>
      {issue && <button type="button" className="planning-secondary" onClick={reset}>重置为当前章节</button>}
    </div>}
  </div>;
}
