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
  selectedId?: string;
  alertId?: string | null;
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

export function MapLayers({ devices, tracks, onSelectDevice, selectedId, alertId }: MapLayersProps) {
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
          if (feature?.geometry?.type === "Polygon") {
            return {
              color: "#4b64a8",
              weight: 1,
              fillColor: "#779aff",
              fillOpacity: 0.12,
              opacity: 0.48,
              lineJoin: "round",
            };
          }
          return {
            color: "#315381",
            weight: 1.5,
            opacity: 0.62,
            dashArray: "5 5",
            lineCap: "round",
          };
        }}
      />
      <GeoJSON
        key={`devices-${devicesWithPoint.features.length}-${selectedId ?? ""}-${alertId ?? ""}`}
        data={devicesWithPoint as unknown as GeoJSON.FeatureCollection}
        pointToLayer={(feature, latlng) => {
          const status = String(feature.properties?.status ?? "");
          const selected = feature.properties?.device_id === selectedId;
          const alert = feature.properties?.device_id === alertId;
          return L.circleMarker(latlng, {
            radius: alert || selected ? 11 : 8,
            color: alert ? "#9a3412" : selected ? "#14284d" : "#f7f4ec",
            weight: alert ? 4 : 2,
            fillColor: alert ? "#fbbf24" : selected ? "#77aaff" : deviceColor(status),
            fillOpacity: 1,
            className: alert ? "sensor-marker-alert" : selected ? "sensor-marker-selected" : undefined,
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
