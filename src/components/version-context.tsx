"use client";

import { useEffect, useState, type Dispatch, type SetStateAction } from "react";
import { GlassSelect } from "@/components/liquid-glass/glass-select";
import { api, type ChapterVersionOption, type ChapterVersionOptions, type RunContextOptions, type RunContextPreview } from "@/lib/api";
import type { RunContextDraft } from "@/lib/research-context";
import { checkVersionPage, onlyVersions, versionLimit, versionPageSize } from "@/lib/version-context";
import "./research-context.css";

type Props = {
  novelId: string;
  chapters?: RunContextOptions["available"]["chapters"];
  recipients: string[];
  draft: RunContextDraft;
  setDraft: Dispatch<SetStateAction<RunContextDraft>>;
  preview?: RunContextPreview;
  issue?: string;
  disabled: boolean;
};

type Listing = { key: string; page?: ChapterVersionOptions; error?: string };

export function VersionContext({ novelId, chapters, recipients, draft, setDraft, preview, issue, disabled }: Props) {
  const [open, setOpen] = useState(false);
  const [chapterId, setChapterId] = useState("");
  const [offset, setOffset] = useState(0);
  const [generation, setGeneration] = useState(0);
  const [listing, setListing] = useState<Listing>();
  const [labels, setLabels] = useState<Record<string, string>>({});
  const chapter = chapters?.find(item => item.id === chapterId);
  const chapterRevision = chapter?.revision;
  const chosen = draft.chapter_versions ?? [];
  const canBrowse = open && !!novelId && !!recipients.length;
  const key = JSON.stringify([novelId, chapterId, chapterRevision, offset, generation]);
  const current = listing?.key === key ? listing : undefined;
  const page = current?.page;
  const onlySelected = draft.mode === "selected" && !draft.chapter_ids.length && !draft.entity_ids.length &&
    !draft.decision_ids.length && !draft.plot_line_ids.length && !draft.time_range && !draft.world_map && !draft.researchChoices.length;

  useEffect(() => {
    if (!canBrowse || !chapterId || chapterRevision === undefined) return;
    const controller = new AbortController();
    const endpoint = "/novels/" + encodeURIComponent(novelId) + "/chapters/" + encodeURIComponent(chapterId) + "/version-options";
    void api<ChapterVersionOptions>(endpoint + "?offset=" + offset + "&limit=" + versionPageSize, { signal: controller.signal }).then(result => {
      checkVersionPage(result, chapterId, offset);
      if (!controller.signal.aborted) setListing({ key, page: result });
    }).catch((error: unknown) => {
      if (!controller.signal.aborted) setListing({ key, error: error instanceof Error ? error.message : "无法读取历史版本。" });
    });
    return () => controller.abort();
  }, [canBrowse, chapterId, chapterRevision, key, novelId, offset]);

  function remove(id: string) {
    setDraft(previous => ({ ...previous, chapter_versions: previous.chapter_versions?.filter(item => item.id !== id) ?? [] }));
  }

  function toggle(option: ChapterVersionOption) {
    if (chosen.some(item => item.id === option.id)) { remove(option.id); return; }
    if (!recipients.length || chosen.length >= versionLimit) return;
    const { id, chapter_id, revision, title } = option;
    setLabels(previous => ({ ...previous, [id]: title }));
    setDraft(previous => {
      const existing = previous.chapter_versions ?? [];
      return existing.length >= versionLimit || existing.some(item => item.id === id) ? previous : {
        ...previous, chapter_versions: [...existing, { id, chapter_id, revision }],
      };
    });
  }

  return <details className="research-context" onToggle={event => {
    setOpen(event.currentTarget.open);
    if (event.currentTarget.open) setGeneration(value => value + 1);
  }}>
    <summary>章节历史 · {chosen.length} / {versionLimit} 版已选
      {chosen.length > 0 && <span>{issue ? " · 需核对" : " · 将发送给：" + recipients.join("、")}</span>}
    </summary>
    <p className="agent-context-hint">旧稿须逐版勾选，只附标题、修订号和正文，不附作者标记或修订备注。选择整本作品也不会自动附带旧稿。</p>
    {!recipients.length ? <p className="agent-context-hint">请先为参与角色选择有可用模型且获准读取「章节历史 · 指定旧稿」的档案。</p> :
      !chosen.length && <p className="agent-context-hint">获准接收的档案：{recipients.join("、")}</p>}
    {chosen.length > 0 && <div className="research-context-selected">
      <div className="agent-context-list-heading">
        <strong>本轮已选旧稿</strong>
        <button type="button" className="planning-secondary" disabled={disabled}
          onClick={() => setDraft(previous => ({ ...previous, chapter_versions: [] }))}>清空章节历史</button>
      </div>
      <ul aria-label="本轮已选历史版本">{chosen.map(item => {
        const label = preview?.selected.find(source => source.type === "chapter_version" && source.id === item.id)?.title || labels[item.id] || "旧稿";
        return <li key={item.id}><span>{label}</span><small>r{item.revision}</small>
          <button type="button" className="planning-secondary" aria-label={"移除旧稿「" + label + "」r" + item.revision}
            disabled={disabled} onClick={() => remove(item.id)}>移除</button></li>;
      })}</ul>
      {issue && <p className="agent-context-error" role="alert">{issue}</p>}
      <div className="research-context-scope">
        {onlySelected ? <span>只附旧稿，不附现稿。作品资料仍按权限提供。</span> : <>
          <span>仅选历史版本将清除章节现稿及其他取材；作品资料权限及另附图片不变。</span>
          <button type="button" className="planning-secondary" disabled={disabled} onClick={() => setDraft(onlyVersions)}>仅选历史版本</button>
        </>}
      </div>
    </div>}
    {canBrowse && <>
      <div className="research-context-filters">
        <GlassSelect density="compact" className="novel-glass-select" label={<span className="sr-only">选择旧稿所属章节</span>}
          value={chapter?.id ?? null} placeholder={chapters?.length ? "选择旧稿所属章节" : "暂无章节"}
          options={(chapters ?? []).map(item => ({ value: item.id, label: (item.position + 1) + " · " + item.title }))}
          disabled={disabled || !chapters?.length} onValueChange={value => { setChapterId(value ?? ""); setOffset(0); }} />
        {!!chapter && <button type="button" className="planning-secondary" disabled={disabled}
          onClick={() => { setOffset(0); setGeneration(value => value + 1); }}>刷新版本</button>}
      </div>
      {chapter && <>
        <div className="agent-context-checklist agent-context-entities" role="group" aria-label="选择章节历史版本" aria-busy={!current}>
          {current?.error ? <p className="agent-context-error" role="alert">{current.error}</p> : !page ?
            <p className="agent-context-hint" role="status">正在载入章节历史…</p> : !page.items.length ?
              <p className="agent-context-hint">本页没有历史修订。</p> : page.items.map(item => {
                const checked = chosen.some(selected => selected.id === item.id);
                return <label key={item.id}><input type="checkbox" checked={checked}
                  disabled={disabled || (!checked && chosen.length >= versionLimit)} onChange={() => toggle(item)} />
                <span>{item.title || "未命名旧稿"}</span><small>r{item.revision}</small></label>;
              })}
        </div>
        {(offset > 0 || (page && page.total > versionPageSize)) && <div className="story-context-actions">
          <button type="button" className="planning-secondary" disabled={disabled || offset === 0}
            onClick={() => setOffset(value => value - versionPageSize)}>上一页</button>
          <span>第 {offset / versionPageSize + 1} 页</span>
          <button type="button" className="planning-secondary" disabled={disabled || !page || offset + versionPageSize >= page.total}
            onClick={() => setOffset(value => value + versionPageSize)}>下一页</button>
        </div>}
      </>}
    </>}
  </details>;
}
