import { appHref, scopedStorageKey } from "../../../src/demo-mode"
import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import type React from 'react'
import { AlertTriangle, ArrowLeft, Check, Heart, KeyRound, LoaderCircle, Moon, Paintbrush, Plus, Sun, Users, X } from 'lucide-react'
import { useDialogFocus } from '@/hooks/useDialogFocus'
import { getIntroCompletionHold, getIntroProgressDuration } from '@/core/utils/introMotion'
import { AUTH_USER_ID_STORAGE_KEY, requestAuthSessionRecheckForResponse } from '@/auth/sessionBootstrap'
import { fetchWithTimeout } from '@/auth/fetchWithTimeout'
import { consumePasswordChangedNotice, passwordChangedReturnUrl } from '@/auth/passwordChangeNotice'
import type { SessionResponse, Skill, UserInfo } from '@/auth/sessionBootstrap'
import type { FilePersistenceStatus } from '@/store/fileHydration'
import { DRAWINGS } from './drawings'
import './angel-paint.css'

const Board = lazy(() => import('@/pages/board'))

const SKILLS: Array<{ id: Skill; label: string }> = [
  { id: 'angel_paint', label: 'Angel Paint' },
]
const artUrl = (filename: string) => `/angel-paint/drawings/${filename}`
const safeGetStorageItem = (key: string) => {
  try { return window.localStorage.getItem(scopedStorageKey(key)) } catch { return null }
}
const safeSetStorageItem = (key: string, value: string) => {
  try { window.localStorage.setItem(scopedStorageKey(key), value) } catch { /* Theme preference is optional. */ }
}
const safeRemoveStorageItem = (key: string) => {
  try { window.localStorage.removeItem(scopedStorageKey(key)) } catch { /* Session scope is initialized by the bootstrap module. */ }
}
const themeStorageKey = () => `entropy.angelPaint.theme:${safeGetStorageItem(AUTH_USER_ID_STORAGE_KEY) || 'local'}`
const readTheme = () => (safeGetStorageItem(themeStorageKey()) || safeGetStorageItem('entropy.angelPaint.theme')) === 'rose' ? 'rose' : 'dark'

interface AppProps {
  initialSession: SessionResponse | null
  initialError: string
}

