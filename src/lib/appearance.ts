export type ControlColors = { light: string; dark: string };

export const DEFAULT_CONTROL_COLORS: ControlColors = {
  light: "#242424",
  dark: "#f4f4f5",
};
const STORAGE_KEY = "novelos-control-colors";
const CHANGE_EVENT = "novelos-appearance-change";
export const isControlColor = (value: string) => /^#[0-9a-f]{6}$/i.test(value);

export function controlInk(color: string) {
  const channels = color.slice(1).match(/../g)!.map((value) => {
    const channel = parseInt(value, 16) / 255;
    return channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4;
  });
  const luminance = channels[0] * 0.2126 + channels[1] * 0.7152 + channels[2] * 0.0722;
  return luminance > 0.179 ? "#111111" : "#ffffff";
}

export function readControlColors(): ControlColors {
  try {
    const saved = JSON.parse(localStorage.getItem(STORAGE_KEY) || "{}");
    return {
      light: isControlColor(saved?.light || "") ? saved.light : DEFAULT_CONTROL_COLORS.light,
      dark: isControlColor(saved?.dark || "") ? saved.dark : DEFAULT_CONTROL_COLORS.dark,
    };
  } catch {
    return { ...DEFAULT_CONTROL_COLORS };
  }
}

export function applyControlColors(colors: ControlColors, persist = false) {
  for (const mode of ["light", "dark"] as const) {
    const color = isControlColor(colors[mode]) ? colors[mode] : DEFAULT_CONTROL_COLORS[mode];
    document.documentElement.style.setProperty(`--control-${mode}-color`, color);
    document.documentElement.style.setProperty(`--control-${mode}-ink`, controlInk(color));
  }
  if (persist) {
    try { localStorage.setItem(STORAGE_KEY, JSON.stringify(colors)); } catch {}
  }
  window.dispatchEvent(new Event(CHANGE_EVENT));
}

export function getDarkTheme() {
  return document.documentElement.classList.contains("dark");
}

export function setDarkTheme(dark: boolean) {
  document.documentElement.classList.toggle("dark", dark);
  try { localStorage.setItem("novelos-theme", dark ? "dark" : "light"); } catch {}
  window.dispatchEvent(new Event(CHANGE_EVENT));
}

export function subscribeAppearance(notify: () => void) {
  const onStorage = (event: StorageEvent) => {
    if (event.key === "novelos-theme") {
      document.documentElement.classList.toggle("dark", event.newValue !== "light");
    }
    if (event.key === STORAGE_KEY) applyControlColors(readControlColors());
    notify();
  };
  window.addEventListener(CHANGE_EVENT, notify);
  window.addEventListener("storage", onStorage);
  return () => {
    window.removeEventListener(CHANGE_EVENT, notify);
    window.removeEventListener("storage", onStorage);
  };
}

export const appearanceInitScript = `try{document.documentElement.classList.toggle('dark',localStorage.getItem('novelos-theme')!=='light');const c=JSON.parse(localStorage.getItem('${STORAGE_KEY}')||'{}'),defaults=${JSON.stringify(DEFAULT_CONTROL_COLORS)};for(const mode of ['light','dark']){const color=/^#[0-9a-f]{6}$/i.test(c?.[mode]||'')?c[mode]:defaults[mode];const channels=color.slice(1).match(/../g).map(v=>{const x=parseInt(v,16)/255;return x<=.04045?x/12.92:((x+.055)/1.055)**2.4});const l=channels[0]*.2126+channels[1]*.7152+channels[2]*.0722;document.documentElement.style.setProperty('--control-'+mode+'-color',color);document.documentElement.style.setProperty('--control-'+mode+'-ink',l>.179?'#111111':'#ffffff')}}catch{}`;
