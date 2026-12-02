import { describe, expect, it } from 'vitest'
import {
  consumePasswordChangedNotice,
  passwordChangedReturnUrl
} from './passwordChangeNotice'

describe('Angel Paint password-change return notice', () => {
  it('returns to the login route while preserving unrelated URL state', () => {
    expect(passwordChangedReturnUrl('https://entropy.example/angel-paint/app/?theme=rose#login'))
      .toBe('https://entropy.example/angel-paint/app/?theme=rose&password_changed=1#login')
  })

  it('consumes the success marker and returns a clean login URL', () => {
    expect(consumePasswordChangedNotice('https://entropy.example/angel-paint/app/?theme=rose&password_changed=1#login'))
      .toEqual({
        message: 'Пароль изменён. Войди с новым паролем.',
        cleanUrl: 'https://entropy.example/angel-paint/app/?theme=rose#login'
      })
  })

  it('does not show a success message without the explicit marker', () => {
    expect(consumePasswordChangedNotice('https://entropy.example/angel-paint/app/?theme=rose'))
      .toBeNull()
  })
})
