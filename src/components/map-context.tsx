"use client";

import { useEffect, useState, type Dispatch, type SetStateAction } from "react";
import { GlassSelect } from "@/components/liquid-glass/glass-select";
import { api, type MapContextPage, type MapMaterial, type MapSummary } from "@/lib/api";
import {
  checkMapDirectory, checkMapPage, locationLabel, mapObjectLimit, mapPageSize, onlyMap, removeMapObject, toggleMapObject,
} from "@/lib/map-context";
import type { RunContextDraft } from "@/lib/research-context";
import "./research-context.css";

type Props = {
  novelId: string;
  recipients: string[];
  draft: RunContextDraft;
  setDraft: Dispatch<SetStateAction<RunContextDraft>>;
  issue?: string;
  material?: MapMaterial;
  disabled: boolean;
};
type Search = { query: string; offset: number };
type Directory = { novelId: string; generation: number; maps?: MapSummary[]; error?: string };
type Listing = { map: MapSummary; search: Search; page?: MapContextPage; error?: string };
const emptySearch = { query: "", offset: 0 };

export function MapContext({ novelId, recipients, draft, setDraft, issue, material, disabled }: Props) {
  const [open, setOpen] = useState(false);
  const [generation, setGeneration] = useState(0);
  const [directory, setDirectory] = useState<Directory>();
  const [mapId, setMapId] = useState("");
  const [search, setSearch] = useState<Search>(emptySearch);
  const [listing, setListing] = useState<Listing>();
  const selected = draft.world_map;
  const ids = selected?.object_ids ?? [];
  const canBrowse = open && !!novelId && (!!recipients.length || !!selected);
  const current = directory?.novelId === novelId && directory.generation === generation ? directory : undefined;
  const maps = current?.maps;
  const active = maps?.find(item => item.id === (selected?.map_id ?? mapId)) ?? (selected ? undefined : maps?.[0]);
  const stale = !!selected && !!maps && active?.revision !== selected.revision;
  const result = active && listing?.map === active && listing.search === search ? listing : undefined;
  const page = result?.page;
  const onlySelected = draft.mode === "selected" && !draft.chapter_ids.length && !draft.entity_ids.length &&
    !draft.decision_ids.length && !draft.plot_line_ids.length && !draft.time_range && !draft.researchChoices.length && !draft.chapter_versions?.length;
  const base = "/novels/" + encodeURIComponent(novelId) + "/maps";

  useEffect(() => {
    if (!canBrowse) return;
    const controller = new AbortController();
    const { signal } = controller;
    void api<MapSummary[]>(base, { signal }).then(rows => {
      if (signal.aborted) return;
      checkMapDirectory(rows, novelId);
      setDirectory({ novelId, generation, maps: rows });
    }).catch(error => {
      if (!signal.aborted) setDirectory({ novelId, generation, error: error instanceof Error ? error.message : "无法读取地图目录。" });
    });
    return () => controller.abort();
  }, [base, canBrowse, generation, novelId]);

  useEffect(() => {
    if (!canBrowse || !active || stale) return;
    const controller = new AbortController();
    const { signal } = controller;
    const timer = window.setTimeout(async () => {
      try {
        const params = new URLSearchParams({ revision: String(active.revision), q: search.query.trim(),
          offset: String(search.offset), limit: String(mapPageSize) });
        const path = base + "/" + encodeURIComponent(active.id) + "/context-objects?" + params;
        const response = await api<MapContextPage>(path, { signal });
        if (signal.aborted) return;
        checkMapPage(response, active, search.offset);
        if (search.offset && search.offset >= response.total) {
          setSearch(previous => previous === search ? { ...search, offset: 0 } : previous);
          return;
        }
        setListing({ map: active, search, page: response });
      } catch (error) {
        if (!signal.aborted) setListing({ map: active, search, error: error instanceof Error ? error.message : "无法读取地图对象。" });
      }
    }, 180);
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [base, active, canBrowse, search, stale]);

  function refresh() {
    setGeneration(previous => previous + 1);
    if (selected) setDraft(previous => ({ ...previous }));
  }

  function clear() {
    setDraft(previous => ({ ...previous, world_map: null }));
    setSearch(emptySearch);
    setGeneration(previous => previous + 1);
  }

  const warning = issue || (stale ? "地图已更新或删除，请清空后重新勾选。" : "");
  const preview = !warning && material?.revision === selected?.revision ? material : undefined;
  return <details className="agent-decision-context research-context map-context" onToggle={event => {
    setOpen(event.currentTarget.open);
    if (event.currentTarget.open) refresh();
  }}>
    <summary>世界地图 · {ids.length} / {mapObjectLimit} 项已选
      {selected && <span>{warning ? " · 需核对" : " · 将发送给：" + recipients.join("、")}</span>}
    </summary>
    <p className="agent-context-hint">只发送本轮勾选的区域包围盒或地点坐标，以及地图名、修订和画布尺寸。左上角为原点，向右、向下为正。</p>
    <p className="agent-context-hint">不发送底图、隐藏图层、路线、标注、备注和绑定资料。即使选择整本作品，也不会自动附图。</p>
    {!recipients.length ? <p className="agent-context-hint">请为参与角色选择有可用模型且获准读取「世界地图 · 区域与地点」的档案。</p> :
      !selected && <p className="agent-context-hint">获准接收的档案：{recipients.join("、")}</p>}
    {selected && <div className="research-context-selected">
      <div className="agent-context-list-heading">
        <strong aria-live="polite">{preview ? preview.name + " · " + preview.width + " × " + preview.height : "已选地图"} · r{selected.revision}</strong>
        <button type="button" className="planning-secondary" disabled={disabled} onClick={clear}>清空地图选择</button>
      </div>
      <ul aria-label="本轮已选地图对象">{ids.map((id, index) => {
        const item = preview?.objects[index];
        const label = item?.name ?? "对象 " + (index + 1);
        return <li key={id}>
          <span>{label}</span><small>{item ? locationLabel(item) : warning ? "请移除后重选" : "正在核对…"}</small>
          <button type="button" className="planning-secondary" disabled={disabled} aria-label={"移除地图对象「" + label + "」"}
            onClick={() => setDraft(previous => removeMapObject(previous, id))}>移除</button>
        </li>;
      })}</ul>
      {warning && <p className="agent-context-error" role="alert">{warning}</p>}
      <div className="research-context-scope">
        {onlySelected ? <span>手动选择 · 不带章节。作品资料仍按权限提供。</span> : <>
          <span>仅选地图将清除现稿、历史版本和其他手选资料。作品资料权限及另附图片不变。</span>
          <button type="button" className="planning-secondary" disabled={disabled} onClick={() => setDraft(onlyMap)}>仅选地图</button>
        </>}
      </div>
    </div>}
    {canBrowse && <>
      <div className="research-context-filters">
        <GlassSelect density="compact" className="novel-glass-select" label={<span className="sr-only">选择参考地图</span>}
          value={stale ? null : active?.id ?? null} placeholder={stale ? "修订已失效" : !current ? "读取中…" : "暂无地图"}
          options={(maps ?? []).map(map => ({ value: map.id, label: map.name + " · r" + map.revision }))}
          disabled={disabled || !!selected || !maps?.length} onValueChange={value => {
            if (!selected && value) { setMapId(value); setSearch(emptySearch); }
          }} />
        <button type="button" className="planning-secondary" disabled={disabled} onClick={refresh}>刷新地图</button>
      </div>
      {selected && <p className="agent-context-hint">{ids.length >= mapObjectLimit ? "已达上限，移除后可换选。" : "已锁定修订，清空选择后可切换地图。"}</p>}
      {current?.error ? <p className="agent-context-error" role="alert">{current.error}</p> : !current ?
        <p className="agent-context-hint" role="status">正在载入地图…</p> : stale ? null : !active ?
          <p className="agent-context-hint">本书暂无地图，请先在世界地图中创建。</p> : <>
            <input type="search" className="agent-context-search" aria-label="搜索区域或地点" placeholder="按名称搜索区域或地点"
              value={search.query} maxLength={120} onChange={event => setSearch({ query: event.target.value, offset: 0 })} />
            <div className="agent-context-checklist agent-context-entities" role="group" aria-label="选择地图对象" aria-busy={!result}>
              {result?.error ? <p className="agent-context-error" role="alert">{result.error}</p> : !page ?
                <p className="agent-context-hint" role="status">正在检索地图对象…</p> : !page.items.length ?
                  <p className="agent-context-hint">{search.query.trim() ? "没有匹配的对象。" : "可见图层中暂无已命名的区域或地点。"}</p> :
                  page.items.map(item => {
                    const checked = ids.includes(item.id);
                    return <label key={item.id} title={item.name + " · " + locationLabel(item)}>
                      <input type="checkbox" checked={checked} disabled={disabled || (!checked && (!recipients.length || ids.length >= mapObjectLimit))}
                        onChange={() => setDraft(previous => toggleMapObject(previous, novelId, page, item.id, !!recipients.length))} />
                      <span>{item.name}<small>{locationLabel(item)}</small></span>
                    </label>;
                  })}
            </div>
            {page && page.total > mapPageSize && <nav className="proposal-pager" aria-label="地图对象分页">
              <button type="button" className="planning-secondary" disabled={!search.offset}
                onClick={() => setSearch({ ...search, offset: search.offset - mapPageSize })}>上一页</button>
              <span aria-live="polite">{search.offset / mapPageSize + 1} / {Math.ceil(page.total / mapPageSize)} · 共 {page.total} 项</span>
              <button type="button" className="planning-secondary" disabled={search.offset + mapPageSize >= page.total}
                onClick={() => setSearch({ ...search, offset: search.offset + mapPageSize })}>下一页</button>
            </nav>}
          </>}
    </>}
  </details>;
}
