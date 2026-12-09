import { useEffect, useState } from "react";
import { MapContainer, TileLayer } from "react-leaflet";
import { ApiError, fetchDevices, fetchTracks } from "../api/client";
import type {
  DeviceProperties,
  FeatureCollection,
  TrackProperties,
} from "../api/types";
import { clearSession } from "../auth/session";
import { DeviceCard } from "../components/DeviceCard";
import { MapLayers } from "../components/MapLayers";
import { loadSpecies, type Species } from "../species";

type MapShellProps = {
  accessToken: string;
  onLeave: () => void;
};

const emptyDevices: FeatureCollection<DeviceProperties> = {
  type: "FeatureCollection",
  features: [],
};

const emptyTracks: FeatureCollection<TrackProperties> = {
  type: "FeatureCollection",
  features: [],
};

function SpeciesSlot({ species }: { species: Species[] }) {
  if (species.length === 0) {
    return null;
  }

  return (
    <ul className="species">
      {species.map((item) => (
        <li key={item.common_name_ru}>{item.common_name_ru}</li>
      ))}
    </ul>
  );
}

function statusMessage(
  loading: boolean,
  error: string | null,
  deviceCount: number,
  trackCount: number,
  mappedDeviceCount: number,
): string {
  if (loading) {
    return "Загрузка устройств и треков…";
  }
  if (error) {
    return error;
  }
  if (deviceCount === 0 && trackCount === 0) {
    return "нет датчиков и треков";
  }
  if (mappedDeviceCount === 0 && trackCount === 0) {
    return "датчики без координат, треков нет";
  }
  if (mappedDeviceCount === 0) {
    return `треков: ${trackCount}; датчики без точек на карте`;
  }
  return `датчиков на карте: ${mappedDeviceCount}; треков: ${trackCount}`;
}

export function MapShell({ accessToken, onLeave }: MapShellProps) {
  const [species, setSpecies] = useState<Species[]>([]);
  const [devices, setDevices] = useState(emptyDevices);
  const [tracks, setTracks] = useState(emptyTracks);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<DeviceProperties | null>(null);

  useEffect(() => {
    let active = true;

    loadSpecies().then((list) => {
      if (active) {
        setSpecies(list);
      }
    });

    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    let active = true;

    setLoading(true);
    setError(null);

    Promise.all([fetchDevices(accessToken), fetchTracks(accessToken)])
      .then(([deviceCollection, trackCollection]) => {
        if (!active) {
          return;
        }
        setDevices(deviceCollection);
        setTracks(trackCollection);
      })
      .catch((err: unknown) => {
        if (!active) {
          return;
        }
        setDevices(emptyDevices);
        setTracks(emptyTracks);
        if (err instanceof ApiError) {
          setError(`Ошибка запроса к API: ${err.message}`);
        } else {
          setError("Не удалось связаться с API устройств и треков");
        }
      })
      .finally(() => {
        if (active) {
          setLoading(false);
        }
      });

    return () => {
      active = false;
    };
  }, [accessToken]);

  const mappedDeviceCount = devices.features.filter(
    (feature) => feature.geometry?.type === "Point",
  ).length;

  function handleLeave() {
    clearSession();
    onLeave();
  }

  return (
    <main className="map-screen">
      <header className="topbar">
        <p className="eyebrow">AI-bird</p>
        <h1>Карта</h1>
        <button type="button" onClick={handleLeave}>
          Выйти
        </button>
      </header>
      <p className={error ? "empty-state error-state" : "empty-state"}>
        {statusMessage(
          loading,
          error,
          devices.features.length,
          tracks.features.length,
          mappedDeviceCount,
        )}
      </p>
      <SpeciesSlot species={species} />
      <div className="map-area">
        <MapContainer center={[53.4, 59]} zoom={5} scrollWheelZoom>
          <TileLayer
            attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
            url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
          />
          {!loading && !error ? (
            <MapLayers
              devices={devices}
              tracks={tracks}
              onSelectDevice={setSelected}
            />
          ) : null}
        </MapContainer>
        {selected ? (
          <DeviceCard device={selected} onClose={() => setSelected(null)} />
        ) : null}
      </div>
    </main>
  );
}
