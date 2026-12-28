"use client";

import { Save } from "lucide-react";
import { GlassButton } from "@/components/liquid-glass/glass-button";
import { GlassSelect } from "@/components/liquid-glass/glass-select";
import {
  STAGES, assignmentConflict, assignmentUpdateProblem, rebaseAssignments, stageLabels,
  type AssignmentEdit, type Blueprint, type Profile,
} from "@/lib/blueprint-draft";
import "./blueprint-assignments.css";

type Assignments = Blueprint["profiles"];

function profileName(profile: Profile) {
  return profile.name + (profile.novel_id === null ? " · 全局" : " · 本书");
}

export function assignmentSummary(values: Assignments, profiles: Profile[] | null) {
  return STAGES.map(stage => {
    const assigned = values[stage];
    const profile = profiles?.find(entry => entry.id === assigned);
    const label = profile ? profileName(profile) : assigned ? "档案不可用（" + assigned + "）" : "未分配";
    return stageLabels[stage] + "：" + label;
  }).join("\n");
}

export function AssignmentFields({ values, profiles, disabled, onChange, hint, title = "阶段分工" }: {
  values: Assignments;
  profiles: Profile[] | null;
  disabled: boolean;
  onChange: (values: Assignments) => void;
  hint: string;
  title?: string;
}) {
  const options = (profiles ?? []).map(profile => {
    const label = profileName(profile);
    return { value: profile.id, label: <span className="bp-choice" title={label}>{label}</span> };
  });
  const available = new Set(options.map(entry => entry.value));
  const count = new Set(STAGES.map(stage => values[stage]).filter(value => available.has(value))).size;
  return <div className="bp-assignments">
    <div className="bp-bar bp-wide"><strong>{title}</strong><small>已选 {count} 位 · 至少 2 位</small></div>
    {STAGES.map((stage, index) => {
      const assigned = values[stage];
      const missing = !!assigned && !available.has(assigned);
      return <GlassSelect key={stage} density="compact" className="novel-glass-select"
        label={(index + 1) + " · " + stageLabels[stage] + (stage === "concept" ? "（主编）" : "")}
        options={options} value={missing ? null : assigned || null} disabled={disabled || !options.length}
        placeholder={missing ? "档案已不可用，请重新选择" : options.length ? "选择已启用档案" : "暂无可用档案"}
        onValueChange={value => {
          if (!disabled && value && available.has(value)) onChange({ ...values, [stage]: value });
        }} />;
    })}
    <small className="bp-wide" role="status">{hint}</small>
  </div>;
}

export function AssignmentPanel({ item, edit, profiles, locked, active, update, cancel, onRequest }: {
  item: Blueprint;
  edit: AssignmentEdit;
  profiles: Profile[] | null;
  locked: boolean;
  active: boolean;
  update: (next: AssignmentEdit) => void;
  cancel: () => void;
  onRequest: (next: AssignmentEdit) => void;
}) {
  const conflict = assignmentConflict(item, edit);
  const problem = assignmentUpdateProblem(item, edit, profiles);
  return <section className="bp-card bp-reassign" aria-label="重新分配 Agent">
    {conflict && <div className="bp-banner bp-warning" role="alert">
      <span>蓝图已更新至 r{item.revision}。请核对服务器分工；保留本地改动时，未改的阶段将采用新版。</span>
      <button type="button" className="bp-btn" disabled={locked || active}
        onClick={() => update(rebaseAssignments(edit, item))}>保留改动，按新版核对</button>
      <p className="bp-assignment-summary" tabIndex={0}>{assignmentSummary(item.profiles, profiles)}</p>
    </div>}
    <AssignmentFields title={"重新分配 Agent · r" + edit.revision} values={edit.profiles} profiles={profiles}
      disabled={locked || active || conflict} onChange={values => update({ ...edit, profiles: values })}
      hint={problem || "六个阶段均已分配，请核对后保存。"} />
    <div className="bp-bar bp-rule">
      <small>只更新分工，不会自动生成。保存或取消后可继续修订和发布。</small>
      <div className="bp-tools">
        <button type="button" className="bp-btn" onClick={cancel}>取消分工修改</button>
        <GlassButton className="glass-primary" size="sm" material="tinted" icon={<Save size={13} />} iconPosition="start"
          disabled={locked || active || !!problem} onClick={() => onRequest(edit)}>保存分工</GlassButton>
      </div>
    </div>
  </section>;
}