function App({ initialSession, initialError }: AppProps) {
  const [session] = useState<SessionResponse | null>(initialSession)
  const [sessionError] = useState(initialError)
  const [username, setUsername] = useState('')
  const [password, setPassword] = useState('')
  const [authBusy, setAuthBusy] = useState(false)
  const [theme, setTheme] = useState<'dark' | 'rose'>(readTheme)
  const [intro, setIntro] = useState(true)
  const [loadingDone, setLoadingDone] = useState(false)
  const [loadingProgress, setLoadingProgress] = useState(0)
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [persistenceStatus, setPersistenceStatus] = useState<FilePersistenceStatus>('loading')
  const [teaserIndex, setTeaserIndex] = useState(0)
  const [galleryOpen, setGalleryOpen] = useState(false)
  const [usersOpen, setUsersOpen] = useState(false)
  const [passwordOpen, setPasswordOpen] = useState(false)
  const [notice, setNotice] = useState('')
  const galleryTriggerRef = useRef<HTMLButtonElement>(null)
  const usersTriggerRef = useRef<HTMLButtonElement>(null)
  const passwordTriggerRef = useRef<HTMLButtonElement>(null)
  const [introDrawingId] = useState(() => DRAWINGS[Math.floor(Math.random() * DRAWINGS.length)].id)
  const selected = useMemo(() => DRAWINGS.find((item) => item.id === introDrawingId) || DRAWINGS[0], [introDrawingId])
  const selectedTemplate = useMemo(() => DRAWINGS.find((item) => item.id === selectedId) || null, [selectedId])
  const teaser = DRAWINGS[teaserIndex]
  const persistenceLabel = {
    loading: 'Загружаю сохранённые рисунки…',
    saving: 'Сохраняю…',
    saved: 'Автосохранение включено',
    error: 'Ошибка сохранения'
  }[persistenceStatus]

  useEffect(() => {
    document.documentElement.dataset.angelTheme = theme
    safeSetStorageItem(themeStorageKey(), theme)
  }, [theme])
  useEffect(() => {
    const timer = window.setInterval(() => setTeaserIndex((index) => (index + 1) % DRAWINGS.length), 30_000)
    return () => window.clearInterval(timer)
  }, [])
  useEffect(() => {
    if (!session?.authenticated || !intro || loadingDone) return
    let frame = 0
    let cancelled = false
    const prepare = async () => {
      await Promise.all([selected.color, selected.outline].map((filename) => new Promise<void>((resolve) => {
        const image = new Image()
        image.onload = () => resolve()
        image.onerror = () => resolve()
        image.src = artUrl(filename)
        if (image.complete) resolve()
      })))
      if (cancelled) return
      const duration = getIntroProgressDuration(
        window.matchMedia('(prefers-reduced-motion: reduce)').matches
      )
      if (duration === 0) {
        setLoadingProgress(1)
        setLoadingDone(true)
        return
      }
      const startedAt = performance.now()
      const drawProgress = (now: number) => {
        if (cancelled) return
        const value = Math.min(1, (now - startedAt) / duration)
        setLoadingProgress(value)
        if (value < 1) frame = window.requestAnimationFrame(drawProgress)
        else setLoadingDone(true)
      }
      frame = window.requestAnimationFrame(drawProgress)
    }
    void prepare()
    return () => { cancelled = true; window.cancelAnimationFrame(frame) }
  }, [intro, loadingDone, selected.color, selected.outline, session?.authenticated])
  useEffect(() => {
    if (!intro || !loadingDone) return
    const holdDuration = getIntroCompletionHold(
      window.matchMedia('(prefers-reduced-motion: reduce)').matches
    )
    if (holdDuration === 0) {
      setIntro(false)
      return
    }
    const timer = window.setTimeout(() => setIntro(false), holdDuration)
    return () => window.clearTimeout(timer)
  }, [intro, loadingDone])
  useEffect(() => {
    if (!notice) return
    const timer = window.setTimeout(() => setNotice(''), 3500)
    return () => window.clearTimeout(timer)
  }, [notice])
  useEffect(() => {
    const success = consumePasswordChangedNotice(window.location.href)
    if (!success) return
    window.history.replaceState(window.history.state, '', success.cleanUrl)
    setNotice(success.message)
  }, [])
  const login = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setAuthBusy(true)
    try {
      const response = await fetchWithTimeout(fetch, '/api/auth/login', {
        method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ username: username.trim(), password })
      })
      const payload = await response.json() as { error?: string }
      if (!response.ok) throw new Error(payload.error || 'Не получилось войти.')
      setPassword('')
      window.location.reload()
    } catch (error) {
      setNotice(error instanceof Error ? error.message : 'Не получилось войти.')
    } finally { setAuthBusy(false) }
  }

  const logout = async () => {
    await fetchWithTimeout(fetch, '/api/auth/logout', { method: 'POST', credentials: 'same-origin' }).catch(() => undefined)
    safeRemoveStorageItem(AUTH_USER_ID_STORAGE_KEY)
    window.location.reload()
  }

  const enter = () => {
    setLoadingProgress(1)
    setLoadingDone(true)
    window.setTimeout(() => setIntro(false), 900)
  }

  if (!session) {
    return <main className="angel-auth angel-paws" data-theme={theme}>
      <section className="angel-auth-card">
        <div className="angel-mark"><Heart size={19} fill="currentColor" /></div>
        <p className="angel-eyebrow">ENTROPY · МАСТЕРСКАЯ</p>
        <h1>Angel Paint</h1>
        <p className="angel-auth-copy">Войди, чтобы открыть своё ателье.</p>
        {sessionError ? <div className="angel-error" role="alert">{sessionError}<button onClick={() => window.location.reload()}>Повторить</button></div> :
          <form onSubmit={login} className="angel-login-form">
            <label>Логин или email<input autoComplete="username" value={username} onChange={(event) => setUsername(event.target.value)} required /></label>
            <label>Пароль<input type="password" autoComplete="current-password" value={password} onChange={(event) => setPassword(event.target.value)} required /></label>
            <button className="angel-primary-button" type="submit" disabled={authBusy}>{authBusy ? 'Входим…' : 'Войти'}</button>
          </form>}
        <a className="angel-back-link" href="/demo/angel-paint/app/">Посмотреть демо</a>
      </section>
    </main>
  }
  if (!session.authenticated || !session.user) {
    return <main className="angel-auth angel-paws" data-theme={theme}>
      <section className="angel-auth-card">
        <div className="angel-mark"><Heart size={19} fill="currentColor" /></div>
        <p className="angel-eyebrow">ENTROPY · МАСТЕРСКАЯ</p>
        <h1>Angel Paint</h1>
        <p className="angel-auth-copy">Войди, чтобы открыть своё ателье.</p>
        <form onSubmit={login} className="angel-login-form">
          <label>Логин или email<input autoComplete="username" value={username} onChange={(event) => setUsername(event.target.value)} required /></label>
          <label>Пароль<input type="password" autoComplete="current-password" value={password} onChange={(event) => setPassword(event.target.value)} required /></label>
          <button className="angel-primary-button" type="submit" disabled={authBusy}>{authBusy ? 'Входим…' : 'Войти'}</button>
        </form>
        <a className="angel-back-link" href="/demo/angel-paint/app/">Посмотреть демо</a>
      </section>
      {notice && <div className="angel-toast" role="status">{notice}</div>}
    </main>
  }
  if (!session.user.skills.includes('angel_paint')) {
    return <main className="angel-auth angel-paws" data-theme={theme}>
      <section className="angel-auth-card"><div className="angel-mark"><Paintbrush size={19} /></div><h1>Angel Paint</h1><p>Этот модуль пока не подключён к твоему аккаунту.</p><button className="angel-secondary-button" onClick={() => void logout()}>Выйти</button></section>
    </main>
  }

  return <main className={`angel-paint-app angel-paws ${intro ? 'intro-visible' : ''}`} data-theme={theme}>
    {intro && <div className={`angel-intro ${loadingDone ? 'is-complete' : ''}`} style={{ '--load-progress': loadingProgress } as React.CSSProperties} role="status" aria-live="polite">
      <div className="angel-intro-art" style={{ '--art-accent': selected.accent, '--outline-reveal': `${loadingProgress * 70}%`, '--color-reveal': `${Math.max(0, (loadingProgress - .3) / .7) * 70}%` } as React.CSSProperties}>
        <img className="intro-outline" src={artUrl(selected.outline)} alt="" />
        <img className="intro-color" src={artUrl(selected.color)} alt="" />
        {loadingDone && <><span className="intro-heart heart-one">♥</span><span className="intro-heart heart-two">♥</span><span className="intro-spark spark-one">✦</span><span className="intro-spark spark-two">✧</span><span className="intro-spark spark-three">✦</span></>}
      </div>
      <p className="angel-eyebrow">ENTROPY · МАСТЕРСКАЯ</p><h1>Angel Paint</h1><p className="angel-intro-caption">Пусть сегодня будет немного цвета</p>
      {!loadingDone && <div className="intro-progress"><span /></div>}
    </div>}
    {!intro && <>
      <div className="angel-side angel-side-left" aria-hidden="true"><span>♥</span><i>✧</i><span>♥</span></div>
      <div className="angel-side angel-side-right" aria-hidden="true"><i>✧</i><span>♥</span><i>✦</i></div>
      <header className="angel-header">
        <a className="angel-brand" href={appHref("/")} aria-label="Entropy — рабочее пространство"><span className="angel-mark"><Heart size={16} fill="currentColor" /></span><span><b>angel paint</b></span></a>
        <div className="angel-header-center"><button ref={galleryTriggerRef} type="button" className="angel-template-teaser" onClick={() => setGalleryOpen(true)} aria-label={`Открыть коллекцию контуров. Пример: ${teaser.title}`}>
          <img key={teaser.id} src={artUrl(teaser.outline)} alt="" /><span>выбрать контур</span><span className="teaser-dot" />
        </button></div>
        <div className="angel-header-actions">
          {session.auth_enabled && session.user.is_admin && <button ref={usersTriggerRef} type="button" className="angel-icon-button" aria-label="Пользователи и навыки" onClick={() => setUsersOpen(true)}><Users size={17} /></button>}
          {session.auth_enabled && <button ref={passwordTriggerRef} type="button" className="angel-icon-button" aria-label="Сменить пароль" title="Сменить пароль" onClick={() => setPasswordOpen(true)}><KeyRound size={17} /></button>}
          <button type="button" className="angel-icon-button" aria-label={theme === 'dark' ? 'Розовая тема' : 'Тёмная тема'} onClick={() => setTheme(theme === 'dark' ? 'rose' : 'dark')}>{theme === 'dark' ? <Sun size={17} /> : <Moon size={17} />}</button>
          <button type="button" className="angel-user-button" onClick={() => void logout()} title="Нажми, чтобы выйти"><span>{session.user.username.slice(0, 1).toUpperCase()}</span><small>{session.user.username}</small></button>
        </div>
      </header>
      <section className="angel-workspace" aria-label="Мастерская для рисунков">
        <div className="angel-workspace-heading"><div><p className="angel-eyebrow">ТИХОЕ МЕСТО ДЛЯ ЦВЕТА</p></div><span className="angel-save-note" role="status" aria-live="polite" aria-atomic="true" data-state={persistenceStatus} aria-label={`${persistenceLabel} — рисунки хранятся в этом браузере`} title="Рисунки хранятся локально в этом браузере"><StatusIcon status={persistenceStatus} /><span className="angel-save-copy">{persistenceLabel}</span></span></div>
        <div className="angel-canvas-card">
          <Suspense fallback={<div className="angel-canvas-loading" role="status">Готовлю холст…</div>}>
            <Board outlineUrl={selectedTemplate ? artUrl(selectedTemplate.outline) : undefined} onPersistenceStatus={setPersistenceStatus} />
          </Suspense>
        </div>
        <p className="angel-hint">{selectedId ? 'Обводи, раскрашивай и добавляй своё.' : 'Белый лист уже ждёт. Нарисуй что-нибудь своё.'}</p>
      </section>
      <footer className="angel-footer"><a href={appHref("/")} className="angel-back-link"><ArrowLeft size={14} /> Entropy</a><span>твоя маленькая мастерская <Heart size={12} fill="currentColor" /></span></footer>
    </>}
    {intro && !loadingDone && <button className="angel-skip-intro" onClick={enter}>Пропустить <span>→</span></button>}
    {galleryOpen && <TemplatePicker selectedId={selectedId} returnFocusRef={galleryTriggerRef} onClose={() => setGalleryOpen(false)} onSelect={(id) => { setSelectedId(id); setGalleryOpen(false) }} />}
    {usersOpen && <UserManager returnFocusRef={usersTriggerRef} onClose={() => setUsersOpen(false)} onSaved={setNotice} />}
    {passwordOpen && <PasswordManager returnFocusRef={passwordTriggerRef} onClose={() => setPasswordOpen(false)} />}
    {notice && <div className="angel-toast" role="status">{notice}</div>}
  </main>
}

