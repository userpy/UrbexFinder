"use client";
import { useEffect, useRef, useState } from "react";
import {
  Compass,
  ExternalLink,
  History as HistoryIcon,
  RefreshCw,
  X,
} from "lucide-react";
import type { FeatureCollection, Point } from "geojson";
import { api } from "@/shared/api";
import { MapPanel } from "@/widgets/map";
import Link from "next/link";
import { useFeatures } from "@/entities/features";

const statuses = {
  planned: { label: "Запланировано расселение", color: "#F87171" },
  unknown: { label: "Не определён", color: "#A855F7" },
  in_progress: { label: "Идёт расселение", color: "#facc15" },
  completed: { label: "Полностью расселён", color: "#4ade80" },
};
type Status = keyof typeof statuses;
type Building = {
  id: number;
  address: string;
  latitude: number;
  longitude: number;
  district: string;
  area: string;
  status: Status;
  status_is_inferred: boolean;
  demolished: boolean;
  planned_period: string | null;
  completed_at: string | null;
  source: string;
  source_url: string;
  original_url: string;
  evidence: string;
  last_checked_at: string;
  source_verified_at: string;
  coordinates_source_url: string;
};
type Data = FeatureCollection<Point, Building> & { total: number };
type Statistics = {
  sources: {
    source: string;
    error: string | null;
    last_success_at: string | null;
  }[];
};
type History = {
  id: number;
  previous_status: Status | null;
  status: Status;
  status_is_inferred: boolean;
  demolished: boolean;
  previous_demolished: boolean | null;
  detected_at: string;
  source_verified_at: string;
  source_url: string;
  evidence: string;
};
const empty: Data = { type: "FeatureCollection", features: [], total: 0 };
const noPlaces: [] = [];
const date = (value: string | null) =>
  value ? new Date(value).toLocaleDateString("ru-RU") : "Не указана";
const dateTime = (value: string | Date | null) =>
  value
    ? new Date(value).toLocaleString("ru-RU", {
        dateStyle: "short",
        timeStyle: "short",
      })
    : "Не указано";
const sourceMapUrl =
  "https://marker.mosmap.ru/api/get_objects.php?url=renovation";
export function Renovation() {
  const { features, error, refresh } = useFeatures();
  if (!features)
    return (
      <main className="page">
        {error ? (
          <p role="alert">
            {error} <button onClick={() => void refresh()}>Повторить</button>
          </p>
        ) : (
          <p role="status">Загрузка…</p>
        )}
      </main>
    );
  if (!features.renovation)
    return (
      <main className="page">
        <h1>Раздел «Выселенки» отключён</h1>
        <p>Администратор временно отключил этот раздел.</p>
        <Link href="/">Вернуться на карту</Link>
      </main>
    );
  return <RenovationMap />;
}

