import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  FILE_LIST_BACKUP_KEY,
  fileBlobKey,
  markFileContentDirty,
  readPersistedFiles,
  resetFilePersistenceCache,
  userScopedStorageKey,
  writePersistedFiles,
  type KeyValueDb
} from './fileRecord'
import { getPaintUserScope, setPaintUserScope } from './userScope'

const createDb = (): KeyValueDb & { store: Map<string, string> } => {
  const store = new Map<string, string>()
  return {
    store,
    get: async (key) => store.get(key) ?? null,
    set: async (key, value) => {
      store.set(key, value)
    },
    del: async (key) => {
      store.delete(key)
    }
  }
}

const legacy = JSON.stringify({
  state: {
    currentId: 'a',
    files: [
      {
        id: 'a',
        title: 'one',
        boardData: { objects: [{ type: 'rect' }] },
        backgroundImage: 'data:image/png;base64,aaa'
      },
      {
        id: 'b',
        title: 'two',
        boardData: {},
        backgroundImage: ''
      }
    ]
  },
  version: 0
})

describe('file records', () => {
  beforeEach(() => {
    resetFilePersistenceCache()
  })

  it('splits a legacy list and can read it back', async () => {
    const db = createDb()
    const hydrated = await readPersistedFiles(legacy, db, 'list')

    expect(hydrated).toBe(legacy)
    expect(db.store.get(FILE_LIST_BACKUP_KEY)).toBe(legacy)
    expect(JSON.parse(db.store.get(fileBlobKey('a')) || '{}')).toEqual({
      boardData: { objects: [{ type: 'rect' }] },
      backgroundImage: 'data:image/png;base64,aaa'
    })
    const list = JSON.parse(db.store.get('list') || '{}')
    expect(list.state.files[0].boardData).toBeUndefined()
    expect(list.state.files[0].title).toBe('one')

    resetFilePersistenceCache()
    const again = await readPersistedFiles(
      db.store.get('list') || null,
      db,
      'list'
    )
    expect(JSON.parse(again || '{}').state.files[0].boardData).toEqual({
      objects: [{ type: 'rect' }]
    })
  })

  it('writes only the dirty file and drops a removed file blob', async () => {
    const db = createDb()
    await readPersistedFiles(legacy, db, 'list')
    const full = JSON.parse(legacy)
    full.state.files[0].boardData = { objects: [{ type: 'path' }] }
    full.state.files = [full.state.files[0]]
    markFileContentDirty('a')

    await writePersistedFiles('list', JSON.stringify(full), db)

    expect(
      JSON.parse(db.store.get(fileBlobKey('a')) || '{}').boardData
    ).toEqual({
      objects: [{ type: 'path' }]
    })
    expect(db.store.has(fileBlobKey('b'))).toBe(false)
    expect(db.store.has(FILE_LIST_BACKUP_KEY)).toBe(false)
    const writtenList = JSON.parse(db.store.get('list') || '{}')
    expect(writtenList.state.files[0].boardData).toBeUndefined()
  })

  it('keeps removed drawing data if the replacement file list cannot be saved', async () => {
    const db = createDb()
    await readPersistedFiles(legacy, db, 'list')
    const previousList = db.store.get('list')
    const next = JSON.parse(legacy)
    next.state.files = [next.state.files[1]]
    db.set = async (key, value) => {
      if (key === 'list') {
        throw new Error('storage unavailable')
      }
      db.store.set(key, value)
    }

    await expect(
      writePersistedFiles('list', JSON.stringify(next), db)
    ).rejects.toThrow('storage unavailable')

    expect(db.store.get('list')).toBe(previousList)
    expect(db.store.has(fileBlobKey('a'))).toBe(true)
    expect(JSON.parse(db.store.get(fileBlobKey('a')) || '{}').boardData).toEqual(
      { objects: [{ type: 'rect' }] }
    )
  })

  it('keeps the legacy list when splitting fails', async () => {
    const db = createDb()
    db.set = async (key) => {
      if (key === fileBlobKey('b')) {
        throw new Error('quota')
      }
      db.store.set(key, 'x')
    }

    await expect(readPersistedFiles(legacy, db, 'list')).rejects.toThrow(
      'quota'
    )
    expect(db.store.has('list')).toBe(false)
  })

  it('keeps drawing blobs in the bootstrapped account namespace', () => {
    setPaintUserScope('account-a')
    expect(fileBlobKey('same-board-id')).toBe('paint-board-file:account-a:same-board-id')
    setPaintUserScope('account-b')
    expect(fileBlobKey('same-board-id')).toBe('paint-board-file:account-b:same-board-id')
    expect(userScopedStorageKey('PAINT-BOARD-SHAPE-STORE')).toBe('PAINT-BOARD-SHAPE-STORE:account-b')
    setPaintUserScope(null)
    expect(getPaintUserScope()).toBe('local')
  })

  it('does not hydrate another account blob when board IDs happen to match', async () => {
    const db = createDb()
    const boardId = 'shared-board-id'
    setPaintUserScope('account-a')
    const accountAListKey = userScopedStorageKey('PAINT-BOARD-FILES')
    const accountAList = JSON.stringify({
      state: {
        currentId: boardId,
        files: [{
          id: boardId,
          title: 'Account A drawing',
          boardData: { objects: [{ type: 'rect', fill: '#e55' }] },
          backgroundImage: ''
        }]
      },
      version: 0
    })

    await readPersistedFiles(accountAList, db, accountAListKey)
    const accountABlobKey = fileBlobKey(boardId)
    expect(db.store.has(accountABlobKey)).toBe(true)

    setPaintUserScope('account-b')
    const accountBListKey = userScopedStorageKey('PAINT-BOARD-FILES')
    const accountBList = JSON.stringify({
      state: { currentId: boardId, files: [{ id: boardId, title: 'Account B drawing' }] },
      version: 0
    })
    const hydratedAccountB = await readPersistedFiles(accountBList, db, accountBListKey)
    const accountBFile = JSON.parse(hydratedAccountB || '{}').state.files[0]

    expect(accountBListKey).not.toBe(accountAListKey)
    expect(accountBFile).toMatchObject({
      id: boardId,
      title: 'Account B drawing',
      boardData: {},
      backgroundImage: ''
    })
    expect(db.store.has(fileBlobKey(boardId))).toBe(false)
    expect(JSON.parse(db.store.get(accountABlobKey) || '{}').boardData.objects).toEqual([
      { type: 'rect', fill: '#e55' }
    ])
  })
})

afterEach(() => {
  setPaintUserScope(null)
  vi.unstubAllGlobals()
})
