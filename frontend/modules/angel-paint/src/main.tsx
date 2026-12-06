import { DemoLayout } from "../../../src/demo/DemoLayout"
import React from 'react'
import ReactDOM from 'react-dom/client'
import { loadSessionBootstrap } from './auth/sessionBootstrap'
import { subscribeToAccountSessionChanges, subscribeToAuthSessionRechecks } from '../../../src/auth/sessionStorage'
import './index.css'

const localStorageOrNull = (): Storage | null => {
  try {
    return window.localStorage
  } catch {
    return null
  }
}

subscribeToAccountSessionChanges(window, localStorageOrNull(), () => window.location.reload())
subscribeToAuthSessionRechecks(window, () => window.location.reload())

const mount = async () => {
  const initialAuth = await loadSessionBootstrap(fetch, localStorageOrNull())
  await import('./i18n')
  const { default: App } = await import('./App')
  ReactDOM.createRoot(document.getElementById('root') as HTMLElement).render(
    <React.StrictMode><DemoLayout><App initialSession={initialAuth.session} initialError={initialAuth.error} /></DemoLayout></React.StrictMode>
  )
}

void mount()