function RenovationMap() {
  const [bounds, setBounds] = useState("36.7,54.9,38.3,56.5");
  const [data, setData] = useState<Data>(empty);
  const [stats, setStats] = useState<Statistics | null>(null);
  const [selected, setSelected] = useState<number | null>(null);
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [clustered, setClustered] = useState(true);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  const [resultVersion, setResultVersion] = useState("");
  const [statusEnabled, setStatusEnabled] = useState<Record<Status, boolean>>({
    planned: true,
    in_progress: true,
    completed: true,
    unknown: true,
  });
  const requestKey = `${bounds}|${retry}`;
  const busy = loading || resultVersion !== requestKey;
  const visibleData = {
    ...data,
    features: data.features
      .filter(({ properties }) => statusEnabled[properties.status])
      .map((feature) => ({
        ...feature,
        properties: {
          ...feature.properties,
          source_color: statuses[feature.properties.status].color,
        },
      })),
  };

  useEffect(() => {
    const timer = setInterval(() => setRetry((r) => r + 1), 60_000);
    return () => clearInterval(timer);
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    const timer = setTimeout(async () => {
      setLoading(true);
      setError("");
      try {
        const filter = new URLSearchParams();
        filter.set("bbox", bounds);
        const statsRequest = api<Statistics>(
          `/renovation/statistics?${filter}`,
          { signal: controller.signal },
        );
        const loadMap = async () => {
          const result: Data = { ...empty, features: [] };
          for (let offset = 0; ; offset += 1000) {
            const page = await api<Data>(
              `/renovation/geojson?${filter}&limit=1000&offset=${offset}`,
              { signal: controller.signal },
            );
            result.features.push(...page.features);
            result.total = page.total;
            if (result.features.length >= page.total) break;
            if (page.features.length === 0)
              throw new Error(
                "Данные изменились во время загрузки. Повторите запрос.",
              );
            if (offset >= 99000)
              throw new Error("Слишком много объектов. Приблизьте карту.");
          }
          return result;
        };
        const [collection, statistics] = await Promise.all([
          loadMap(),
          statsRequest,
        ]);
        if (controller.signal.aborted) return;
        setData(collection);
        setStats(statistics);
        setResultVersion(requestKey);
      } catch (cause) {
        if (!controller.signal.aborted)
          setError(
            cause instanceof Error
              ? cause.message
              : "Не удалось загрузить дома",
          );
      } finally {
        if (!controller.signal.aborted) setLoading(false);
      }
    }, 250);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [bounds, retry, requestKey]);

  return (
    <main className="renovation-page">
      <button
        className="renovation-mobile-toggle"
        aria-expanded={sidebarOpen}
        aria-controls="renovation-sidebar"
        onClick={() => setSidebarOpen((open) => !open)}
      >
        {sidebarOpen ? <X size={16} /> : <HistoryIcon size={16} />}
        {sidebarOpen ? "Вернуться к карте" : "Фильтры и события"}
      </button>
      <aside
        id="renovation-sidebar"
        className={`renovation-sidebar${sidebarOpen ? " is-open" : ""}`}
        aria-label="Фильтры и события выселенок"
      >
        <div className="renovation-heading">
          <span className="eyebrow">РЕНОВАЦИЯ · МОСКВА</span>
          <h1>Карта выселенок</h1>
          <p>
            Статусы расселения по опубликованным сведениям. Снесённые дома
            скрыты. Статусы MosMap предполагаются по цвету.
          </p>
        </div>
        <div className="renovation-filters">
          <section
            className="renovation-map-statuses"
            aria-label="Статусы расселения"
          >
            <h2>Статусы точек</h2>
            {(
              Object.entries(statuses) as [Status, (typeof statuses)[Status]][]
            ).map(([status, info]) => (
              <label key={status}>
                <input
                  type="checkbox"
                  checked={statusEnabled[status]}
                  onChange={(event) =>
                    setStatusEnabled((current) => ({
                      ...current,
                      [status]: event.target.checked,
                    }))
                  }
                />
                <span
                  className="renovation-dot"
                  style={{ backgroundColor: info.color }}
                  aria-hidden="true"
                />
                {info.label}
              </label>
            ))}
          </section>
          {error && (
            <div className="renovation-notice" role="alert">
              {error}. Показаны последние загруженные данные.{" "}
              <button onClick={() => setRetry((r) => r + 1)}>Повторить</button>
            </div>
          )}
          {stats?.sources.some((s) => s.error) && (
            <p className="renovation-notice" role="alert">
              Источник временно недоступен. Сохранены последние успешно
              полученные сведения.
            </p>
          )}
          {!busy && !error && !data.total && (
            <p className="renovation-notice">
              В этой области пока нет загруженных домов. Попробуйте изменить
              масштаб карты.
            </p>
          )}
        </div>
        <StatusEvents
          selected={selected}
          onSelect={(id) => {
            setSelected(id);
            setSidebarOpen(false);
          }}
        />
      </aside>
      <section className="renovation-map" aria-label="Карта выселенок Москвы">
        <MapPanel
          data={visibleData}
          places={noPlaces}
          markerMode="renovation"
          clusterDataLocally
          clustered={clustered}
          selected={selected}
          onSelect={setSelected}
          onBounds={setBounds}
          showLabel
          labelText="КАРТА ВЫСЕЛЕНОК"
          onClusterChange={setClustered}
          pointHint="Нажмите на маркер, чтобы открыть карточку дома"
        />
        <div className="renovation-map-caption">
          {busy && !error
            ? "Загрузка…"
            : `Домов: ${visibleData.features.length}`}{" "}
          ·{" "}
          <a href={sourceMapUrl} target="_blank" rel="noreferrer">
            Источник MosMap
          </a>
        </div>
      </section>
      {selected !== null ? (
        <BuildingCard
          key={selected}
          id={selected}
          close={() => setSelected(null)}
        />
      ) : (
        <aside
          className="renovation-detail detail-idle"
          aria-label="Карточка не выбрана"
        >
          <Compass size={42} />
          <span className="eyebrow">КАРТА ВЫСЕЛЕНОК</span>
          <h2>
            Выберите точку
            <br />
            для просмотра статуса
          </h2>
          <p>Нажмите на маркер или используйте поиск по адресу.</p>
          <div className="idle-line" />
          <small>Статусы MosMap имеют оценочный характер.</small>
        </aside>
      )}
    </main>
  );
}

type StatusEvent = History & { building_id: number; address: string };

function StatusEvents({
  selected,
  onSelect,
}: {
  selected: number | null;
  onSelect: (id: number) => void;
}) {
  const [events, setEvents] = useState<StatusEvent[] | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(false);
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    let pending = false;
    const refresh = async () => {
      if (pending) return;
      pending = true;
      setLoading(true);
      try {
        const result = await api<{ items: StatusEvent[] }>(
          "/renovation/events?limit=20",
          { signal: controller.signal },
        );
        if (!controller.signal.aborted) {
          setEvents(result.items);
          setError(false);
        }
      } catch {
        if (!controller.signal.aborted) setError(true);
      } finally {
        pending = false;
        if (!controller.signal.aborted) setLoading(false);
      }
    };
    void refresh();
    const timer = setInterval(() => void refresh(), 60_000);
    return () => {
      clearInterval(timer);
      controller.abort();
    };
  }, [retry]);

  return (
    <section
      className="renovation-events"
      aria-labelledby="renovation-events-title"
    >
      <div className="renovation-events-heading">
        <h2 id="renovation-events-title">
          <HistoryIcon size={16} /> События
        </h2>
        <button
          className="renovation-events-refresh"
          aria-label="Обновить события"
          title="Обновить события"
          disabled={loading}
          onClick={() => setRetry((value) => value + 1)}
        >
          <RefreshCw size={14} />
        </button>
      </div>
      <p className="renovation-events-caption">
        Последние 20 изменений · вся Москва
      </p>
      {error && (
        <p className="renovation-notice" role="alert">
          Не удалось обновить события.
          {events !== null && " Показаны ранее загруженные сведения."}{" "}
          <button
            disabled={loading}
            onClick={() => setRetry((value) => value + 1)}
          >
            Повторить
          </button>
        </p>
      )}
      {events === null && loading && (
        <p className="renovation-notice" role="status">
          Загрузка событий…
        </p>
      )}
      {events?.length === 0 && (
        <p className="renovation-events-empty">
          Изменений статусов пока нет. Они появятся здесь после обновления
          данных источников.
        </p>
      )}
      {!!events?.length && (
        <ol
          className="renovation-events-list"
          aria-label="Последние изменения статусов"
        >
          {events.map((event) => (
            <li key={event.id}>
              <button
                className="renovation-event"
                aria-pressed={selected === event.building_id}
                onClick={() => onSelect(event.building_id)}
              >
                <span className="renovation-event-address">
                  {event.address}
                </span>
                <time
                  dateTime={event.detected_at}
                  title="Время обнаружения изменения"
                >
                  {dateTime(event.detected_at)}
                </time>
                {event.previous_status &&
                  event.previous_status !== event.status && (
                    <span className="renovation-event-previous">
                      {statuses[event.previous_status].label} →
                    </span>
                  )}
                <span className="renovation-event-status">
                  <span
                    className="renovation-dot"
                    style={{ backgroundColor: statuses[event.status].color }}
                    aria-hidden="true"
                  />
                  {statuses[event.status].label}
                </span>
                {event.demolished !== event.previous_demolished && (
                  <span className="renovation-event-note">
                    {event.demolished ? "Снесён" : "Снос отменён источником"}
                  </span>
                )}
                {event.status_is_inferred && (
                  <span className="renovation-event-note">
                    Предположительно · по цвету источника
                  </span>
                )}
              </button>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}

function BuildingCard({ id, close }: { id: number; close: () => void }) {
  const [building, setBuilding] = useState<Building | null>(null);
  const [history, setHistory] = useState<History[]>([]);
  const [historyTotal, setHistoryTotal] = useState(0);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  const [historyError, setHistoryError] = useState("");
  const [moreLoading, setMoreLoading] = useState(false);
  const closeButton = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    closeButton.current?.focus();
  }, []);
  useEffect(() => {
    const controller = new AbortController();
    Promise.all([
      api<Building>(`/renovation/buildings/${id}`, {
        signal: controller.signal,
      }),
      api<{ items: History[]; total: number }>(
        `/renovation/buildings/${id}/history?limit=20`,
        { signal: controller.signal },
      ),
    ])
      .then(([b, h]) => {
        if (!controller.signal.aborted) {
          setBuilding(b);
          setHistory(h.items);
          setHistoryTotal(h.total);
          setError("");
        }
      })
      .catch((cause) => {
        if (!controller.signal.aborted) setError(cause.message);
      });
    return () => controller.abort();
  }, [id, retry]);
  return (
    <section
      className="renovation-card renovation-detail"
      aria-label="Карточка здания"
      onKeyDown={(e) => {
        if (e.key === "Escape") close();
      }}
    >
      <button
        ref={closeButton}
        className="renovation-close"
        onClick={close}
        aria-label="Закрыть карточку"
      >
        <X size={20} />
      </button>
      {error ? (
        <p role="alert">
          {error}{" "}
          <button onClick={() => setRetry((r) => r + 1)}>Повторить</button>
        </p>
      ) : !building ? (
        <p role="status">Загрузка карточки…</p>
      ) : (
        <>
          <span className="eyebrow">
            {building.district} · {building.area}
          </span>
          <h2>{building.address}</h2>
          <p className="renovation-card-status">
            <span
              className="renovation-dot"
              style={{ background: statuses[building.status].color }}
            />
            {statuses[building.status].label}
            {building.status_is_inferred && " · Предположительно"}
            {building.demolished && " · Снесён"}
          </p>
          <dl>
            <dt>Плановый период</dt>
            <dd>{building.planned_period || "Не опубликован"}</dd>
            <dt>Завершение расселения</dt>
            <dd>{date(building.completed_at)}</dd>
            <dt>
              {building.status_is_inferred
                ? "Снимок источника"
                : "Дата сведений источника"}
            </dt>
            <dd>{date(building.source_verified_at)}</dd>
            <dt>Последняя проверка</dt>
            <dd>{date(building.last_checked_at)}</dd>
            <dt>Время запроса к источнику</dt>
            <dd>{dateTime(building.last_checked_at)}</dd>
          </dl>
          <p className="renovation-evidence">{building.evidence}</p>
          <div className="renovation-source-links">
            <a
              href={building.source_url}
              target="_blank"
              rel="noopener noreferrer"
            >
              Источник: {building.source} <ExternalLink size={12} />
            </a>
            <a
              href={building.original_url}
              target="_blank"
              rel="noopener noreferrer"
            >
              Первоисточник <ExternalLink size={12} />
            </a>
            <a
              href={building.coordinates_source_url}
              target="_blank"
              rel="noopener noreferrer"
            >
              Источник координат <ExternalLink size={12} />
            </a>
          </div>
          <h3>История статусов</h3>
          <ol className="renovation-history">
            {history.map((event) => (
              <li key={event.id}>
                <time>{date(event.detected_at)}</time>
                <span>
                  {event.previous_status
                    ? `${statuses[event.previous_status].label} → `
                    : "Первое наблюдение: "}
                  {statuses[event.status].label}
                  {event.status_is_inferred && " · Предположительно"}
                  {event.demolished
                    ? " · Снесён"
                    : event.previous_demolished
                      ? " · Снос отменён источником"
                      : ""}
                </span>
                <a
                  href={event.source_url}
                  target="_blank"
                  rel="noopener noreferrer"
                >
                  Сведения от {date(event.source_verified_at)}
                </a>
              </li>
            ))}
          </ol>
          {history.length < historyTotal && (
            <button
              disabled={moreLoading}
              onClick={async () => {
                setMoreLoading(true);
                try {
                  const h = await api<{ items: History[] }>(
                    `/renovation/buildings/${id}/history?limit=20&offset=${history.length}`,
                  );
                  setHistory((previous) => [...previous, ...h.items]);
                  setHistoryError("");
                } catch {
                  setHistoryError(
                    "Не удалось загрузить историю. Попробуйте снова.",
                  );
                } finally {
                  setMoreLoading(false);
                }
              }}
            >
              Показать ещё
            </button>
          )}
          {historyError && <p role="alert">{historyError}</p>}
        </>
      )}
    </section>
  );
}
