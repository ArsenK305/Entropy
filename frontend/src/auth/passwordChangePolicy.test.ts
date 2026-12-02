import { describe, expect, it } from "vitest";
import {
  PASSWORD_CHANGE_MAX_LENGTH,
  PASSWORD_CHANGE_MIN_LENGTH,
  validatePasswordChange,
} from "./passwordChangePolicy";

describe("password change form policy", () => {
  it("requires the new password and confirmation to match", () => {
    expect(validatePasswordChange("a new long password", "another long password"))
      .toBe("Новые пароли не совпадают.");
  });

  it("rejects passwords shorter than the server minimum", () => {
    expect(validatePasswordChange("x".repeat(PASSWORD_CHANGE_MIN_LENGTH - 1), "x".repeat(PASSWORD_CHANGE_MIN_LENGTH - 1)))
      .toContain(`от ${PASSWORD_CHANGE_MIN_LENGTH} до ${PASSWORD_CHANGE_MAX_LENGTH}`);
  });

  it("accepts both password length boundaries", () => {
    const minimum = "x".repeat(PASSWORD_CHANGE_MIN_LENGTH);
    const maximum = "x".repeat(PASSWORD_CHANGE_MAX_LENGTH);

    expect(validatePasswordChange(minimum, minimum)).toBeNull();
    expect(validatePasswordChange(maximum, maximum)).toBeNull();
  });

  it("rejects passwords longer than the server maximum", () => {
    const tooLong = "x".repeat(PASSWORD_CHANGE_MAX_LENGTH + 1);

    expect(validatePasswordChange(tooLong, tooLong))
      .toContain(`от ${PASSWORD_CHANGE_MIN_LENGTH} до ${PASSWORD_CHANGE_MAX_LENGTH}`);
  });
});
