export type GeoJsonGeometry =
  | {
      type: "Point";
      coordinates: [number, number];
    }
  | {
      type: "LineString";
      coordinates: [number, number][];
    }
  | {
      type: "Polygon";
      coordinates: [number, number][][];
    };

export type DeviceProperties = {
  device_id: string;
  name: string | null;
  client_id: string | null;
  orientation_deg: number | null;
  installed_at: string | null;
  status: "registered" | "active" | "maintenance" | "retired" | string;
  firmware_version: string | null;
  notes: string | null;
};

export type TrackProperties = {
  device_id: string;
  ts: string;
  level: "L0" | "L1" | string;
  bearing: number | null;
  bearing_change: number | null;
};

export type Feature<P> = {
  type: "Feature";
  id?: string | number;
  geometry: GeoJsonGeometry | null;
  properties: P;
};

export type FeatureCollection<P> = {
  type: "FeatureCollection";
  features: Feature<P>[];
};

export type TokenResponse = {
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_in: number;
};
