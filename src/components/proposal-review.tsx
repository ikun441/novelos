"use client";

import { Check, FileText, RefreshCw } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { ProposalComparison } from "@/components/proposal-comparison";
import { api, type ProposalDetail } from "@/lib/api";

type ReviewProps = {
  novelId: string;
  proposalId: string;
  onNotify: (message: string) => void;
  onComplete: (replacementId?: string) => void;
  onBusy: (busy: boolean) => void;
  onDirty: (dirty: boolean) => void;
  pinned: boolean;
  full: boolean;
  onPin: () => void;
};

type ReviewSession = { reading: AbortController | null };

function targetName(detail: ProposalDetail) {
  const label = { chapter: "章节正文", character: "人物简介", world: "世界设定" }[detail.target_type];
  return label + " · " + detail.target_title;
}

const decisions = {
  approve: "已批准", revise: "已修改后批准", partial: "已部分接受", reject: "已拒绝",
  cancel: "已取消", supersede: "已由新提案取代",
};
const reviewStatuses: Record<string, string> = {
  queued: "排队中", running: "分析中", interrupted: "服务中断", completed: "已完成",
  failed: "分析失败", cancelled: "已取消",
};

export function ProposalPin({ novelId, proposalId, onRemove, onSelect, selected }: Pick<ReviewProps, "novelId" | "proposalId"> & {
  onRemove: () => void;
  onSelect: () => void;
  selected: boolean;
}) {
  const [detail, setDetail] = useState<ProposalDetail | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    const controller = new AbortController();
    void api<ProposalDetail>("/novels/" + encodeURIComponent(novelId) + "/proposals/" + encodeURIComponent(proposalId), { signal: controller.signal })
      .then(setDetail).catch((failure) => { if (!controller.signal.aborted) setError((failure as Error).message); });
    return () => controller.abort();
  }, [novelId, proposalId]);
  return <article data-selected={selected}>
    <div><strong>{detail?.title ?? (error || "载入中…")}</strong><button className="planning-icon-button" aria-label={"移除对照 " + (detail?.title ?? "")} onClick={onRemove}>×</button></div>
    {detail && <><small>{targetName(detail)} · v{detail.base_revision} · {detail.agent_name}</small>
      <pre tabIndex={0}>{detail.suggested_content}</pre>
      <button className="planning-secondary" disabled={selected} onClick={onSelect}>{selected ? "正在审阅" : "切换到此项"}</button></>}
  </article>;
}

