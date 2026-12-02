/** Return paint order from back to front without mutating the saved UI order. */
export const getBackgroundLayerOrder = (sort: readonly string[]) => [...sort].reverse()
