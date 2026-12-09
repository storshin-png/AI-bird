import { API_URL, AUTH_URL } from "../config";
import type {
  DeviceProperties,
  FeatureCollection,
  TokenResponse,
  TrackProperties,
} from "./types";

export class ApiError extends Error {
  status: number;

  constructor(message: string, status: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

async function readError(response: Response): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: unknown };
    if (typeof body.detail === "string") {
      return body.detail;
    }
  } catch {
    // ignore non-JSON
  }
  return `HTTP ${response.status}`;
}

export async function login(email: string, password: string): Promise<TokenResponse> {
  const response = await fetch(`${AUTH_URL}/api/v1/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ email, password }),
  });

  if (!response.ok) {
    throw new ApiError(await readError(response), response.status);
  }

  return (await response.json()) as TokenResponse;
}

async function authorizedGet<T>(path: string, accessToken: string): Promise<T> {
  const response = await fetch(`${API_URL}${path}`, {
    headers: { Authorization: `Bearer ${accessToken}` },
  });

  if (!response.ok) {
    throw new ApiError(await readError(response), response.status);
  }

  return (await response.json()) as T;
}

export function fetchDevices(
  accessToken: string,
): Promise<FeatureCollection<DeviceProperties>> {
  return authorizedGet("/api/v1/devices?format=geojson&limit=500", accessToken);
}

export function fetchTracks(
  accessToken: string,
): Promise<FeatureCollection<TrackProperties>> {
  return authorizedGet("/api/v1/tracks?limit=100", accessToken);
}
