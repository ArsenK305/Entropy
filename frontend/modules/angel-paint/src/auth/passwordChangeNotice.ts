const PASSWORD_CHANGED_PARAMETER = 'password_changed'
export const PASSWORD_CHANGED_NOTICE = 'Пароль изменён. Войди с новым паролем.'

export function passwordChangedReturnUrl(href: string): string {
  const url = new URL(href)
  url.pathname = '/angel-paint/app/'
  url.searchParams.set(PASSWORD_CHANGED_PARAMETER, '1')
  return url.toString()
}

export function consumePasswordChangedNotice(href: string): {
  message: string
  cleanUrl: string
} | null {
  const url = new URL(href)
  if (url.searchParams.get(PASSWORD_CHANGED_PARAMETER) !== '1') return null

  url.searchParams.delete(PASSWORD_CHANGED_PARAMETER)
  return { message: PASSWORD_CHANGED_NOTICE, cleanUrl: url.toString() }
}
