export const PASSWORD_CHANGE_MIN_LENGTH = 10;
export const PASSWORD_CHANGE_MAX_LENGTH = 256;

export function validatePasswordChange(
  newPassword: string,
  confirmation: string,
): string | null {
  if (newPassword !== confirmation) {
    return "Новые пароли не совпадают.";
  }
  if (
    newPassword.length < PASSWORD_CHANGE_MIN_LENGTH ||
    newPassword.length > PASSWORD_CHANGE_MAX_LENGTH
  ) {
    return `Новый пароль должен содержать от ${PASSWORD_CHANGE_MIN_LENGTH} до ${PASSWORD_CHANGE_MAX_LENGTH} символов.`;
  }
  return null;
}
