import {
  createContext,
  type FormEvent,
  type ReactNode,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState
} from "react";
import { SessionRequestGuard } from "./sessionRequestGuard";
import { fetchWithTimeout } from "./fetchWithTimeout";
import { API_CONTRACT_MISMATCH_MESSAGE } from "../api-contract";
import {
  persistAuthenticatedUserId,
  requestAuthSessionRecheckForResponse,
  subscribeToAuthSessionRechecks,
  subscribeToAccountSessionChanges,
} from "./sessionStorage";

const localStorageOrNull = (): Storage | null => {
  try {
    return window.localStorage;
  } catch {
    return null;
  }
};

export interface EntropyUser {
  id: string;
  username: string;
  is_admin: boolean;
  skills: string[];
}

interface AuthSession {
  auth_enabled: boolean;
  authenticated: boolean;
  user: EntropyUser | null;
}

interface AuthContextValue {
  enabled: boolean;
  user: EntropyUser | null;
  logout: () => Promise<void>;
  changePassword: (currentPassword: string, newPassword: string) => Promise<void>;
}

const AuthContext = createContext<AuthContextValue>({
  enabled: false,
  user: null,
  logout: async () => undefined,
  changePassword: async () => undefined
});

const isUser = (value: unknown): value is EntropyUser => {
  if (!value || typeof value !== "object") return false;
  const user = value as Record<string, unknown>;
  return typeof user.id === "string"
    && typeof user.username === "string"
    && typeof user.is_admin === "boolean"
    && Array.isArray(user.skills)
    && user.skills.every((skill) => typeof skill === "string");
};

export const canAccessModule = (user: EntropyUser, skill: string) =>
  user.is_admin || user.skills.includes(skill);

export const isAuthSession = (value: unknown): value is AuthSession => {
  if (!value || typeof value !== "object") return false;
  const session = value as Record<string, unknown>;
  if (typeof session.auth_enabled !== "boolean" || typeof session.authenticated !== "boolean") return false;
  if (session.authenticated !== (session.user !== null)) return false;
  if (!session.auth_enabled && !session.authenticated) return false;
  if (session.user === null) return !session.authenticated;
  return isUser(session.user);
};

const responseError = async (response: Response, fallback: string) => {
  try {
    const payload = await response.json() as { error?: unknown };
    return typeof payload.error === "string" ? payload.error : fallback;
  } catch {
    return fallback;
  }
};

export function useEntropyAuth() {
  return useContext(AuthContext);
}

