import type * as fabric from 'fabric'

/** Keep the Fabric surface transparent so DOM background layers remain visible. */
export function clearFabricCanvasBackground(canvas: Pick<fabric.Canvas, 'backgroundColor'>): boolean {
  if (!canvas.backgroundColor) return false
  canvas.backgroundColor = ''
  return true
}
