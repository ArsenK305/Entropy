import * as fabric from 'fabric'

/** Keep the Fabric 5 default: every new object can be erased unless opted out. */
export const enableDefaultErasability = () => {
  fabric.FabricObject.prototype.erasable ??= true
}