export function ProposalReview({ novelId, proposalId, onComplete, onNotify, onBusy, onDirty, pinned, full, onPin }: ReviewProps) {
  const [proposal, setProposal] = useState<ProposalDetail | null>(null);
  const [edit, setEdit] = useState<string | null>(null);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const session = useRef<ReviewSession | null>(null);
  const path = "/proposals/" + encodeURIComponent(proposalId);
  const refresh = useCallback(async () => {
    const active = session.current;
    if (!active || active.reading) return;
    const controller = new AbortController();
    active.reading = controller;
    try {
      const detail = await api<ProposalDetail>("/novels/" + encodeURIComponent(novelId) + path, { signal: controller.signal });
      if (controller.signal.aborted) return;
      setProposal(detail);
      setError("");
    } catch (failure) {
      if (!controller.signal.aborted) setError((failure as Error).message);
    } finally {
      if (active.reading === controller) active.reading = null;
    }
  }, [novelId, path]);
  useEffect(() => {
    const active: ReviewSession = { reading: null };
    session.current = active;
    void refresh();
    return () => {
      session.current = null;
      active.reading?.abort();
    };
  }, [refresh]);
  const dirty = proposal?.status === "pending" && ((edit !== null && edit !== proposal.suggested_content) || !!reason.trim());
  useEffect(() => { onDirty(dirty); }, [dirty, onDirty]);
  const review = proposal?.reanalysis;
  const running = review?.status === "queued" || review?.status === "running";
  useEffect(() => {
    if (!running || busy || error) return;
    const timer = window.setTimeout(() => void refresh(), 1500);
    return () => window.clearTimeout(timer);
  }, [running, busy, error, proposal, refresh]);

  if (!proposal) return <div className="proposal-empty-state" role="status">{error || "正在载入提案…"}
    {error && <button className="planning-secondary" onClick={() => void refresh()}>重试</button>}</div>;
  const pending = proposal.status === "pending";
  const value = pending ? edit ?? proposal.suggested_content : proposal.accepted_content ?? proposal.suggested_content;
  const modified = value !== proposal.suggested_content;
  const chapter = proposal.target_type === "chapter";
  const limit = chapter ? 200000 : 20000;
  const unavailable = proposal.archived || proposal.category_changed;
  const locked = busy || !!error || !pending || proposal.is_stale || running || !!unavailable;
  const invalid = locked || !value.trim() || value === proposal.original_content || Array.from(value).length > limit;
  const target = { novel_id: novelId, target_revision: proposal.current_revision };

  async function send(endpoint: string, data: object, message: string, action: "refresh" | "replace" | "finish") {
    const active = session.current;
    if (!active || busy) return;
    active.reading?.abort();
    active.reading = null;
    setBusy(true);
    onBusy(true);
    try {
      const result = await api<{ id: string; status?: string }>(endpoint, { method: "POST", body: JSON.stringify(data) });
      if (session.current !== active) return;
      onNotify(endpoint.endsWith("/cancel") && result.status !== "cancelled" ? "复核任务状态已更新。" : message);
      if (action === "refresh") {
        await refresh();
        if (session.current === active) setReason("");
      } else {
        onComplete(action === "replace" ? result.id : undefined);
      }
    } catch (failure) {
      if (session.current !== active) return;
      onNotify((failure as Error).message);
      await refresh();
    } finally {
      setBusy(false);
      onBusy(false);
    }
  }
  function approve(decision: "approve" | "partial" | "revise") {
    if (!proposal || invalid || (decision === "approve") === modified) return;
    void send(path + "/decision", {
      decision, target_revision: proposal.base_revision, reason: reason.trim(),
      content: decision === "approve" ? undefined : value,
    }, "已保存本项审批，目标内容已生成新版本。", "finish");
  }

  return <>
    <div className="proposal-detail-head"><div>
      <span className="planning-eyebrow">{targetName(proposal)} · {proposal.agent_name}</span>
      <h2>{proposal.title}</h2>
      <span className="planning-chip">原稿 v{proposal.base_revision} · 当前 v{proposal.current_revision ?? "不可用"}</span>
    </div><div className="proposal-detail-tools">
      <button className="planning-secondary" disabled={!pinned && full} onClick={onPin}>{pinned ? "移出对照" : full ? "对照已满" : "加入对照"}</button>
      <button className="planning-icon-button" aria-label="刷新当前提案" disabled={busy} onClick={() => void refresh()}><RefreshCw size={15} /></button></div></div>
    {error && <p role="alert" className="proposal-conflict-note">{error} 请刷新后重试。</p>}
    <p className="proposal-summary">{proposal.reason || "未附加修改说明。"}</p>
    {!chapter && <p className="planning-footnote">仅替换{proposal.target_type === "character" ? "人物简介" : "设定说明"}，不改动名称、状态、档案、关系或备注。
      {proposal.entity_kind === "世界规则" && "规则将生成新版本，原有章节依据需重新核对。"}</p>}
    {pending && (unavailable || proposal.is_stale) && <p className="proposal-conflict-note" role="alert">
      {unavailable ? "目标已归档或类别发生变化，无法批准或复核。可拒绝或取消此提案。" :
        "目标已有新版本。请核对当前稿，或基于当前版本重新分析。旧建议已锁定。"}</p>}
    <div className="diff-heading"><span>{chapter ? "正文差异" : "说明差异"}</span><small>来源任务 · {proposal.task_id}</small></div>
    <ProposalComparison limit={limit} original={proposal.original_content} suggested={proposal.suggested_content} current={proposal.current_content}
      value={value} onChange={setEdit} disabled={locked} />
    <div className="proposal-evidence"><FileText size={14} /><span><strong>依据证据</strong>
      {proposal.evidence.length ? proposal.evidence.map((item, index) => <details key={index}>
        <summary>{item.label}</summary><small>{item.source_id}</small>{item.excerpt && <p>{item.excerpt}</p>}
      </details>) : <small>未附加结构化证据</small>}</span></div>
    {review && <section className="proposal-followup" aria-label="重新分析结果">
      <div className="planning-panel-title"><h3>复核稿 · v{review.target_revision}</h3><span className="planning-chip" role="status">{reviewStatuses[review.status] ?? review.status}</span></div>
      {review.error && <p className="planning-footnote">{review.error}</p>}
      {review.output && <details><summary>查看复核稿</summary><pre>{review.output}</pre></details>}
      {pending && review.status === "completed" && (review.target_revision !== proposal.current_revision ?
        <p className="planning-footnote">复核期间目标已发生变化，请基于当前版本再次分析。</p> :
        <button className="planning-secondary" disabled={busy || unavailable || !!error || !review.output?.trim()} onClick={() => {
          if (window.confirm("将用复核稿创建一项新的待审提案，原提案标记为已取代。未提交的手改稿将丢失，作品原文保持不变。")) {
            void send(path + "/reanalyses/" + review.run_id + "/replacement", target, "复核稿已加入待审阅，作品内容未修改。", "replace");
          }
        }}>用复核稿创建替代提案</button>)}
      {review.status === "interrupted" && pending && !unavailable && review.target_revision === proposal.current_revision &&
        <button className="planning-secondary" disabled={busy} onClick={() => {
          if (window.confirm("将重新请求模型，可能产生额外用量。继续恢复复核任务？")) void send("/runs/" + review.run_id + "/resume", { novel_id: novelId, confirm_retry: true }, "复核任务已恢复。", "refresh");
        }}>恢复复核任务</button>}
      {running && <button className="planning-secondary" disabled={busy} onClick={() => void send("/runs/" + review.run_id + "/cancel", {}, "已取消复核任务。", "refresh")}>取消复核任务</button>}
    </section>}
    {pending ? <>
      <label className="proposal-decision-note">处理说明（拒绝或取消时必填，也可填写复核要求）
        <textarea value={reason} disabled={busy} onChange={(event) => setReason(event.target.value)} rows={2} maxLength={4000} placeholder="记录审批依据或希望 Agent 复核的问题…" />
      </label>
      <div className="proposal-actions">
        <button className="planning-secondary" disabled={busy || running || !!error || !reason.trim()} onClick={() => void send(path + "/actions", { decision: "reject", reason }, "提案已拒绝。", "finish")}>拒绝</button>
        <button className="planning-secondary" disabled={busy || running || !!error || !reason.trim()} onClick={() => {
          if (window.confirm("取消此提案并保留记录？不会修改作品。")) void send(path + "/actions", { decision: "cancel", reason }, "提案已取消。", "finish");
        }}>取消提案</button>
        <button className="planning-secondary" disabled={busy || running || unavailable || !!error || !proposal.current_revision || (!chapter && !proposal.agent_profile_id)} onClick={() => {
          if (window.confirm(`将${chapter ? "当前章节" : "目标名称、类别与当前说明"}、原提案建议和处理说明发送给来源 Agent 的模型进行复核，可能产生模型用量。不会提交手改稿或修改正式内容。继续？`)) {
            void send(path + "/reanalyses", { ...target, reason }, "已启动复核任务。", "refresh");
          }
        }}>重新分析</button>
        {modified ? <>
          <button className="planning-secondary" disabled={invalid} onClick={() => approve("partial")}>部分接受</button>
          <button className="planning-primary" disabled={invalid} onClick={() => approve("revise")}><Check size={14} />修改后批准</button>
        </> : <button className="planning-primary" disabled={invalid} onClick={() => approve("approve")}><Check size={14} />批准并生成新版本</button>}
      </div>
      {!chapter && !proposal.agent_profile_id && <p className="planning-footnote">该任务没有可用的来源档案。请选用已授权档案新建协作后再复核。</p>}
      {value === proposal.original_content && <p className="planning-footnote">最终稿与原文相同，无需写入新版本。</p>}
    </> : <p className="planning-footnote">{decisions[proposal.decision_type as keyof typeof decisions] ?? "已处理"}　{proposal.decision_reason}</p>}
  </>;
}
