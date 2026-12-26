"use client";

import { ArrowDown, ArrowUp, ChevronDown, Crown, Pencil, RefreshCw, Trash2, Users, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { CreateButton } from "@/components/create-button";
import { GlassButton } from "@/components/liquid-glass/glass-button";
import {
  GlassDialog, GlassDialogClose, GlassDialogContent, GlassDialogDescription,
  GlassDialogFooter, GlassDialogTitle, GlassDialogTrigger,
} from "@/components/liquid-glass/glass-dialog";
import { GlassSelect } from "@/components/liquid-glass/glass-select";
import { GlassTabs } from "@/components/liquid-glass/glass-tabs";
import { api, type AgentTeam } from "@/lib/api";
import {
  moveTeamMember, removeTeamMember, TEAM_MEMBER_LIMIT, teamDraft, teamPayload, teamSchedule,
  type AgentTeamDraft,
} from "@/lib/agent-team-draft";
import "./agent-team-manager.css";

type ManagerProps = { novelId: string; onNotify: (message: string) => void };
type Profile = { id: string; novel_id: string | null; name: string; role: string; enabled: boolean };
type Catalog = { teams: AgentTeam[]; profiles: Profile[] };
type Member = AgentTeamDraft["members"][number];

function optionLabel(text: string) {
  return <span className="team-manager-choice" title={text}>{text}</span>;
}

export function AgentTeamManager({ novelId, onNotify }: ManagerProps) {
  if (!novelId.trim()) return <p className="team-manager-hint" role="status">选择作品后即可管理团队。</p>;
  return <TeamWorkspace key={novelId} novelId={novelId} onNotify={onNotify} />;
}

function TeamWorkspace({ novelId, onNotify }: ManagerProps) {
  const scope = `novel_id=${encodeURIComponent(novelId)}`;
  const [catalog, setCatalog] = useState<Catalog | null>(null);
  const [selectedId, setSelectedId] = useState("");
  const [draft, setDraft] = useState<AgentTeamDraft | null>(null);
  const [busy, setBusy] = useState<"load" | "save" | "delete" | null>("load");
  const [error, setError] = useState("");
  const [conflict, setConflict] = useState("");
  const request = useRef<AbortController | null>(null);
  const panel = useRef<HTMLFormElement>(null);
  const roster = useRef<HTMLDivElement>(null);
  const editing = !!draft;
  const wasEditing = useRef(false);

  useEffect(() => {
    if (wasEditing.current && !editing) {
      const target = panel.current?.querySelector("h3") ?? roster.current?.querySelector("button");
      target?.focus();
    }
    wasEditing.current = editing;
  }, [editing]);

  const load = useCallback(async (keepAsNew = false) => {
    request.current?.abort();
    const controller = new AbortController();
    request.current = controller;
    const { signal } = controller;
    setBusy("load");
    setError("");
    try {
      const [teams, profiles] = await Promise.all([
        api<AgentTeam[]>(`/agent-studio/teams?${scope}`, { signal }),
        api<Profile[]>(`/agent-studio/agents?${scope}`, { signal }),
      ]);
      if (signal.aborted) return;
      const scoped = teams.filter(team => team.novel_id === novelId);
      const scopedProfiles = profiles.filter(profile => profile.novel_id === null || profile.novel_id === novelId);
      setCatalog({ teams: scoped, profiles: scopedProfiles });
      setSelectedId(previous => scoped.some(team => team.id === previous) ? previous : scoped[0]?.id ?? "");
      setDraft(previous => {
        if (!keepAsNew || !previous) return null;
        const members = previous.members.map(member => {
          const profile = scopedProfiles.find(item => item.id === member.profile_id);
          return profile ? { ...member, name: profile.name, role: profile.role } : member;
        });
        return { ...previous, source: null, members };
      });
      setConflict("");
    } catch (reason) {
      if (!signal.aborted) setError(reason instanceof Error ? reason.message : "团队列表加载失败，请重试。");
    } finally {
      if (!signal.aborted) {
        request.current = null;
        setBusy(null);
      }
    }
  }, [novelId, scope]);

  useEffect(() => {
    void load();
    return () => request.current?.abort();
  }, [load]);

  const { teams, profiles } = catalog ?? { teams: [], profiles: [] };
  const selected = teams.find(team => team.id === selectedId);
  const team = draft ?? (selected && teamDraft(selected));
  const members = team?.members ?? [];
  const joined = new Set(members.map(member => member.profile_id));
  const available = profiles.filter(profile => !joined.has(profile.id));
  const canAdd = available.some(profile => profile.enabled);
  const byId = new Map(profiles.map(profile => [profile.id, profile]));
  const missing = members.some(member => !byId.has(member.profile_id));
  const disabled = members.some(member => byId.get(member.profile_id)?.enabled === false);
  const schedule = team && teamSchedule(team);
  const invalid = !team?.name.trim() || missing || !!schedule?.error;
  const locked = !!busy || !!conflict;

  function edit(next: AgentTeamDraft | null) {
    setDraft(next);
    setError("");
  }

  function addMember(id: string | null) {
    const profile = available.find(item => item.id === id);
    if (!draft || !profile?.enabled || members.length >= TEAM_MEMBER_LIMIT) return;
    const member = { profile_id: profile.id, name: profile.name, role: profile.role, responsibility: "", depends_on: [] };
    edit({ ...draft, members: [...members, member] });
  }

  async function persist(action: "save" | "delete") {
    if (!catalog || !team || locked || request.current) return;
    const deleting = action === "delete";
    const { source } = team;
    if (deleting && (!source || draft)) return;
    if (!deleting && (!draft || invalid)) return;
    const controller = new AbortController();
    request.current = controller;
    const { signal } = controller;
    setBusy(action);
    setError("");
    try {
      const path = source ? `/${encodeURIComponent(source.id)}?${scope}` : "";
      const query = deleting && source ? `&revision=${source.revision}` : "";
      const response = await fetch(`/api/agent-studio/teams${path}${query}`, {
        method: deleting ? "DELETE" : source ? "PUT" : "POST",
        signal,
        headers: { "Content-Type": "application/json" },
        body: deleting ? undefined : JSON.stringify(teamPayload(novelId, team)),
      });
      if (signal.aborted) return;
      if (source && (response.status === 409 || response.status === 404)) {
        setConflict(response.status === 409 ? "团队已在其他窗口更新。" : "当前作品中已找不到这个团队。");
        return;
      }
      if (!response.ok) {
        const problem = await response.json().catch(() => null);
        const message = problem?.error?.message ?? problem?.detail;
        throw new Error(typeof message === "string" ? message : "操作失败，请检查团队配置后重试。");
      }
      const saved: AgentTeam | null = deleting ? null : await response.json();
      if (signal.aborted) return;
      const others = teams.filter(item => item.id !== source?.id);
      setCatalog({ profiles, teams: saved ? [saved, ...others] : others });
      setSelectedId(saved?.id ?? others[0]?.id ?? "");
      setDraft(null);
      onNotify(deleting ? "团队已删除，Agent 档案不受影响。" : source ? "团队配置已保存。" : "团队已创建。");
    } catch (reason) {
      if (!signal.aborted) setError(reason instanceof Error ? reason.message : "操作失败，请重试。");
    } finally {
      if (!signal.aborted) {
        request.current = null;
        setBusy(null);
      }
    }
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (draft) void persist("save");
  }

  return (
    <section className="team-manager" aria-label="Agent 团队管理" aria-busy={!!busy}>
      {error && <div className="team-manager-message" role="alert">
        <span>{error}</span>
        {!draft && !conflict && <button type="button" className="team-manager-btn" disabled={!!busy} onClick={() => void load()}>重新加载</button>}
      </div>}
      {conflict && <div className="team-manager-message" role="alert">
        <span>{conflict}{draft ? "修改仍在草稿中，未覆盖其他版本。" : "请刷新列表，核对后再删除。"}</span>
        {draft && <button type="button" className="team-manager-btn" disabled={!!busy} onClick={() => void load(true)}>保留为新团队草稿</button>}
        <button type="button" className="team-manager-btn" disabled={!!busy} onClick={() => void load()}>{draft ? "放弃修改并重新加载" : "刷新列表"}</button>
      </div>}
      {busy === "load" && <p role="status" className="team-manager-hint">正在加载团队和 Agent 档案…</p>}
      {catalog && <div className="team-manager-layout">
        <div className="team-manager-roster" ref={roster}>
          <div className="team-manager-bar">
            <CreateButton size="sm" disabled={locked || !!draft} onClick={() => edit(teamDraft())}>新建团队</CreateButton>
            <button type="button" className="team-manager-btn" aria-label="刷新团队和 Agent 档案" title="刷新" disabled={locked || !!draft} onClick={() => void load()}><RefreshCw size={14} /></button>
          </div>
          {!!teams.length && <div inert={locked || !!draft}>
            <GlassTabs<string>
              aria-label="团队列表" orientation="vertical" size="sm"
              className="workbench-glass-tabs team-manager-tabs" highlightClassName="workbench-glass-highlight"
              value={draft && !draft.source ? null : selectedId}
              onValueChange={id => { setSelectedId(id); setError(""); }}
              options={teams.map(item => {
                const leader = item.members.find(member => member.profile_id === item.leader_profile_id);
                const summary = `${item.members.length} 位成员 · ${leader ? `负责人 ${leader.name}` : "未指定负责人"}`;
                return {
                  value: item.id, "aria-label": `${item.name}，${summary}`,
                  label: <span className="team-manager-option" title={`${item.name}，${summary}`}>
                    <Users size={16} aria-hidden />
                    <span><strong>{item.name}</strong><small>{summary}</small></span>
                  </span>,
                };
              })}
            />
          </div>}
          {draft && !!teams.length && <p className="team-manager-hint">保存或取消编辑后可切换团队。</p>}
        </div>
        {!team ? <div className="team-manager-panel team-manager-empty">
          <Users size={23} aria-hidden />
          <strong>这部作品还没有团队</strong>
          <p>{profiles.some(profile => profile.enabled) ? "新建团队，安排成员的分工和执行顺序。" : "请先在 Agent 档案中创建或启用成员。"}</p>
        </div> : <form className="team-manager-panel" ref={panel} onSubmit={submit}>
          <div className="team-manager-bar">
            <div className="team-manager-heading">
              {draft ? <strong>{draft.source ? "编辑团队" : "新建团队"}</strong> : <h3 tabIndex={-1}>{team.name}</h3>}
              {team.source && <small>版本 {team.source.revision}</small>}
            </div>
            {draft ? <div className="team-manager-actions">
              <button className="team-manager-btn" type="button" disabled={locked} onClick={() => edit(null)}>取消编辑</button>
              <GlassButton type="submit" material="tinted" className="glass-primary" size="sm" disabled={locked || invalid}>
                {busy === "save" ? "保存中…" : draft.source ? "保存修改" : "创建团队"}
              </GlassButton>
            </div> : <div className="team-manager-actions">
              <button className="team-manager-btn" type="button" disabled={locked} onClick={() => edit(team)}><Pencil size={13} aria-hidden />编辑团队</button>
              <GlassDialog alert>
                <GlassDialogTrigger asChild>
                  <button className="team-manager-btn team-manager-danger" type="button" disabled={locked}><Trash2 size={13} aria-hidden />{busy === "delete" ? "删除中…" : "删除团队"}</button>
                </GlassDialogTrigger>
                <GlassDialogContent className="team-manager-confirm">
                  <GlassDialogTitle>删除「{team.name}」？</GlassDialogTitle>
                  <GlassDialogDescription>团队分工和依赖关系将被永久删除，成员的 Agent 档案仍会保留。</GlassDialogDescription>
                  <GlassDialogFooter>
                    <GlassDialogClose>取消</GlassDialogClose>
                    <GlassDialogClose variant="destructive" onClick={() => void persist("delete")}>确认删除</GlassDialogClose>
                  </GlassDialogFooter>
                </GlassDialogContent>
              </GlassDialog>
            </div>}
          </div>
          {draft ? <div className="team-manager-fields">
            <label>团队名称
              <input autoFocus required maxLength={120} value={draft.name} disabled={!!busy} placeholder="例如：章节创作组"
                aria-invalid={!!draft.name && !draft.name.trim()} onChange={event => edit({ ...draft, name: event.target.value })} />
              {!!draft.name && !draft.name.trim() && <span role="alert">名称不能只包含空格。</span>}
            </label>
            <GlassSelect label="负责人" density="compact" className="novel-glass-select"
              disabled={!!busy || !members.length} value={draft.leader_profile_id ?? "__none__"}
              options={[{ value: "__none__", label: "暂不指定" }, ...members.map((member, index) => ({ value: member.profile_id, label: optionLabel(`${index + 1} · ${member.name}`) }))]}
              onValueChange={id => edit({ ...draft, leader_profile_id: id === "__none__" ? null : id })} />
            <label>团队说明（选填）
              <textarea rows={2} maxLength={2000} disabled={!!busy} value={draft.description} placeholder="这个团队要完成什么？" onChange={event => edit({ ...draft, description: event.target.value })} />
            </label>
          </div> : team.description && <p className="team-manager-copy">{team.description}</p>}
          <div className="team-manager-bar">
            <strong>成员分工 <small>{members.length} / {TEAM_MEMBER_LIMIT}</small></strong>
            {draft && <GlassSelect label={<span className="sr-only">添加团队成员</span>} density="compact" className="novel-glass-select team-manager-add"
              key={members.length} defaultValue={null} onValueChange={addMember} disabled={!!busy || members.length >= TEAM_MEMBER_LIMIT || !canAdd}
              placeholder={members.length >= TEAM_MEMBER_LIMIT ? "已达成员上限" : canAdd ? "选择 Agent 加入团队" : "没有更多可用成员"}
              options={available.map(profile => ({
                value: profile.id, disabled: !profile.enabled,
                label: optionLabel(`${profile.name} · ${profile.role} · ${profile.novel_id ? "本书" : "全局"}${profile.enabled ? "" : "（已停用）"}`),
              }))} />}
          </div>
          {missing && <p role="alert" className="team-manager-danger">有成员的档案已不可用，请移除后再保存。</p>}
          {disabled && <p role="status" className="team-manager-hint">团队含已停用的成员。请在档案中启用或将其移除，否则无法运行。</p>}
          {draft && !profiles.some(profile => profile.enabled) && <p className="team-manager-hint">请先创建或启用 Agent 档案，再刷新列表。</p>}
          {schedule?.error ? <p role="alert" className={members.length ? "team-manager-message" : "team-manager-hint"}>{schedule.error}</p> :
            <div className="team-manager-order" role="status">
              <strong>执行顺序</strong><span>{schedule?.order.map(member => member.name).join(" → ")}</span>
            </div>}
          {draft && members.length > 1 && <p className="team-manager-hint">先执行所选依赖，再按列表顺序执行就绪的成员。成员只接收直接依赖的结果。</p>}
          <ol key={team.source?.id ?? "new"} className="team-manager-members" inert={!!busy} aria-label="团队成员与分工" tabIndex={members.length > 2 ? 0 : undefined}>
            {members.map((member, index) => <MemberRow key={member.profile_id} member={member} team={team} index={index}
              profile={byId.get(member.profile_id)} onChange={draft ? edit : undefined} />)}
          </ol>
        </form>}
      </div>}
    </section>
  );
}

function MemberRow({ member, team, index, profile, onChange }: {
  member: Member;
  team: AgentTeamDraft;
  index: number;
  profile?: Profile;
  onChange?: (next: AgentTeamDraft) => void;
}) {
  const [expanded, setExpanded] = useState(false);
  const { members } = team;
  const { profile_id, name, role, responsibility, depends_on } = member;
  const dependencies = members.filter(peer => depends_on.includes(peer.profile_id));
  const summary = dependencies.length ? dependencies.map(peer => peer.name).join("、") : "无";

  function update(change: Partial<Pick<Member, "responsibility" | "depends_on">>) {
    onChange?.({ ...team, members: members.map(item => item === member ? { ...item, ...change } : item) });
  }

  return (
    <li className="team-manager-member">
      <div className="team-manager-bar">
        <div className="team-manager-heading">
          <span className="team-manager-position" aria-hidden>{index + 1}</span>
          <strong>{name}</strong>
          {team.leader_profile_id === profile_id && <span className="team-manager-leader"><Crown size={12} aria-hidden />负责人</span>}
          <small>{role} · {!profile ? "档案不可用" : profile.novel_id ? "本书" : "全局"}{profile && !profile.enabled && " · 已停用"}</small>
        </div>
        {onChange && <div className="team-manager-actions">
          <button className="team-manager-btn" type="button" title="上移" aria-label={`上移${name}`} aria-disabled={index === 0}
            onClick={() => index > 0 && onChange(moveTeamMember(team, index, -1))}><ArrowUp size={14} /></button>
          <button className="team-manager-btn" type="button" title="下移" aria-label={`下移${name}`} aria-disabled={index === members.length - 1}
            onClick={() => index < members.length - 1 && onChange(moveTeamMember(team, index, 1))}><ArrowDown size={14} /></button>
          <button className="team-manager-btn team-manager-danger" type="button" title="移除成员及相关依赖" aria-label={`移除${name}及相关依赖`}
            onClick={() => onChange(removeTeamMember(team, profile_id))}><X size={14} /></button>
        </div>}
      </div>
      {onChange ? <>
        <label className="team-manager-responsibility">
          <span><span className="sr-only">{name}的</span>职责</span>
          <textarea rows={2} maxLength={1000} value={responsibility} placeholder="描述这位成员要完成的工作（选填）"
            onChange={event => update({ responsibility: event.target.value })} />
        </label>
        {members.length > 1 && <details className="team-manager-deps" onToggle={event => setExpanded(event.currentTarget.open)}>
          <summary><ChevronDown size={14} aria-hidden /><span><span className="sr-only">{name}的</span>依赖：{summary}</span></summary>
          {expanded && <fieldset>
            <legend className="sr-only">{name} 需要先完成的成员</legend>
            {members.map((peer, peerIndex) => peer.profile_id !== profile_id && <label key={peer.profile_id}>
              <input type="checkbox" checked={depends_on.includes(peer.profile_id)}
                onChange={event => update({ depends_on: event.target.checked
                  ? [...depends_on, peer.profile_id] : depends_on.filter(id => id !== peer.profile_id) })} />
              <span>{peerIndex + 1} · {peer.name}</span>
            </label>)}
          </fieldset>}
        </details>}
      </> : <>
        <p className="team-manager-copy">{responsibility || "未单独指定职责"}</p>
        <small>依赖：{summary}</small>
      </>}
    </li>
  );
}
