export const supportsOffscreenPng = (offscreen?: {
  prototype?: { convertToBlob?: unknown }
}) => typeof offscreen?.prototype?.convertToBlob === 'function'

const drawCanvasBlob = async (
  source: CanvasImageSource,
  sourceWidth: number,
  sourceHeight: number,
  width: number,
  height: number,
  type: 'image/png' | 'image/jpeg',
  quality?: number,
  background?: string
) => {
  const draw = (context: CanvasRenderingContext2D | OffscreenCanvasRenderingContext2D) => {
    if (background) {
      context.fillStyle = background
      context.fillRect(0, 0, width, height)
    }
    context.drawImage(
      source,
      0,
      0,
      sourceWidth,
      sourceHeight,
      0,
      0,
      width,
      height
    )
  }

  if (
    typeof OffscreenCanvas !== 'undefined' &&
    supportsOffscreenPng(OffscreenCanvas)
  ) {
    const offscreen = new OffscreenCanvas(width, height)
    const context = offscreen.getContext('2d')
    if (!context) {
      throw new Error('No 2d context')
    }
    draw(context)
    const blob = await offscreen.convertToBlob({ type, quality })
    if (blob.type === type) {
      return blob
    }
  }

  const canvas = document.createElement('canvas')
  canvas.width = width
  canvas.height = height
  const context = canvas.getContext('2d')
  if (!context) {
    throw new Error('No 2d context')
  }
  draw(context)
  const blob = await new Promise<Blob | null>((resolve) => {
    canvas.toBlob((result) => resolve(result), type, quality)
  })
  if (!blob || blob.type !== type) {
    throw new Error(`Canvas could not be encoded as ${type}`)
  }
  return blob
}

/**
 * Encode a canvas to PNG. Safari before 16.4 has no OffscreenCanvas.convertToBlob,
 * so those browsers draw into a normal canvas and use toBlob.
 */
export const canvasToPngBlob = async (
  source: CanvasImageSource,
  sourceWidth: number,
  sourceHeight: number,
  width: number,
  height: number
) => {
  return drawCanvasBlob(source, sourceWidth, sourceHeight, width, height, 'image/png')
}

/** Encode a canvas as an opaque JPEG with white behind any transparent pixels. */
export const canvasToJpegBlob = async (
  source: CanvasImageSource,
  sourceWidth: number,
  sourceHeight: number,
  width: number,
  height: number,
  quality = 0.92
) => drawCanvasBlob(
  source,
  sourceWidth,
  sourceHeight,
  width,
  height,
  'image/jpeg',
  quality,
  '#ffffff'
)
