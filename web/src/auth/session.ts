const ACCESS_KEY = "aibird.access_token";
const REFRESH_KEY = "aibird.refresh_token";

export type SessionTokens = {
  accessToken: string;
  refreshToken: string | null;
};

export function readSession(): SessionTokens | null {
  const accessToken = sessionStorage.getItem(ACCESS_KEY);
  if (!accessToken) {
    return null;
  }
  return {
    accessToken,
    refreshToken: sessionStorage.getItem(REFRESH_KEY),
  };
}

export function writeSession(tokens: SessionTokens): void {
  sessionStorage.setItem(ACCESS_KEY, tokens.accessToken);
  if (tokens.refreshToken) {
    sessionStorage.setItem(REFRESH_KEY, tokens.refreshToken);
  } else {
    sessionStorage.removeItem(REFRESH_KEY);
  }
}

export function clearSession(): void {
  sessionStorage.removeItem(ACCESS_KEY);
  sessionStorage.removeItem(REFRESH_KEY);
}
