export const canvasViewportSize = (element: HTMLCanvasElement) => {
  const parent = element.parentElement
  return {
    width: Math.max(1, parent?.clientWidth || window.innerWidth),
    height: Math.max(1, parent?.clientHeight || window.innerHeight)
  }
}
