import type { MapDocument, MapLayer, MapObject, MapPoint } from "@/lib/api";

type Paint = { fill: string; stroke: string; strokeWidth: number };
type Context = Paint & { x: number; y: number; visible: boolean; name: string; kind: MapLayer["kind"]; key: string };

const SVG_NAMESPACE = "http://www.w3.org/2000/svg";
const NUMBER = /[-+]?(?:[0-9]*[.][0-9]+|[0-9]+[.]?[0-9]*)(?:[eE][-+]?[0-9]+)?/.source;
const NUMBER_PATTERN = new RegExp(`^${NUMBER}(?:px)?$`);
const NUMBER_LIST = new RegExp(NUMBER, "g");
const LAYER_KINDS = new Set(["geography", "administrative", "political", "cultural", "historical", "plot", "custom"]);
const COMMON_ATTRIBUTES = new Set(["id", "fill", "stroke", "stroke-width", "transform", "visibility", "display", "xml:space"]);
const ATTRIBUTES: Record<string, string[]> = {
  svg: ["width", "height", "viewBox", "version", "preserveAspectRatio", "overflow"], g: [], title: [], desc: [],
  polygon: ["points"], polyline: ["points"], path: ["d"], rect: ["x", "y", "width", "height", "rx", "ry"],
  circle: ["cx", "cy", "r"], line: ["x1", "y1", "x2", "y2"],
  text: ["x", "y", "font-size", "text-anchor"],
  image: ["x", "y", "width", "height", "href", "xlink:href", "opacity", "preserveAspectRatio"],
};

