const DEFAULT_AUTH_URL = "http://127.0.0.1:8001";
const DEFAULT_API_URL = "http://127.0.0.1:8000";

function trimSlash(value: string): string {
  return value.replace(/\/+$/, "");
}

export const AUTH_URL = trimSlash(
  import.meta.env.VITE_AUTH_URL?.trim() || DEFAULT_AUTH_URL,
);

export const API_URL = trimSlash(
  import.meta.env.VITE_API_URL?.trim() || DEFAULT_API_URL,
);