function StatusIcon({ status }: { status: FilePersistenceStatus }) {
  if (status === 'saving' || status === 'loading') {
    return <LoaderCircle size={14} aria-hidden="true" />
  }
  if (status === 'error') {
    return <AlertTriangle size={14} aria-hidden="true" />
  }
  return <Check size={14} aria-hidden="true" />
}

function TemplatePicker({ selectedId, returnFocusRef, onClose, onSelect }: { selectedId: string | null; returnFocusRef: React.RefObject<HTMLElement | null>; onClose: () => void; onSelect: (id: string | null) => void }) {
  const dialogRef = useDialogFocus<HTMLElement>(true, onClose, returnFocusRef)
  return <div className="angel-modal-scrim" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose() }}>
    <section ref={dialogRef} tabIndex={-1} className="angel-picker angel-modal" role="dialog" aria-modal="true" aria-labelledby="gallery-title">
      <header><div><p className="angel-eyebrow">КОЛЛЕКЦИЯ</p><h2 id="gallery-title">Выбери контур</h2></div><button type="button" className="angel-icon-button" onClick={onClose} aria-label="Закрыть"><X size={18} /></button></header>
      <div className="angel-gallery-grid">
        <button type="button" className={`angel-gallery-item angel-gallery-blank ${selectedId === null ? 'selected' : ''}`} aria-pressed={selectedId === null} onClick={() => onSelect(null)}>
          <span className="gallery-art gallery-blank-art"><span aria-hidden="true">＋</span></span><span>Пустой лист</span>{selectedId === null && <span className="gallery-check"><Check size={12} /></span>}
        </button>
        {DRAWINGS.map((drawing) => <button type="button" key={drawing.id} className={`angel-gallery-item ${selectedId === drawing.id ? 'selected' : ''}`} aria-pressed={selectedId === drawing.id} onClick={() => onSelect(drawing.id)}>
          <span className="gallery-art"><img src={artUrl(drawing.outline)} alt="" /></span><span>{drawing.title}</span>{selectedId === drawing.id && <span className="gallery-check"><Check size={12} /></span>}
        </button>)}
      </div>
      <p className="angel-modal-footnote">Выбери подсказку для рисунка или оставь лист чистым.</p>
    </section>
  </div>
}

