import * as fabric from 'fabric'

export function calculateArrowSlidePath(
  paths: any[],
  startX: number,
  startY: number,
  endX: number,
  endY: number
) {
  const angleRad = Math.atan2(endY - startY, endX - startX)
  const arrowWidthHalf = 10

  const arrowLeftX = endX - arrowWidthHalf * Math.cos(angleRad - Math.PI / 6)
  const arrowLeftY = endY - arrowWidthHalf * Math.sin(angleRad - Math.PI / 6)
  const arrowRightX = endX - arrowWidthHalf * Math.cos(angleRad + Math.PI / 6)
  const arrowRightY = endY - arrowWidthHalf * Math.sin(angleRad + Math.PI / 6)

  const tail = paths.at(-4)
  const left = paths.at(-3)
  const middle = paths.at(-2)
  const right = paths.at(-1)
  if (!tail || !left || !middle || !right) return paths
  tail[1] = endX
  tail[2] = endY
  left[1] = arrowLeftX
  left[2] = arrowLeftY
  middle[1] = endX
  middle[2] = endY
  right[1] = arrowRightX
  right[2] = arrowRightY

  return paths
}

export function getObjectSizeWithStroke(object: fabric.Path) {
  const stroke = new fabric.Point(
    object.strokeUniform ? 1 / (object.scaleX as number) : 1,
    object.strokeUniform ? 1 / (object.scaleY as number) : 1
  ).scalarMultiply(object.strokeWidth as number)
  return new fabric.Point(
    (object.width as number) + stroke.x,
    (object.height as number) + stroke.y
  )
}

export const pathPositionHandler: fabric.Control['positionHandler'] = function (
  this: fabric.Control,
  dim,
  finalMatrix,
  fabricObject: fabric.InteractiveFabricObject,
  currentControl
) {
  const pathObject = fabricObject as unknown as fabric.Path
  const command = pathObject.path[this.pointIndex]
  if (!command || typeof command[1] !== 'number' || typeof command[2] !== 'number') {
    return new fabric.Point()
  }
  const x = command[1] - pathObject.pathOffset.x
  const y = command[2] - pathObject.pathOffset.y
  return fabric.util.transformPoint(
    { x, y } as fabric.Point,
    fabric.util.multiplyTransformMatrices(
      pathObject.getViewportTransform(),
      pathObject.calcTransformMatrix()
    )
  )
}

export const actionHandler: fabric.Control['actionHandler'] = function (
  eventData,
  transform,
  x,
  y
) {
  const pathObj = transform.target as fabric.Path,
    currentControl = pathObj.controls[pathObj.__corner],
    mouseLocalPosition = fabric.controlsUtils.getLocalPoint(
      transform,
      'center',
      'center',
      x,
      y
    ),
    pathBaseSize = getObjectSizeWithStroke(pathObj),
    size = pathObj._getTransformedDimensions(),
    finalPointPosition = {
      x:
        (mouseLocalPosition.x * pathBaseSize.x) / size.x + pathObj.pathOffset.x,
      y: (mouseLocalPosition.y * pathBaseSize.y) / size.y + pathObj.pathOffset.y
    }

  const path = pathObj.path
  if (!currentControl) return false
  const activeCommand = path[currentControl.pointIndex]
  if (!activeCommand) return false
  activeCommand[1] = finalPointPosition.x
  activeCommand[2] = finalPointPosition.y

  if (
    currentControl.pointIndex === path?.length - 5 ||
    currentControl.pointIndex === path?.length - 6
  ) {
    const point1 = path[path.length - 6]
    const point2 = path[path.length - 5]
    if (
      !point1 || !point2 ||
      typeof point1[1] !== 'number' || typeof point1[2] !== 'number' ||
      typeof point2[1] !== 'number' || typeof point2[2] !== 'number'
    ) return false
    const newPath = calculateArrowSlidePath(
      path,
      point1[1],
      point1[2],
      point2[1],
      point2[2]
    )
    pathObj._setPath(newPath)
  }

  return true
}

export function anchorWrapper(
  anchorIndex: number,
  fn: fabric.Control['actionHandler']
) {
  return function (
    eventData: fabric.TPointerEvent,
    transform: fabric.Transform,
    x: number,
    y: number
  ) {
    const fabricObject = transform.target as fabric.Path
    const paths = fabricObject.path
    const anchor = paths[anchorIndex]
    if (!anchor || typeof anchor[1] !== 'number' || typeof anchor[2] !== 'number') {
      return false
    }
    const absolutePoint = fabric.util.transformPoint(
      {
        x: anchor[1] - fabricObject.pathOffset.x,
        y: anchor[2] - fabricObject.pathOffset.y
      } as fabric.Point,
      fabricObject.calcTransformMatrix()
    )
    const actionPerformed = fn(eventData, transform, x, y)
    fabricObject._setPath(fabricObject.path)
    const pathBaseSize = getObjectSizeWithStroke(fabricObject)

    const newX =
      (anchor[1] - fabricObject.pathOffset.x) / pathBaseSize.x
    const newY =
      (anchor[2] - fabricObject.pathOffset.y) / pathBaseSize.y
    fabricObject.setPositionByOrigin(
      absolutePoint,
      (newX + 0.5) as unknown as fabric.TOriginX,
      (newY + 0.5) as unknown as fabric.TOriginY
    )
    return actionPerformed
  }
}
