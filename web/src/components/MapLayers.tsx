import L from "leaflet";
import { useEffect, useMemo } from "react";
import { GeoJSON, useMap } from "react-leaflet";
import type {
  DeviceProperties,
  Feature,
  FeatureCollection,
  TrackProperties,
} from "../api/types";

const STATUS_COLORS: Record<string, string> = {
  active: "#1f7a4c",
  registered: "#2f6fed",
  maintenance: "#c47a12",
  retired: "#6b7280",
};

type MapLayersProps = {
  devices: FeatureCollection<DeviceProperties>;
  tracks: FeatureCollection<TrackProperties>;
  onSelectDevice: (device: DeviceProperties) => void;
};

function deviceColor(status: string): string {
  return STATUS_COLORS[status] ?? "#234237";
}

function FitBounds({
  devices,
  tracks,
}: {
  devices: FeatureCollection<DeviceProperties>;
  tracks: FeatureCollection<TrackProperties>;
}) {
  const map = useMap();

  useEffect(() => {
    const points: L.LatLngExpression[] = [];

    for (const feature of devices.features) {
      if (feature.geometry?.type === "Point") {
        const [lon, lat] = feature.geometry.coordinates;
        points.push([lat, lon]);
      }
    }

    for (const feature of tracks.features) {
      if (!feature.geometry) {
        continue;
      }
      if (feature.geometry.type === "LineString") {
        for (const [lon, lat] of feature.geometry.coordinates) {
          points.push([lat, lon]);
        }
      }
      if (feature.geometry.type === "Polygon") {
        for (const ring of feature.geometry.coordinates) {
          for (const [lon, lat] of ring) {
            points.push([lat, lon]);
          }
        }
      }
    }

    if (points.length === 0) {
      return;
    }

    if (points.length === 1) {
      map.setView(points[0], 12);
      return;
    }

    map.fitBounds(L.latLngBounds(points), { padding: [40, 40], maxZoom: 14 });
  }, [devices, tracks, map]);

  return null;
}

export function MapLayers({ devices, tracks, onSelectDevice }: MapLayersProps) {
  const devicesWithPoint = useMemo(
    () => ({
      type: "FeatureCollection" as const,
      features: devices.features.filter(
        (feature): feature is Feature<DeviceProperties> & {
          geometry: { type: "Point"; coordinates: [number, number] };
        } => feature.geometry?.type === "Point",
      ),
    }),
    [devices],
  );

  return (
    <>
      <FitBounds devices={devices} tracks={tracks} />
      <GeoJSON
        key={`tracks-${tracks.features.length}`}
        data={tracks as unknown as GeoJSON.FeatureCollection}
        style={(feature) => {
          const level = feature?.properties?.level;
          if (level === "L1") {
            return {
              color: "#8a3a1c",
              weight: 2,
              fillColor: "#c45c2a",
              fillOpacity: 0.28,
              opacity: 0.85,
            };
          }
          return {
            color: "#1d4f91",
            weight: 3,
            opacity: 0.9,
          };
        }}
      />
      <GeoJSON
        key={`devices-${devicesWithPoint.features.length}`}
        data={devicesWithPoint as unknown as GeoJSON.FeatureCollection}
        pointToLayer={(feature, latlng) => {
          const status = String(feature.properties?.status ?? "");
          return L.circleMarker(latlng, {
            radius: 8,
            color: "#f7f4ec",
            weight: 2,
            fillColor: deviceColor(status),
            fillOpacity: 1,
          });
        }}
        onEachFeature={(feature, layer) => {
          layer.on("click", () => {
            onSelectDevice(feature.properties as DeviceProperties);
          });
        }}
      />
    </>
  );
}
