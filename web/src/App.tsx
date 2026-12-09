import { useState } from "react";
import { clearSession, readSession, type SessionTokens } from "./auth/session";
import { LoginStub } from "./screens/LoginStub";
import { MapShell } from "./screens/MapShell";

export function App() {
  const [session, setSession] = useState<SessionTokens | null>(() => readSession());

  if (!session) {
    return <LoginStub onEnter={setSession} />;
  }

  return (
    <MapShell
      accessToken={session.accessToken}
      onLeave={() => {
        clearSession();
        setSession(null);
      }}
    />
  );
}
