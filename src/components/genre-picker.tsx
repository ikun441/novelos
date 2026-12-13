"use client";

import { useId, useState } from "react";

const GENRES = ["玄幻", "言情", "都市", "仙侠", "武侠", "科幻", "悬疑", "历史", "游戏", "竞技", "现实", "奇幻", "同人", "幻想", "治愈"];

export function GenrePicker({ value, onChange }: { value: string; onChange: (value: string) => void }) {
  const id = useId();
  const [custom, setCustom] = useState(!GENRES.includes(value));
  return <div className="genre-picker">
    <label htmlFor={id}>创作类型</label>
    <select id={id} value={custom ? "__custom__" : value} onChange={event => {
      const isCustom = event.target.value === "__custom__";
      setCustom(isCustom);
      onChange(isCustom ? "" : event.target.value);
    }}>
      {GENRES.map(genre => <option key={genre} value={genre}>{genre}</option>)}
      <option value="__custom__">自定义题材…</option>
    </select>
    {custom && <input aria-label="自定义创作类型" required maxLength={20} value={value} onChange={event => onChange(event.target.value)} placeholder="例如：无限流、古代言情" />}
  </div>;
}
