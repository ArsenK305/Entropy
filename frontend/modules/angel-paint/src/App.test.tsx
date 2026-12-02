import { renderToString } from 'react-dom/server'
import { describe, expect, it, vi } from 'vitest'
import App from './App'

vi.mock('@/pages/board', () => {
  throw new Error('The editor canvas must stay unloaded before the workshop opens')
})

describe('Angel Paint loading boundary', () => {
  it('renders the login shell without importing the canvas editor', () => {
    const markup = renderToString(<App initialSession={null} initialError="" />)

    expect(markup).toContain('Angel Paint')
    expect(markup).toContain('Логин или email')
  })

  it('keeps the canvas editor unloaded during the authenticated intro', () => {
    const markup = renderToString(<App
      initialSession={{
        auth_enabled: true,
        authenticated: true,
        user: { id: 'account-a', username: 'kars', is_admin: true, skills: ['angel_paint'] }
      }}
      initialError=""
    />)

    expect(markup).toContain('Пусть сегодня будет немного цвета')
    expect(markup).not.toContain('Готовлю холст')

    const introStart = markup.indexOf('class="angel-intro')
    const introTagEnd = markup.indexOf('>', introStart)
    expect(markup.slice(introStart, introTagEnd)).toContain('--load-progress:0')
  })
})