function fail(message: string): never { throw new Error(`SVG 导入失败：${message}`); }
function number(value: string, fallback?: number): number {
  if (!value.trim() && fallback !== undefined) return fallback;
  if (!NUMBER_PATTERN.test(value.trim())) fail("坐标与尺寸须为有限数字或 px 数值。");
  const parsed = Number(value.trim().replace(/px$/, ""));
  if (!Number.isFinite(parsed) || Math.abs(parsed) > 10000) fail("坐标或尺寸超出 10000 的限制。");
  return parsed;
}
function numbers(value: string): number[] {
  if (value.replace(NUMBER_LIST, "").replace(/[\s,]/g, "")) fail("坐标列表包含不支持的内容。");
  return (value.match(NUMBER_LIST) ?? []).map((item) => number(item));
}
function color(value: string, inherited: string): string {
  if (!value || value === "inherit") return inherited;
  if (value === "none") return value;
  if (/^#[0-9a-f]{3}$/i.test(value)) return "#" + value.slice(1).split("").map((digit) => digit + digit).join("").toUpperCase();
  if (/^#[0-9a-f]{6}$/i.test(value)) return value.toUpperCase();
  if (value.toLowerCase() === "black") return "#000000";
  if (value.toLowerCase() === "white") return "#FFFFFF";
  return fail("颜色支持十六进制、black、white 或 none；请先转换其他颜色与渐变。");
}
function attributes(element: Element) {
  const supported = ATTRIBUTES[element.localName];
  if (element.namespaceURI !== SVG_NAMESPACE || !supported) fail(`不支持 <${element.tagName}>，请转换为基础图形。`);
  for (const attribute of Array.from(element.attributes)) {
    if (attribute.namespaceURI === "http://www.w3.org/2000/xmlns/") continue;
    if (attribute.name.startsWith("data-") || attribute.name.startsWith("aria-")) continue;
    if (!COMMON_ATTRIBUTES.has(attribute.name) && !supported.includes(attribute.name)) fail(`不支持 ${element.localName} 的 ${attribute.name} 属性。`);
  }
}
function contextFor(element: Element, parent: Context): Context {
  const next = { ...parent, fill: color(element.getAttribute("fill")?.trim() ?? "", parent.fill), stroke: color(element.getAttribute("stroke")?.trim() ?? "", parent.stroke), strokeWidth: number(element.getAttribute("stroke-width") ?? "", parent.strokeWidth) };
  if (next.strokeWidth < 0 || next.strokeWidth > 100) fail("线宽必须在 0–100 之间。");
  const display = element.getAttribute("display");
  const visibility = element.getAttribute("visibility");
  if (display && display !== "none" && display !== "inline") fail("display 只支持 inline 或 none。");
  if (visibility && visibility !== "hidden" && visibility !== "visible") fail("visibility 只支持 visible 或 hidden。");
  if (display === "none" || visibility === "hidden") next.visible = false;
  if (!parent.visible && visibility === "visible") fail("不支持在隐藏组中单独显示对象，请先展开图层。");
  let transform = element.getAttribute("transform")?.trim() ?? "";
  while (transform) {
    const match = /^translate\s*\(([^()]*)\)\s*/.exec(transform);
    if (!match) fail("变换仅支持 translate，请先将旋转、缩放或矩阵应用到图形。");
    const offsets = numbers(match[1]);
    if (offsets.length < 1 || offsets.length > 2) fail("translate 需要一个或两个数值。");
    next.x += offsets[0]; next.y += offsets[1] ?? 0;
    transform = transform.slice(match[0].length);
  }
  if (Math.abs(next.x) > 10000 || Math.abs(next.y) > 10000) fail("图形位移超出范围。");
  return next;
}
function label(element: Element, fallback: string): string {
  const title = Array.from(element.children).find((child) => child.localName === "title")?.textContent;
  return Array.from((element.getAttribute("data-name") || title || element.getAttribute("id") || fallback).trim()).slice(0, 80).join("") || fallback;
}

export function importWorldMapSvg(source: string): MapDocument {
  if (new TextEncoder().encode(source).length > 2 * 1024 * 1024) fail("文件不能超过 2 MiB。");
  if (/<!DOCTYPE|<!ENTITY|<\?xml-stylesheet/i.test(source)) fail("不支持文档类型、实体或外部样式表。");
  const parsed = new DOMParser().parseFromString(source, "image/svg+xml");
  const root = parsed.documentElement;
  if (parsed.querySelector("parsererror") || root.localName !== "svg") fail("文件不是有效的 SVG 文档。");
  if (parsed.getElementsByTagName("*").length > 5000) fail("最多导入 5000 个 SVG 元素。");
  if (root.hasAttribute("overflow") && root.getAttribute("overflow") !== "hidden") fail("画布 overflow 只支持 hidden。");
  const viewBox = root.getAttribute("viewBox");
  const viewport = viewBox ? numbers(viewBox) : [0, 0, number(root.getAttribute("width") ?? ""), number(root.getAttribute("height") ?? "")];
  if (viewport.length !== 4 || viewport[0] !== 0 || viewport[1] !== 0) fail("viewBox 须从 0 0 开始。");
  const width = viewport[2], height = viewport[3];
  if (![width, height].every((size) => Number.isInteger(size) && size >= 100 && size <= 10000)) fail("画布宽高须为 100–10000 的整数。");
  const result: MapDocument = { width, height, layers: [], objects: [], background: null };
  let lastLayerKey = "";
  function addObject(object: MapObject, context: Context) {
    const layerKey = `${context.key}:${context.visible}`;
    if (lastLayerKey !== layerKey) {
      if (result.layers.length >= 100) fail("展开后的图层不能超过 100 层。");
      result.layers.push({ id: crypto.randomUUID(), name: context.name, kind: context.kind, visible: context.visible, locked: false });
      lastLayerKey = layerKey;
    }
    object.layer_id = result.layers[result.layers.length - 1].id;
    if (object.points.some((point) => point.x < 0 || point.y < 0 || point.x > width || point.y > height)) fail("区域或路径点超出画布。");
    if (object.kind === "label" && (object.x < 0 || object.y < 0 || object.x > width || object.y > height)) fail("文字坐标超出画布。");
    result.objects.push(object);
  }
  function visit(element: Element, parent: Context, depth: number) {
    if (depth > 32) fail("图形嵌套不能超过 32 层。");
    attributes(element);
    const context = contextFor(element, parent);
    const tag = element.localName;
    if (tag === "title" || tag === "desc") { if (element.children.length) fail("标题和描述只能包含文本。"); return; }
    if (tag === "svg" || tag === "g") {
      if (tag === "svg" && element !== root) fail("不支持嵌套 SVG 画布。");
      if (tag === "g") {
        context.key = crypto.randomUUID(); context.name = label(element, "导入图层");
        const kind = element.getAttribute("data-kind");
        context.kind = kind && LAYER_KINDS.has(kind) ? kind as MapLayer["kind"] : "custom";
      }
      for (const child of Array.from(element.children)) visit(child, context, depth + 1);
      return;
    }
    for (const child of Array.from(element.children)) {
      if (child.localName !== "title" && child.localName !== "desc") fail(`不支持 ${tag} 中的子元素。`);
      visit(child, context, depth + 1);
    }
    const read = (name: string, fallback = 0) => number(element.getAttribute(name) ?? "", fallback);
    const point = (positionX: number, positionY: number): MapPoint => ({ x: positionX + context.x, y: positionY + context.y });
    if (tag === "image") {
      if (result.background || result.objects.length) fail("仅支持位于所有对象之前的一张图片底图。");
      if (!context.visible) fail("请先移除或显示隐藏的底图。");
      if (element.getAttribute("preserveAspectRatio") !== "none") fail("图片底图须设置 preserveAspectRatio=none。");
      const href = element.getAttribute("href") ?? element.getAttribute("xlink:href") ?? "";
      if (!/^data:image\/(?:png|jpeg|webp);base64,[A-Za-z0-9+/]+={0,2}$/.test(href)) fail("图片底图只支持内嵌 PNG、JPEG 或 WEBP。");
      result.background = { data_url: href, x: read("x") + context.x, y: read("y") + context.y, width: read("width"), height: read("height"), opacity: read("opacity", 1) };
      return;
    }
    const object: MapObject = { id: crypto.randomUUID(), layer_id: "", kind: "path", name: label(element, "导入图形"), points: [], path_data: "", x: 0, y: 0, fill: context.fill, stroke: context.stroke, stroke_width: context.strokeWidth, text: "", bindings: [], notes: "" };
    if (tag === "polygon" || tag === "polyline") {
      const coordinates = numbers(element.getAttribute("points") ?? "");
      if (coordinates.length % 2 || coordinates.length < (tag === "polygon" ? 6 : 4) || coordinates.length > 40000) fail("多边形或折线的点数无效。");
      for (let index = 0; index < coordinates.length; index += 2) object.points.push(point(coordinates[index], coordinates[index + 1]));
      object.kind = tag === "polygon" ? "polygon" : "path";
    } else if (tag === "rect") {
      const positionX = read("x"), positionY = read("y"), rectWidth = read("width"), rectHeight = read("height");
      if (rectWidth <= 0 || rectHeight <= 0 || read("rx") || read("ry")) fail("矩形须有正宽高，圆角矩形请先转换为路径。");
      object.kind = "polygon"; object.points = [point(positionX, positionY), point(positionX + rectWidth, positionY), point(positionX + rectWidth, positionY + rectHeight), point(positionX, positionY + rectHeight)];
    } else if (tag === "line") {
      object.points = [point(read("x1"), read("y1")), point(read("x2"), read("y2"))];
    } else if (tag === "path") {
      object.path_data = element.getAttribute("d") ?? ""; object.x = context.x; object.y = context.y;
      if (!object.path_data.trim()) fail("路径数据不能为空。");
    } else if (tag === "circle") {
      const center = point(read("cx"), read("cy")), radius = read("r");
      if (radius <= 0 || center.x - radius < 0 || center.y - radius < 0 || center.x + radius > width || center.y + radius > height) fail("圆形大小无效或超出画布。");
      object.path_data = `M ${center.x - radius} ${center.y} a ${radius} ${radius} 0 1 0 ${2 * radius} 0 a ${radius} ${radius} 0 1 0 ${-2 * radius} 0 Z`;
    } else if (tag === "text") {
      if (read("font-size", 20) !== 20 || ![null, "start"].includes(element.getAttribute("text-anchor"))) fail("文字仅支持 20px 与起点对齐；其他文字请先转换为路径。");
      object.kind = "label"; object.x = read("x") + context.x; object.y = read("y") + context.y;
      object.text = Array.from(element.childNodes).filter((node) => node.nodeType === 3 || node.nodeType === 4).map((node) => node.textContent ?? "").join("");
      if (!object.text.trim()) fail("文字对象不能为空。");
    }
    addObject(object, context);
  }
  visit(root, { x: 0, y: 0, visible: true, fill: "#000000", stroke: "none", strokeWidth: 1, key: "root", name: "SVG 图层", kind: "custom" }, 0);
  if (!result.objects.length && !result.background) fail("文件没有可导入的基础图形。");
  if (!result.layers.length) result.layers.push({ id: crypto.randomUUID(), name: "SVG 图层", kind: "custom", visible: true, locked: false });
  return result;
}
