let fileHydrationFailed = false
let filePersistFailed = false
let pendingFileWrites = 0
export type FilePersistenceStatus = 'loading' | 'saving' | 'saved' | 'error'
let filePersistenceStatus: FilePersistenceStatus = 'loading'

const failureListeners = new Set<() => void>()
const persistListeners = new Set<() => void>()
const statusListeners = new Set<(status: FilePersistenceStatus) => void>()

const updateFilePersistenceStatus = (status: FilePersistenceStatus) => {
  if (filePersistenceStatus === status) return
  filePersistenceStatus = status
  statusListeners.forEach((listener) => listener(status))
}

export const getFilePersistenceStatus = () => filePersistenceStatus

export const subscribeFilePersistenceStatus = (
  listener: (status: FilePersistenceStatus) => void
) => {
  statusListeners.add(listener)
  return () => {
    statusListeners.delete(listener)
  }
}

export const markFileHydrationSucceeded = () => {
  if (!fileHydrationFailed && !filePersistFailed && pendingFileWrites === 0) {
    updateFilePersistenceStatus('saved')
  }
}

export const markFileHydrationFailed = () => {
  fileHydrationFailed = true
  updateFilePersistenceStatus('error')
  const pending = [...failureListeners]
  failureListeners.clear()
  pending.forEach((listener) => listener())
}

export const hasFileHydrationFailed = () => fileHydrationFailed

export const shouldPersistFiles = () =>
  !fileHydrationFailed && !filePersistFailed

export const markFilePersistFailed = () => {
  pendingFileWrites = Math.max(0, pendingFileWrites - 1)
  if (filePersistFailed) {
    return
  }
  filePersistFailed = true
  updateFilePersistenceStatus('error')
  persistListeners.forEach((listener) => listener())
}

export const hasFilePersistFailed = () => filePersistFailed

export const markFilePersistStarted = () => {
  pendingFileWrites += 1
  updateFilePersistenceStatus('saving')
}

export const markFilePersistSucceeded = () => {
  pendingFileWrites = Math.max(0, pendingFileWrites - 1)
  if (pendingFileWrites === 0 && !filePersistFailed && !fileHydrationFailed) {
    updateFilePersistenceStatus('saved')
  }
}

export const subscribeFilePersistFailed = (listener: () => void) => {
  persistListeners.add(listener)
  return () => {
    persistListeners.delete(listener)
  }
}

const subscribeFileHydrationFailed = (listener: () => void) => {
  failureListeners.add(listener)
  return () => {
    failureListeners.delete(listener)
  }
}

/**
 * Zustand 4.4 persist does not set hasHydrated or emit onFinishHydration when
 * storage rejects. Callers still need the wait to end so the UI can show the
 * failure and keep the in-memory files from being written back.
 */
export const waitForHydration = (persist: {
  hasHydrated: () => boolean
  onFinishHydration: (listener: () => void) => () => void
}) => {
  if (persist.hasHydrated() || fileHydrationFailed) {
    return Promise.resolve()
  }

  return new Promise<void>((resolve) => {
    const subscriptions = {
      hydrated: () => {},
      failed: () => {}
    }
    let settled = false
    const finish = () => {
      if (settled) {
        return
      }
      settled = true
      subscriptions.hydrated()
      subscriptions.failed()
      resolve()
    }

    const unsubscribeHydrated = persist.onFinishHydration(finish)
    subscriptions.hydrated = unsubscribeHydrated
    if (settled) {
      unsubscribeHydrated()
      return
    }

    const unsubscribeFailed = subscribeFileHydrationFailed(finish)
    subscriptions.failed = unsubscribeFailed
    if (persist.hasHydrated() || fileHydrationFailed) {
      finish()
    }
  })
}
