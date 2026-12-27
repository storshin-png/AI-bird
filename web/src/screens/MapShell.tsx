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
import { Brand } from "../components/Brand";
import { MapLayers } from "../components/MapLayers";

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

const sections = ["Обзор", "Датчики", "События", "Аккаунт"] as const;
const sectionSymbols = ["▤", "⌖", "≋", "◎"];

function trackLabel(level: string) {
  return ({ L0: "Направление звука", L1: "Сектор наблюдения", L2: "Оценка положения", L3: "Коридор наблюдений" } as Record<string, string>)[level] ?? "Наблюдение";
}

function bearingLabel(bearing: number | null) {
  return bearing == null ? "Направление неизвестно" : `Азимут ${Math.round(bearing) % 360}°`;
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
  const [section, setSection] = useState<(typeof sections)[number]>("Обзор");
  const [devices, setDevices] = useState(emptyDevices);
  const [tracks, setTracks] = useState(emptyTracks);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<DeviceProperties | null>(null);
  const [selectedTrack, setSelectedTrack] = useState<number | null>(null);
  const [demoAlertId, setDemoAlertId] = useState<string | null>(null);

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
  const recent = [...tracks.features].sort(
    (a, b) => Date.parse(b.properties.ts) - Date.parse(a.properties.ts),
  );
  const latest = (selectedTrack !== null ? recent[selectedTrack] : selected
    ? recent.find(({ properties }) => properties.device_id === selected.device_id)
    : recent[0])?.properties;
  const deviceById = new Map(devices.features.map(({ properties }) => [properties.device_id, properties]));
  const demoDevice = devices.features.find(({ geometry }) => geometry?.type === "Point")?.properties;

  function showDevice(id: string) {
    setSelectedTrack(null);
    setSelected(deviceById.get(id) ?? null);
    setSection("Обзор");
  }

  function handleLeave() {
    clearSession();
    onLeave();
  }

  return (
    <div className="dashboard">
      <aside className="sidebar">
        <Brand />
        <nav aria-label="Разделы">
          {sections.map((item, index) => (
            <button key={item} type="button" aria-current={item === section ? "page" : undefined}
              onClick={() => setSection(item)}><span aria-hidden="true">{sectionSymbols[index]}</span>{item}</button>
          ))}
        </nav>
      </aside>
      <main className="dashboard-main">
      <header className={section === "Обзор" ? "dashboard-header overview-heading" : "dashboard-header"}>
        {section === "Обзор" ? <div className="overview-title">
          <h1>Акустический мониторинг</h1>
        </div> : <h1>{section}</h1>}
        {section === "Обзор" && <div className="bearing-art" aria-hidden="true" />}
        {section === "Обзор" && <div className="overview-totals" aria-label="Сводка наблюдений">
          <div><strong>{loading || error ? "—" : devices.features.length}</strong><span>Датчики</span></div>
          <div><strong>{loading || error ? "—" : tracks.features.length}</strong><span>Треки в выборке</span></div>
        </div>}
      </header>
      {(loading || error || devices.features.length === 0 || mappedDeviceCount < devices.features.length) &&
      <p className={error ? "empty-state error-state" : "empty-state"}>
        {statusMessage(
          loading,
          error,
          devices.features.length,
          tracks.features.length,
          mappedDeviceCount,
        )}
      </p>}
      {section === "Обзор" && <>
      <div className="overview-grid">
      <section className="panel map-panel">
      <header className="map-panel-header">
        <h2>Карта наблюдений</h2>
        <button className="alert-preview" type="button" disabled={!demoDevice}
          aria-pressed={demoAlertId !== null}
          onClick={() => {
            if (demoAlertId) { setDemoAlertId(null); return; }
            if (demoDevice) {
              showDevice(demoDevice.device_id);
              setDemoAlertId(demoDevice.device_id);
            }
          }}>{demoAlertId ? "Скрыть демо-тревогу" : "Показать демо-тревогу"}</button>
        <span><i aria-hidden="true" />{mappedDeviceCount} на карте</span>
      </header>
      <div className="map-area">
        <MapContainer center={[53.4, 59]} zoom={5} scrollWheelZoom
          ref={(map) => { map?.attributionControl.setPrefix(false); }}>
          <TileLayer
            attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
            url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
          />
          {!loading && !error ? (
            <MapLayers
              devices={devices}
              tracks={tracks}
              selectedId={selected?.device_id}
              alertId={demoAlertId}
              onSelectDevice={(device) => { setSelectedTrack(null); setSelected(device); }}
            />
          ) : null}
        </MapContainer>
      </div>
      </section>
      <section className="panel sensor-panel">
        {selected && selected.device_id === demoAlertId &&
          <p className="alert-label" role="status">⚠ Демо-тревога</p>}
        <div className="observation" key={selectedTrack ?? selected?.device_id ?? "latest"}>
          <h2>{selectedTrack !== null ? "Выбранное наблюдение" : selected ? "Последний трек датчика" : "Последнее наблюдение"}</h2>
          {latest ? <>
            <strong>{deviceById.get(latest.device_id)?.name || latest.device_id}</strong>
            <time dateTime={latest.ts}>{new Date(latest.ts).toLocaleString("ru-RU")}</time>
            <dl>
              <div><dt>Тип наблюдения</dt><dd>{trackLabel(latest.level)}</dd></div>
              <div><dt>Направление</dt><dd>{bearingLabel(latest.bearing)}</dd></div>
            </dl>
          </> : <p>{loading ? "Загрузка…" : "Нет треков в выборке"}</p>}
        </div>
        {selected ? <DeviceCard device={selected} onClose={() => { setSelectedTrack(null); setSelected(null); }} />
          : <p>Нажмите на датчик на карте, чтобы открыть его данные.</p>}
      </section>
      </div>
      <section className="panel timeline">
        <header><h2>Свежие наблюдения</h2>
          <button type="button" onClick={() => setSection("События")}>Все события →</button>
        </header>
        {recent.length > 0 ? <div className="timeline-grid">
          {recent.slice(0, 6).map(({ id, properties }, index) => (
            <button type="button" key={id ?? index} disabled={!deviceById.has(properties.device_id)}
              aria-pressed={selectedTrack === index}
              onClick={() => { showDevice(properties.device_id); setSelectedTrack(index); }}>
              <time dateTime={properties.ts}>
                <b>{new Date(properties.ts).toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" })}</b>
                <span>{new Date(properties.ts).toLocaleDateString("ru-RU")}</span>
              </time>
              <strong>{trackLabel(properties.level)}</strong>
              <small>{bearingLabel(properties.bearing)}</small>
              <small>Датчик {properties.device_id}</small>
            </button>
          ))}
        </div> : <p>{loading ? "Загрузка…" : "Нет наблюдений в выборке"}</p>}
      </section>
      </>}
      {section === "Датчики" && <section className="panel records">
        {devices.features.map(({ properties }) => (
          <button key={properties.device_id} onClick={() => showDevice(properties.device_id)}>
            <strong>{properties.name || properties.device_id}</strong><span>{properties.status}</span>
          </button>
        ))}
      </section>}
      {section === "События" && <section className="panel records">
        <h2>Треки наблюдений</h2>
        {recent
          .map(({ id, properties }, index) => (
            <div key={id ?? index}><strong>{trackLabel(properties.level)} · {properties.device_id}</strong>
              <span>{properties.ts.replace("T", " ")}</span></div>
          ))}
      </section>}
      {section === "Аккаунт" && <section className="panel">
        <h2>Текущая сессия</h2>
        <button type="button" onClick={handleLeave}>Выйти</button>
      </section>}
      </main>
    </div>
  );
}
