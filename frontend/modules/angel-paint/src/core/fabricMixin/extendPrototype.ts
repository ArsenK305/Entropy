import * as fabric from 'fabric'
type BrushPrototype = {
  needsFullRender: (this: { strokeDashArray?: number[] }) => boolean
}
const prototype = fabric.BaseBrush.prototype as unknown as BrushPrototype
const _oldNeedsFullRender = prototype.needsFullRender

prototype.needsFullRender = function () {
  if (this.strokeDashArray) {
    return true
  }

  return _oldNeedsFullRender.call(this)
}
