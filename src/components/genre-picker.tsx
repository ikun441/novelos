"use client";

import { useState } from "react";
import { GlassSelect } from "@/components/liquid-glass/glass-select";

const GENRES = ["玄幻", "言情", "都市", "仙侠", "武侠", "科幻", "悬疑", "历史", "游戏", "竞技", "现实", "奇幻", "同人", "幻想", "治愈"];

export function GenrePicker({ value, onChange }: { value: string; onChange: (value: string) => void }) {
  const [custom, setCustom] = useState(!GENRES.includes(value));
  return <div className="genre-picker">
    <GlassSelect label="创作类型" value={custom ? "__custom__" : value || null} onValueChange={next => {
      const isCustom = next === "__custom__";
      setCustom(isCustom);
      onChange(isCustom ? "" : next || "");
    }} options={[...GENRES.map(genre => ({ value: genre, label: genre })), { value: "__custom__", label: "自定义题材…" }]} className="novel-glass-select" />
    {custom && <input aria-label="自定义创作类型" required maxLength={20} value={value} onChange={event => onChange(event.target.value)} placeholder="例如：无限流、古代言情" />}
  </div>;
}
