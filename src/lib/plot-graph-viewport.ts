type Size = { width: number; height: number };
type Viewport = Size & { scrollLeft: number; scrollTop: number };

export const plotZoomMinimum = 0.01;
export const plotZoomMaximum = 2;

export function clampPlotZoom(value: number): number {
  return Math.max(plotZoomMinimum, Math.min(plotZoomMaximum, Math.round((Number.isFinite(value) ? value : 1) * 100) / 100));
}

export function fitPlotZoom(canvas: Size, viewport: Size): number {
  if (![canvas.width, canvas.height, viewport.width, viewport.height].every(value => Number.isFinite(value) && value > 0)) return 1;
  return clampPlotZoom(Math.floor(Math.min((viewport.width - 16) / canvas.width, (viewport.height - 16) / canvas.height, 1) * 100) / 100);
}

export function plotZoomScroll(viewport: Viewport, current: number, next: number) {
  const ratio = clampPlotZoom(next) / clampPlotZoom(current);
  return {
    left: Math.max(0, (viewport.scrollLeft + viewport.width / 2) * ratio - viewport.width / 2),
    top: Math.max(0, (viewport.scrollTop + viewport.height / 2) * ratio - viewport.height / 2),
  };
}
