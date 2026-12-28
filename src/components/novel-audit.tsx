"use client";

import { useCallback, useEffect, useId, useRef, useState } from "react";
import { AlertCircle, BookOpen, ChevronDown, Download, FileCheck2, History, RefreshCw, Sparkles } from "lucide-react";
import { api } from "@/lib/api";
import "./novel-audit.css";

type AuditProps = { novelId: string; onNotify: (message: string) => void };
type AuditEvent = {
  id: string;
  action: string;
  target_type: string;
  target_id: string | null;
  created_at: string;
  details: { novel_id: string } & Record<string, unknown>;
};

const pageSize = 30;
const localTime = new Intl.DateTimeFormat("zh-CN", {
  year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit",
  second: "2-digit", hourCycle: "h23",
});

const resources = new Map(Object.entries({
  workflow: "工作流", workflow_run: "工作流运行",
  book_blueprint: "整书蓝图", book_blueprint_run: "蓝图生成任务",
  research_document: "研究资料",
  decision: "创作决策",
  chapter_volumes: "卷结构",
  analysis_report: "分析报告",
  story_branch: "实验分支",
  story_plot_levels: "剧情节点等级",
  novel: "作品", chapter: "章节", entity: "设定", proposal: "提案", run: "协作任务", task: "子任务",
  agent_profile: "智能体", agent_team: "智能体团队", world_map: "世界地图", world_rule_evidence: "规则证据",
  story_event: "故事事件", story_timeline: "时间线", story_plot_line: "情节线", story_plot_node: "情节节点",
  story_plot_edge: "情节连线", foreshadowing: "伏笔",
}));

const actions = new Map(Object.entries({
  "volumes.updated": "保存卷结构与章节归属",
  "story_plot_levels.updated": "保存剧情节点等级",
  "branch.created": "创建实验分支", "branch.forked": "复制实验分支", "branch.edited": "保存实验稿",
  "branch.rebased": "更新分支基线", "branch.merged": "合并所选实验稿到正式作品",
  "report.queued": "提交分析报告", "report.running": "开始分析",
  "report.completed": "分析报告已存档", "report.failed": "分析失败",
  "report.cancelled": "取消分析", "report.interrupted": "分析中断",
  "research.created": "新建研究资料", "research.updated": "修改研究资料", "research.deleted": "删除研究资料",
  "research.citation_added": "添加研究引文", "research.citation_removed": "移除研究引文",
  "decision.created": "记录创作决策", "decision.superseded": "替代原决策", "decision.proposal_recorded": "记录提案决定",
  "novel.saved": "保存作品信息", "chapters.reordered": "调整章节顺序", "chapter.saved": "保存章节",
  "chapter.archive_restored": "从回收站恢复章节", "chapter.version_marked": "标记章节版本",
  "backup.exported": "导出作品备份", "backup.restored": "从备份恢复作品",
  "workflow_run.waiting": "等待工作流审批", "workflow_run.approved": "通过工作流审批", "workflow_run.rejected": "拒绝工作流审批",
  "workflow_run.paused": "暂停工作流", "workflow_run.resumed": "恢复工作流", "workflow_run.retried": "重试工作流",
  "workflow_run.failed": "工作流失败", "workflow_run.interrupted": "工作流中断",
  "blueprint.module_updated": "保存蓝图模块", "blueprint.accepted_all": "批量接受蓝图模块",
  "blueprint.adopted": "按正式蓝图建档", "blueprint.profiles_updated": "更新蓝图 Agent 分工",
  "blueprint.published": "发布正式框架", "blueprint_run.paused": "暂停蓝图生成",
  "blueprint_run.queued": "重新调度蓝图生成", "blueprint_run.running": "恢复蓝图生成",
  "blueprint_run.failed": "蓝图生成失败", "blueprint_run.interrupted": "蓝图生成中断",
  "proposal.created": "提交提案", "proposal.approve": "批准提案", "proposal.reject": "拒绝提案",
  "proposal.revise": "修改后批准提案", "proposal.partial": "部分接受提案", "proposal.applied": "将提案写入章节",
  "proposal.cancel": "取消提案", "proposal.supersede": "以新提案取代原提案",
  "proposal.reanalysis_requested": "记录重新分析请求", "proposal.reanalysis_started": "开始重新分析提案",
  "proposal.reanalysis_completed": "完成提案重新分析",
  "run.applied": "保存协作成果", "run.resumed": "续跑协作任务", "run.task_skipped": "跳过依赖未完成的子任务",
  "run.failed": "协作任务失败", "run.interrupted": "协作任务中断", "task.failed": "子任务失败",
  "task.interrupted": "子任务中断",
  "run.task_failed_continued": "子任务失败后继续协作",
  "character.state_saved": "保存角色状态", "character.state_suggestion_created": "生成角色状态建议",
  "character.state_suggestion_accepted": "采纳角色状态建议", "character.state_suggestion_dismissed": "忽略角色状态建议",
  "story_plot_graph.layout": "整理情节图布局", "story_plot_graph.positions_restored": "恢复情节图布局",
  "story_plot_node.plot_lines_updated": "调整节点所属情节线", "story_plot_edge.deleted_with_node": "随节点删除连线",
  "story_plot_node.duplicated": "复制剧情节点",
  "story_timeline.event_removed": "从时间线移除事件", "story_timeline.events_reordered": "调整时间线事件顺序",
}));

