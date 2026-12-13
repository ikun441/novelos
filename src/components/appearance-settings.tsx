"use client";

import { useEffect, useState } from "react";
import { Check, Moon, Sun } from "lucide-react";
import { ControlColors, controlInk, DEFAULT_CONTROL_COLORS, isControlColor } from "@/lib/appearance";

const modes = [
  { value: "light", label: "浅色模式", description: "明亮界面中的控件与选中态", Icon: Sun },
  { value: "dark", label: "深色模式", description: "深色界面中的控件与选中态", Icon: Moon },
] as const;

export function AppearanceSettings({ colors, onChange }: {
  colors: ControlColors;
  onChange: (colors: ControlColors) => void;
}) {
  const [drafts, setDrafts] = useState(colors);
  useEffect(() => setDrafts(colors), [colors]);
  function update(mode: keyof ControlColors, color: string) {
    setDrafts((previous) => ({ ...previous, [mode]: color }));
    if (isControlColor(color)) onChange({ ...colors, [mode]: color.toLowerCase() });
  }
  return (
    <div className="appearance-palettes">
      {modes.map(({ value: mode, label, description, Icon }) => (
        <section className={`palette-card palette-${mode}`} key={mode} aria-label={`${label}配色`}>
          <div className="palette-heading">
            <Icon size={18} />
            <div><h3>{label}</h3><p>{description}</p></div>
            <span className="palette-sample" style={{ backgroundColor: colors[mode], color: controlInk(colors[mode]) }}>
              <Check size={13} /> 按钮预览
            </span>
          </div>
          <div className="palette-fields">
            <label className="palette-color-picker" title={`选择${label}控件颜色`}>
              <span className="sr-only">{label}控件颜色</span>
              <input type="color" value={colors[mode]} onChange={(event) => update(mode, event.target.value)} />
            </label>
            <label className="palette-hex-label">
              <span>控件颜色</span>
              <input aria-label={`${label}颜色值`} spellCheck={false} maxLength={7}
                value={drafts[mode]}
                onChange={(event) => update(mode, event.target.value)}
                onBlur={() => { if (!isControlColor(drafts[mode])) setDrafts((previous) => ({ ...previous, [mode]: colors[mode] })); }}
                onKeyDown={(event) => { if (event.key === "Enter") { event.preventDefault(); event.currentTarget.blur(); } }}
              />
            </label>
            <div className="palette-presets" role="group" aria-label={`${label}推荐颜色`}>
              {[
                { name: "黑白", color: DEFAULT_CONTROL_COLORS[mode] },
                { name: "蓝", color: mode === "dark" ? "#75baff" : "#246bce" },
                { name: "绿", color: mode === "dark" ? "#69d3b1" : "#16765a" },
                { name: "橙", color: mode === "dark" ? "#f8b76c" : "#a14c18" },
              ].map(({ name, color }) => (
                <button type="button" key={name} aria-label={`${label}使用${name}色`} aria-pressed={colors[mode].toLowerCase() === color}
                  className="palette-preset" style={{ backgroundColor: color }} onClick={() => update(mode, color)}
                >{colors[mode].toLowerCase() === color && <Check size={12} style={{ color: controlInk(color) }} />}</button>
              ))}
            </div>
          </div>
        </section>
      ))}
      <p className="appearance-hint">按钮、导航选中态与焦点环同步更新。两套颜色独立保存到本机浏览器，切换主题后自动应用。</p>
    </div>
  );
}
