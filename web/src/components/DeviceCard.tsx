import type { DeviceProperties } from "../api/types";

type DeviceCardProps = {
  device: DeviceProperties;
  onClose: () => void;
};

export function DeviceCard({ device, onClose }: DeviceCardProps) {
  return (
    <aside className="device-card" aria-label="Карточка устройства">
      <div className="device-card-head">
        <h2>{device.name || device.device_id}</h2>
        <button type="button" onClick={onClose} aria-label="Закрыть карточку" title="Закрыть карточку">
          ×
        </button>
      </div>
      <dl>
        <div>
          <dt>ID</dt>
          <dd>{device.device_id}</dd>
        </div>
        <div>
          <dt>Статус</dt>
          <dd>{device.status}</dd>
        </div>
        <div>
          <dt>Ориентация</dt>
          <dd>{device.orientation_deg ?? "—"}</dd>
        </div>
        <div>
          <dt>Прошивка</dt>
          <dd>{device.firmware_version ?? "—"}</dd>
        </div>
        <div>
          <dt>Установлен</dt>
          <dd>{device.installed_at ?? "—"}</dd>
        </div>
        <div>
          <dt>Заметки</dt>
          <dd>{device.notes ?? "—"}</dd>
        </div>
      </dl>
    </aside>
  );
}