const verbs = new Map(Object.entries({
  created: "创建", updated: "更新", deleted: "删除", restored: "恢复", started: "启动", completed: "完成",
  cancelled: "取消", skipped: "跳过",
}));

function versionLabel(details: AuditEvent["details"]) {
  function number(key: string) {
    const value = details[key];
    return typeof value === "number" && Number.isSafeInteger(value) && value >= 0 ? value : null;
  }
  const base = number("base_revision");
  const source = number("restored_from_revision") ?? number("source_revision");
  const result = number("result_revision") ?? number("revision");
  const target = number("target_revision");
  const count = number("reanalysis_count");
  const published = number("published_revision");
  const from = base ?? source;
  const parts = [];
  if (from !== null && result !== null) parts.push(`版本 ${from} → ${result}`);
  else if (result !== null) parts.push(`版本 ${result}`);
  else if (from !== null) parts.push(`${base !== null ? "基于" : "恢复自"}版本 ${from}`);
  if (target !== null) parts.push(`目标版本 ${target}`);
  if (count !== null) parts.push(`第 ${count} 次请求`);
  if (published !== null) parts.push(`正式快照 r${published}`);
  for (const [key, label] of [["chapter_revision", "章节"], ["rule_revision", "规则"], ["structure_revision", "结构"]]) {
    const revision = number(key);
    if (revision) parts.push(`${label}版本 ${revision}`);
  }
  return parts.join(" · ");
}

function summarize(event: AuditEvent) {
  const { action, target_type: type, target_id: identifier } = event;
  let resource = resources.get(type) ?? "作品资源";
  if (action.startsWith("character.relationship_")) resource = "人物关系";
  else if (action.startsWith("character.knowledge_")) resource = "角色认知";
  else if (action.startsWith("character.appearance_")) resource = "角色出场";
  else if (action.startsWith("character.")) resource = "角色";
  const verb = verbs.get(action.split(/[._]/).pop() ?? "");
  const operation = actions.get(action) ?? (verb ? verb + resource : "其他操作");
  const suffix = identifier?.match(/(?:^|[-_])([a-z0-9]+)$/i)?.[1].slice(-8);
  const date = new Date(event.created_at);
  return {
    id: event.id, createdAt: event.created_at,
    icon: action.startsWith("proposal.") ? FileCheck2 : type === "run" || type === "task" ? Sparkles
      : type === "novel" || type === "chapter" ? BookOpen : History,
    summary: {
      "本地时间": Number.isNaN(date.getTime()) ? "时间未知" : localTime.format(date),
      "操作": operation,
      "资源": type === "novel" ? "当前作品" : suffix ? `${resource} #${suffix}` : resource,
      "版本与进度": versionLabel(event.details),
    },
  };
}

type AuditRow = ReturnType<typeof summarize>;

function exportSummary(rows: AuditRow[]) {
  const data = JSON.stringify(rows.map((row) => row.summary), null, 2);
  const url = URL.createObjectURL(new Blob([data], { type: "application/json;charset=utf-8" }));
  const link = document.createElement("a");
  try {
    link.href = url;
    link.download = `操作记录摘要-${new Date().toISOString().slice(0, 10)}.json`;
    document.body.appendChild(link);
    link.click();
  } finally {
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  }
}

export function NovelAudit({ novelId, onNotify }: AuditProps) {
  if (!novelId.trim()) return <p className="planning-footnote" role="status">请选择作品以查看操作记录。</p>;
  return <AuditList key={novelId} novelId={novelId} onNotify={onNotify} />;
}

