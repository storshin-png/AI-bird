import { useState, type FormEvent } from "react";
import { ApiError, login } from "../api/client";
import { writeSession, type SessionTokens } from "../auth/session";

type LoginStubProps = {
  onEnter: (tokens: SessionTokens) => void;
};

export function LoginStub({ onEnter }: LoginStubProps) {
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    setBusy(true);

    const form = new FormData(event.currentTarget);
    const email = String(form.get("email") ?? "").trim();
    const password = String(form.get("password") ?? "");

    try {
      const tokens = await login(email, password);
      const session: SessionTokens = {
        accessToken: tokens.access_token,
        refreshToken: tokens.refresh_token,
      };
      writeSession(session);
      onEnter(session);
    } catch (err) {
      if (err instanceof ApiError) {
        setError(
          err.status === 401
            ? "Неверный логин или пароль"
            : `Ошибка входа: ${err.message}`,
        );
      } else {
        setError("Не удалось связаться с сервисом входа");
      }
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="login">
      <form className="login-card" onSubmit={handleSubmit}>
        <p className="eyebrow">AI-bird</p>
        <h1>Вход</h1>
        <p className="note">Демо-стенд: проверка через Backend auth.</p>
        <label>
          Почта
          <input
            type="email"
            name="email"
            autoComplete="username"
            required
            disabled={busy}
          />
        </label>
        <label>
          Пароль
          <input
            type="password"
            name="password"
            autoComplete="current-password"
            required
            disabled={busy}
          />
        </label>
        {error ? <p className="form-error">{error}</p> : null}
        <button type="submit" disabled={busy}>
          {busy ? "Вход…" : "Войти"}
        </button>
      </form>
    </main>
  );
}
