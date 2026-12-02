import { describe, expect, it } from 'vitest'
import { getBackgroundLayerOrder } from './layerOrder'

describe('getBackgroundLayerOrder', () => {
  it('keeps the final rendered layer on top without changing the saved order', () => {
    const savedOrder = ['camera', 'image', 'color']

    expect(getBackgroundLayerOrder(savedOrder)).toEqual(['color', 'image', 'camera'])
    expect(savedOrder).toEqual(['camera', 'image', 'color'])
  })
})