function AuditList({ novelId, onNotify }: AuditProps) {
  const headingId = useId();
  const request = useRef<AbortController | null>(null);
  const [rows, setRows] = useState<AuditRow[]>([]);
  const [more, setMore] = useState(false);
  const [loading, setLoading] = useState<"refresh" | "more" | null>("refresh");
  const [error, setError] = useState<"refresh" | "more" | null>(null);

  const load = useCallback(async (cursor?: AuditRow) => {
    request.current?.abort();
    const controller = new AbortController();
    request.current = controller;
    setLoading(cursor ? "more" : "refresh");
    setError(null);
    const params = new URLSearchParams({ novel_id: novelId, limit: String(pageSize + 1) });
    if (cursor) {
      params.set("before", cursor.createdAt);
      params.set("before_id", cursor.id);
    }
    try {
      const page = await api<AuditEvent[]>(`/audit-events?${params}`, { signal: controller.signal });
      if (controller.signal.aborted) return;
      if (!Array.isArray(page) || page.some((event) => event.details?.novel_id !== novelId)) {
        throw new Error("无法确认记录归属");
      }
      const next = page.slice(0, pageSize).map(summarize);
      setRows((previous) => cursor ? [...previous, ...next] : next);
      setMore(page.length > pageSize);
    } catch {
      if (!controller.signal.aborted) setError(cursor ? "more" : "refresh");
    } finally {
      if (!controller.signal.aborted) setLoading(null);
    }
  }, [novelId]);

  useEffect(() => {
    void load();
    return () => request.current?.abort();
  }, [load]);

  function download() {
    try {
      exportSummary(rows);
      onNotify(`已导出当前显示的 ${rows.length} 条操作摘要。`);
    } catch {
      onNotify("导出失败，请检查浏览器下载权限后重试。");
    }
  }

  return (
    <section className="planning-surface novel-audit" aria-labelledby={headingId}>
      <header className="novel-audit-head">
        <div>
          <h3 id={headingId}>操作记录</h3>
          <p role="status">{loading === "refresh" ? "正在读取记录…" : loading === "more" ? "正在加载更早的记录…"
            : `当前作品 · 已显示 ${rows.length} 条 · 本地时间`}</p>
        </div>
        <div className="novel-audit-tools">
          <button className="planning-secondary" type="button" disabled={loading !== null} onClick={() => void load()}>
            <RefreshCw size={14} aria-hidden="true" className={loading === "refresh" ? "novel-audit-spin" : undefined} />刷新
          </button>
          <button className="planning-secondary" type="button" disabled={!rows.length || loading !== null} onClick={download}>
            <Download size={14} aria-hidden="true" />导出脱敏摘要
          </button>
        </div>
      </header>
      {error === "refresh" && <p className="novel-audit-message" role="alert">
        <AlertCircle size={15} aria-hidden="true" />无法读取当前作品的操作记录，请刷新重试。
      </p>}
      {!loading && !error && !rows.length && <p className="novel-audit-message">当前作品暂无操作记录。</p>}
      {rows.length > 0 && <>
        <ol className="novel-audit-list" role="list" aria-busy={loading !== null} aria-label="操作记录，最新在前">
          {rows.map(({ id, createdAt, icon: Icon, summary }) => (
            <li key={id}>
              <span className="novel-audit-icon" aria-hidden="true"><Icon size={16} /></span>
              <div className="novel-audit-action">
                <strong>{summary.操作}</strong>
                <span>{summary.资源}</span>
              </div>
              {summary.版本与进度 && <span className="novel-audit-version">{summary.版本与进度}</span>}
              <time dateTime={createdAt}>{summary.本地时间}</time>
            </li>
          ))}
        </ol>
        <footer className="novel-audit-foot">
          {error === "more" ? <span role="alert">无法加载更早的记录，请重试。</span>
            : <span>仅导出已显示的摘要，不含正文、提示词或密钥。</span>}
          {more ? <button className="planning-secondary" type="button" disabled={loading !== null}
            onClick={() => void load(rows[rows.length - 1])}>
            {loading === "more" ? "正在加载…" : "加载更多"}<ChevronDown size={14} aria-hidden="true" />
          </button> : <span>已显示全部记录</span>}
        </footer>
      </>}
    </section>
  );
}