function UserManager({ returnFocusRef, onClose, onSaved }: { returnFocusRef: React.RefObject<HTMLElement | null>; onClose: () => void; onSaved: (message: string) => void }) {
  const dialogRef = useDialogFocus<HTMLElement>(true, onClose, returnFocusRef)
  const [users, setUsers] = useState<UserInfo[]>([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [newUsername, setNewUsername] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [newSkills, setNewSkills] = useState<Skill[]>(['angel_paint'])
  const [busy, setBusy] = useState(false)
  const refresh = useCallback(async () => {
    setLoading(true); setError('')
    try {
      const response = await fetchWithTimeout(fetch, '/api/auth/users', { credentials: 'same-origin', cache: 'no-store' })
      requestAuthSessionRecheckForResponse(window, response)
      const data = await response.json() as { users?: UserInfo[]; error?: string }
      if (!response.ok) throw new Error(data.error || 'Не удалось загрузить пользователей.')
      setUsers(data.users || [])
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Не удалось загрузить пользователей.') }
    finally { setLoading(false) }
  }, [])
  useEffect(() => { void refresh() }, [refresh])
  const createUser = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault(); setBusy(true); setError('')
    try {
      const response = await fetchWithTimeout(fetch, '/api/auth/users', { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ username: newUsername.trim(), password: newPassword, skills: newSkills }) })
      requestAuthSessionRecheckForResponse(window, response)
      const data = await response.json() as { error?: string }
      if (!response.ok) throw new Error(data.error || 'Не удалось создать пользователя.')
      setNewUsername(''); setNewPassword(''); await refresh(); onSaved('Пользователь создан.')
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Не удалось создать пользователя.') }
    finally { setBusy(false) }
  }
  const saveSkills = async (user: UserInfo, skills: Skill[]) => {
    setError('')
    try {
      const response = await fetchWithTimeout(fetch, `/api/auth/users/${encodeURIComponent(user.id)}/skills`, { method: 'PUT', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ skills }) })
      requestAuthSessionRecheckForResponse(window, response)
      const data = await response.json() as { error?: string }
      if (!response.ok) throw new Error(data.error || 'Не удалось сохранить навыки.')
      await refresh(); onSaved(`Навыки для ${user.username} обновлены.`)
    } catch (reason) { setError(reason instanceof Error ? reason.message : 'Не удалось сохранить навыки.') }
  }
  return <div className="angel-modal-scrim" onMouseDown={(event) => { if (event.target === event.currentTarget) onClose() }}>
    <section ref={dialogRef} tabIndex={-1} className="angel-users angel-modal" role="dialog" aria-modal="true" aria-labelledby="users-title">
      <header><div><p className="angel-eyebrow">ДОСТУП К МОДУЛЯМ</p><h2 id="users-title">Пользователи</h2></div><button type="button" className="angel-icon-button" onClick={onClose} aria-label="Закрыть"><X size={18} /></button></header>
      {error && <p className="angel-error" role="alert">{error}</p>}
      <div className="angel-user-list">{loading ? <p className="angel-muted">Загружаю…</p> : users.map((user) => <UserSkillEditor key={user.id} user={user} onSave={saveSkills} />)}</div>
      <form className="angel-create-user" onSubmit={createUser}><h3><Plus size={15} /> Добавить пользователя</h3><div className="angel-user-fields">
        <label>Логин или email<input value={newUsername} onChange={(event) => setNewUsername(event.target.value)} minLength={3} maxLength={32} autoComplete="off" required /></label>
        <label>Пароль<input type="password" value={newPassword} onChange={(event) => setNewPassword(event.target.value)} minLength={10} autoComplete="new-password" required /></label>
      </div><div className="angel-skill-options">{SKILLS.map((skill) => <label key={skill.id}><input type="checkbox" checked={newSkills.includes(skill.id)} onChange={(event) => setNewSkills((current) => event.target.checked ? [...current, skill.id] : current.filter((item) => item !== skill.id))} />{skill.label}</label>)}</div>
        <button type="submit" className="angel-primary-button" disabled={busy}>{busy ? 'Создаю…' : 'Создать аккаунт'}</button></form>
      <p className="angel-modal-footnote">Пароль хранится только в виде криптографического хеша. Модули можно подключить позже.</p>
    </section>
  </div>
}