export function EntropyAuthGate({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<AuthSession | null>(null);
  const [loadError, setLoadError] = useState("");
  const [retry, setRetry] = useState(0);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [loginError, setLoginError] = useState("");
  const [loginNotice, setLoginNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const sessionRequestGuardRef = useRef<SessionRequestGuard | null>(null);
  if (sessionRequestGuardRef.current === null) {
    sessionRequestGuardRef.current = new SessionRequestGuard();
  }
  const sessionRequestGuard = sessionRequestGuardRef.current;

  useEffect(() => {
    const stopAccountSync = subscribeToAccountSessionChanges(
      window,
      localStorageOrNull(),
      () => window.location.reload(),
    );
    const stopSessionRecheck = subscribeToAuthSessionRechecks(
      window,
      () => {
        if (sessionRequestGuard.requestRecheck()) {
          setRetry((value) => value + 1);
        }
      },
    );
    return () => {
      stopAccountSync();
      stopSessionRecheck();
    };
  }, [sessionRequestGuard]);

  useEffect(() => {
    let cancelled = false;
    const requestGeneration = sessionRequestGuard.begin();
    const controller = new AbortController();
    // Keep an already authenticated workspace mounted while a 401-triggered
    // session check is in flight. The server response below will replace it
    // with the signed-out state if the cookie has actually expired.
    if (retry === 0) setSession(null);
    setLoadError("");
    fetchWithTimeout(fetch, "/api/auth/session", {
      credentials: "same-origin",
      cache: "no-store",
      signal: controller.signal,
    }).then(async (response) => {
      if (!response.ok) throw new Error("Не удалось проверить вход.");
      const payload: unknown = await response.json();
      if (!isAuthSession(payload)) throw new Error("Сервер вернул неверный статус входа.");
      if (!cancelled && sessionRequestGuard.isCurrent(requestGeneration)) {
        persistAuthenticatedUserId(localStorageOrNull(), payload.user?.id ?? null);
        setSession(payload);
      }
    }).catch((error: unknown) => {
      if (!cancelled && sessionRequestGuard.isCurrent(requestGeneration)) {
        setLoadError(error instanceof Error && error.message === API_CONTRACT_MISMATCH_MESSAGE
          ? API_CONTRACT_MISMATCH_MESSAGE
          : "Не удалось связаться с Entropy. Проверь подключение и попробуй снова.");
      }
    }).finally(() => {
      sessionRequestGuard.finish(requestGeneration);
    });
    return () => {
      cancelled = true;
      controller.abort();
    };
  }, [retry, sessionRequestGuard]);

  const logout = useCallback(async () => {
    const response = await fetchWithTimeout(fetch, "/api/auth/logout", {
      method: "POST",
      credentials: "same-origin"
    });
    if (!response.ok) throw new Error("Не удалось завершить сеанс.");
    sessionRequestGuard.invalidate();
    persistAuthenticatedUserId(localStorageOrNull(), null);
    setSession({ auth_enabled: true, authenticated: false, user: null });
    setPassword("");
  }, [sessionRequestGuard]);

  const changePassword = useCallback(async (currentPassword: string, newPassword: string) => {
    const response = await fetchWithTimeout(fetch, "/api/auth/password", {
      method: "POST",
      credentials: "same-origin",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ current_password: currentPassword, new_password: newPassword })
    });
    requestAuthSessionRecheckForResponse(window, response);
    if (!response.ok) throw new Error(await responseError(response, "Не удалось сменить пароль."));
    const payload: unknown = await response.json();
    if (!payload || typeof payload !== "object" || (payload as Record<string, unknown>).authenticated !== false) {
      throw new Error("Сервер не подтвердил смену пароля.");
    }
    sessionRequestGuard.invalidate();
    setLoginNotice("Пароль изменён. Войди с новым паролем.");
    persistAuthenticatedUserId(localStorageOrNull(), null);
    setSession({ auth_enabled: true, authenticated: false, user: null });
    setPassword("");
  }, [sessionRequestGuard]);

  const isAngelPaintRoute = window.location.pathname.startsWith("/angel-paint/app");
  useEffect(() => {
    if (session?.auth_enabled && session.user && !session.user.is_admin && !isAngelPaintRoute) {
      window.location.replace("/angel-paint/app/");
    }
  }, [session, isAngelPaintRoute]);

  const login = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    setBusy(true);
    setLoginError("");
    setLoginNotice("");
    try {
      const response = await fetchWithTimeout(fetch, "/api/auth/login", {
        method: "POST",
        credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username: username.trim(), password })
      });
      if (!response.ok) throw new Error(await responseError(response, "Не удалось войти."));
      const payload: unknown = await response.json();
      if (!payload || typeof payload !== "object") throw new Error("Сервер вернул неверный ответ.");
      const result = payload as Record<string, unknown>;
      if (result.authenticated !== true || !isUser(result.user)) {
        throw new Error("Сервер вернул неверный ответ.");
      }
      sessionRequestGuard.invalidate();
      persistAuthenticatedUserId(localStorageOrNull(), result.user.id);
      setSession({ auth_enabled: true, authenticated: true, user: result.user });
      setPassword("");
    } catch (error) {
      setLoginError(error instanceof Error ? error.message : "Не удалось войти.");
    } finally {
      setBusy(false);
    }
  };

  if (!session && loadError) {
    return <main className="entropy-auth-screen"><section className="entropy-auth-card" role="alert">
      <span className="entropy-auth-mark" aria-hidden="true">E</span>
      <p className="entropy-auth-eyebrow">ENTROPY</p>
      <h1>Нет подключения</h1>
      <p className="entropy-auth-description">{loadError}</p>
      <button className="entropy-auth-submit" type="button" onClick={() => setRetry((value) => value + 1)}>Повторить</button>
      <a className="entropy-auth-demo" href="/demo/">Посмотреть демо</a>
    </section></main>;
  }

  if (!session) {
    return <main className="entropy-auth-screen" aria-busy="true"><div className="entropy-auth-loading" role="status">Проверяю сеанс…</div></main>;
  }

  if (session.auth_enabled && !session.authenticated) {
    return <main className="entropy-auth-screen">
      <section className="entropy-auth-card">
        <span className="entropy-auth-mark" aria-hidden="true">E</span>
        <p className="entropy-auth-eyebrow">ENTROPY WORKSPACE</p>
        <h1>Войти в Entropy</h1>
        <p className="entropy-auth-description">Войди, чтобы открыть рабочее пространство.</p>
        {loginNotice && <p className="entropy-auth-success" role="status">{loginNotice}</p>}
        <form className="entropy-auth-form" onSubmit={(event) => void login(event)}>
          <label>Логин или email
            <input autoComplete="username" maxLength={32} value={username} onChange={(event) => setUsername(event.target.value)} required />
          </label>
          <label>Пароль
            <input type="password" autoComplete="current-password" value={password} onChange={(event) => setPassword(event.target.value)} required />
          </label>
          {loginError && <p className="entropy-auth-error" role="alert">{loginError}</p>}
          <button className="entropy-auth-submit" type="submit" disabled={busy}>{busy ? "Входим…" : "Войти"}</button>
        </form>
        <a className="entropy-auth-demo" href="/demo/">Посмотреть демо</a>
        <p className="entropy-auth-demo-description">Попробуй интерфейс на вымышленных данных без регистрации.</p>
      </section>
    </main>;
  }

  if (
    session.auth_enabled
    && session.user
    && !session.user.is_admin
    && isAngelPaintRoute
    && !canAccessModule(session.user, "angel_paint")
  ) {
    return <main className="entropy-auth-screen"><section className="entropy-auth-card" role="alert">
      <span className="entropy-auth-mark" aria-hidden="true">E</span>
      <p className="entropy-auth-eyebrow">ENTROPY WORKSPACE</p>
      <h1>Модуль не подключён</h1>
      <p className="entropy-auth-description">Попроси администратора добавить Angel Paint к этому аккаунту.</p>
      <button className="entropy-auth-submit" type="button" onClick={() => void logout().catch(() => window.location.reload())}>Выйти</button>
    </section></main>;
  }

  if (session.auth_enabled && session.user && !session.user.is_admin && !isAngelPaintRoute) {
    return <main className="entropy-auth-screen" aria-busy="true"><div className="entropy-auth-loading" role="status">Открываю твой модуль…</div></main>;
  }

  const value: AuthContextValue = {
    enabled: session.auth_enabled,
    user: session.user,
    logout,
    changePassword
  };
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
