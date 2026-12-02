import 'fabric'

export {}

declare global {
  interface Navigator {
    gpu?: any
  }
}

declare module 'fabric' {
  interface FabricObject {
    id: string
    _customType: string
    roughStrokeOutset?: number
    __corner: number
    toObject_original: FabricObject['toObject']
    erasable: boolean | 'deep'
  }

  interface Canvas {
    upperCanvasEl?: HTMLCanvasElement
    contextTop: CanvasRenderingContext2D
    _onMouseDownInDrawingMode: any
    _onMouseMoveInDrawingMode: any
    _onMouseUpInDrawingMode: any
    _currentTransform: any
  }

  interface BaseBrush {
    needsFullRender: (...args: any) => boolean
  }

  interface IText {
    _textBeforeEdit: string
  }

  interface Path {
    lineCoords: any
  }

  interface Polyline {
    _setPositionDimensions: (options: object) => void
  }

  interface Control {
    pointIndex: number
  }

  interface FabricImage {
    src: string
  }
}