function UserSkillEditor({ user, onSave }: { user: UserInfo; onSave: (user: UserInfo, skills: Skill[]) => void }) {
  const [skills, setSkills] = useState<Skill[]>(user.skills)
  const dirty = skills.length !== user.skills.length || skills.some((skill) => !user.skills.includes(skill))
  return <article className="angel-user-row"><div className="angel-user-heading"><b>{user.username}</b><span>{user.is_admin ? 'администратор' : 'аккаунт'}</span>{dirty && <button className="angel-inline-save" onClick={() => onSave(user, skills)}>Сохранить</button>}</div>
    <div className="angel-skill-options">{SKILLS.map((skill) => <label key={skill.id}><input type="checkbox" checked={skills.includes(skill.id)} disabled={user.is_admin} onChange={(event) => setSkills((current) => event.target.checked ? [...current, skill.id] : current.filter((item) => item !== skill.id))} />{skill.label}</label>)}</div>
  </article>
}

function PasswordManager({ returnFocusRef, onClose }: { returnFocusRef: React.RefObject<HTMLElement | null>; onClose: () => void }) {
  const dialogRef = useDialogFocus<HTMLElement>(true, onClose, returnFocusRef)
  const [currentPassword, setCurrentPassword] = useState('')
  const [newPassword, setNewPassword] = useState('')
  const [confirmation, setConfirmation] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const changePassword = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault()
    setError('')
    if (newPassword !== confirmation) {
      setError('Новые пароли не совпадают.')
      return
    }
    setBusy(true)
    try {
      const response = await fetchWithTimeout(fetch, '/api/auth/password', {
        method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ current_password: currentPassword, new_password: newPassword })
      })
      requestAuthSessionRecheckForResponse(window, response)
      const data = await response.json() as { error?: string; authenticated?: boolean }
      if (!response.ok) throw new Error(data.error || 'Не удалось сменить пароль.')
      if (data.authenticated !== false) throw new Error('Сервер не подтвердил завершение сеанса.')
      window.location.assign(passwordChangedReturnUrl(window.location.href))
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : 'Не удалось сменить пароль.')
      setBusy(false)
    }
  }

  return <div className="angel-modal-scrim" onMouseDown={(event) => { if (event.target === event.currentTarget && !busy) onClose() }}>
    <section ref={dialogRef} tabIndex={-1} className="angel-password angel-modal" role="dialog" aria-modal="true" aria-labelledby="password-title">
      <header><div><p className="angel-eyebrow">АККАУНТ</p><h2 id="password-title">Сменить пароль</h2></div><button type="button" className="angel-icon-button" onClick={onClose} disabled={busy} aria-label="Закрыть"><X size={18} /></button></header>
      <p className="angel-password-note">Понадобится текущий пароль. После смены все сеансы завершатся — войди заново.</p>
      {error && <p className="angel-error" role="alert">{error}</p>}
      <form className="angel-password-form" onSubmit={(event) => void changePassword(event)}>
        <label>Текущий пароль<input type="password" autoComplete="current-password" maxLength={256} value={currentPassword} onChange={(event) => setCurrentPassword(event.target.value)} required /></label>
        <label>Новый пароль<input type="password" autoComplete="new-password" minLength={10} maxLength={256} value={newPassword} onChange={(event) => setNewPassword(event.target.value)} required /></label>
        <label>Повтори новый пароль<input type="password" autoComplete="new-password" minLength={10} maxLength={256} value={confirmation} onChange={(event) => setConfirmation(event.target.value)} required /></label>
        <button type="submit" className="angel-primary-button" disabled={busy}>{busy ? 'Сохраняю…' : 'Сменить пароль'}</button>
      </form>
      <p className="angel-modal-footnote">После успешной смены откроется экран входа.</p>
    </section>
  </div>
}

export default App
