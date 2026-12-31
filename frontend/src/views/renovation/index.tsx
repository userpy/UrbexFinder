"use client";
import { useEffect, useRef, useState } from "react";
import { Compass, ExternalLink, X } from "lucide-react";
import type { FeatureCollection, Point } from "geojson";
import { api } from "@/shared/api";
import { MapPanel } from "@/widgets/map";

const statuses = {
  planned: { label: "Запланировано расселение", color: "#60a5fa" },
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
type SourceStatus =
  | "Расселён"
  | "Идёт процесс расселения"
  | "Запланирован";
type SourceMapData = FeatureCollection<
  Point,
  {
    source_id: number;
    name: string;
    icon: string;
    source_color: string;
    source_status: SourceStatus | null;
  }
> & { total: number };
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
const sourceStatusLegend: { status: SourceStatus; colors: string[] }[] = [
  { status: "Расселён", colors: ["#4ADE80"] },
  { status: "Идёт процесс расселения", colors: ["#FACC15"] },
  { status: "Запланирован", colors: ["#F87171"] },
];
const unknownSourceStatusColor = "#A855F7";
const sourceStatusByColor: Record<string, SourceStatus> = {
  "#33FF00": "Расселён",
  "#007700": "Расселён",
  "#E1A408": "Идёт процесс расселения",
  "#A22826": "Запланирован",
};
const sourceStatusColor: Record<SourceStatus, string> = {
  Расселён: "#4ADE80",
  "Идёт процесс расселения": "#FACC15",
  Запланирован: "#F87171",
};
type SourcePoint = {
  id: number;
  name: string;
  status: SourceStatus | null;
  color: string;
};

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

function parseSourceMap(value: unknown): SourceMapData {
  if (
    !isRecord(value) ||
    !Array.isArray(value.points) ||
    value["all-points"] !== value.points.length ||
    value.points.length > 10000
  ) {
    throw new Error("Источник карты вернул неожиданный формат");
  }

  const features = value.points.map((point): SourceMapData["features"][number] => {
    if (
      !isRecord(point) ||
      !Array.isArray(point.crd) ||
      point.crd.length !== 2 ||
      typeof point.crd[0] !== "number" ||
      typeof point.crd[1] !== "number" ||
      typeof point.id !== "number" ||
      !Number.isSafeInteger(point.id) ||
      typeof point.name !== "string" ||
      !point.name.trim() ||
      typeof point.icon !== "string" ||
      !point.icon.trim() ||
      typeof point.color !== "string" ||
      !/^(?:[0-9a-f]{6}|[0-9a-f]{8})$/i.test(point.color)
    ) {
      throw new Error("Источник карты содержит некорректную точку");
    }

    const [latitude, longitude] = point.crd;
    if (
      latitude < 54.9 ||
      latitude > 56.5 ||
      longitude < 36.7 ||
      longitude > 38.3
    ) {
      throw new Error("Источник карты содержит точку вне региона");
    }
    const sourceColorFromMosMap = `#${point.color.slice(0, 6).toUpperCase()}`;
    const sourceStatus =
      point.icon === "shield-home"
        ? (sourceStatusByColor[sourceColorFromMosMap] ?? null)
        : null;
    const sourceColor = sourceStatus
      ? sourceStatusColor[sourceStatus]
      : unknownSourceStatusColor;

    return {
      type: "Feature",
      geometry: { type: "Point", coordinates: [longitude, latitude] },
      properties: {
        source_id: point.id,
        name: point.name,
        icon: point.icon,
        source_color: sourceColor,
        source_status: sourceStatus,
      },
    };
  });

  return { type: "FeatureCollection", total: features.length, features };
}

export function Renovation() {
  const [bounds, setBounds] = useState("36.7,54.9,38.3,56.5");
  const [data, setData] = useState<Data>(empty);
  const [stats, setStats] = useState<Statistics | null>(null);
  const [selected, setSelected] = useState<number | null>(null);
  const [clustered, setClustered] = useState(true);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  const [resultVersion, setResultVersion] = useState("");
  const [sourceMap, setSourceMap] = useState<SourceMapData | null>(null);
  const [sourceMapError, setSourceMapError] = useState("");
  const [sourceLoadedAt, setSourceLoadedAt] = useState<Date | null>(null);
  const [sourceStatusEnabled, setSourceStatusEnabled] = useState<
    Record<SourceStatus | "Не определён", boolean>
  >({
    Расселён: true,
    "Идёт процесс расселения": true,
    Запланирован: true,
    "Не определён": true,
  });
  const [sourceSelected, setSourceSelected] = useState<SourcePoint | null>(null);
  const filterKey = "";
  const requestKey = `${bounds}|${filterKey}|${retry}`;
  const busy = loading || resultVersion !== requestKey;
  const visibleSourceMap = sourceMap
    ? {
        ...sourceMap,
        total: sourceMap.features.filter(({ properties }) => {
          const status = properties.source_status ?? "Не определён";
          return sourceStatusEnabled[status];
        }).length,
        features: sourceMap.features.filter(({ properties }) => {
          const status = properties.source_status ?? "Не определён";
          return sourceStatusEnabled[status];
        }),
      }
    : null;

  useEffect(() => {
    const controller = new AbortController();
    async function loadSourceMap() {
      try {
        const response = await fetch(sourceMapUrl, {
          signal: controller.signal,
        });
        if (!response.ok)
          throw new Error(`Источник карты ответил HTTP ${response.status}`);
        const result = parseSourceMap(await response.json());
        if (!controller.signal.aborted) {
          setSourceMap(result);
          setSourceLoadedAt(new Date());
        }
      } catch (cause) {
        if (!controller.signal.aborted)
          setSourceMapError(
            cause instanceof Error
              ? cause.message
              : "Не удалось загрузить точки внешней карты",
          );
      }
    }
    void loadSourceMap();
    return () => controller.abort();
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    const timer = setTimeout(async () => {
      setLoading(true);
      setError("");
      try {
        const filter = new URLSearchParams(filterKey);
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
  }, [filterKey, bounds, retry, requestKey]);

  return (
    <main className="renovation-page">
      <aside
        className="renovation-sidebar"
        aria-label="Фильтр выселенок"
      >
        <div className="renovation-heading">
          <span className="eyebrow">РЕНОВАЦИЯ · МОСКВА</span>
          <h1>Карта выселенок</h1>
          <p>
            Статусы расселения по опубликованным сведениям. Снесённые дома
            скрыты.
          </p>
        </div>
        <div className="renovation-filters">
          <section
            className="renovation-map-statuses"
            aria-label="Предполагаемые статусы MosMap"
          >
            <h2>Статусы точек</h2>
            {sourceStatusLegend.map(({ status, colors }) => (
              <label key={status}>
                <input
                  type="checkbox"
                  checked={sourceStatusEnabled[status]}
                  onChange={(event) =>
                    setSourceStatusEnabled((current) => ({
                      ...current,
                      [status]: event.target.checked,
                    }))
                  }
                />
                <span
                  className="renovation-dot"
                  style={{ backgroundColor: colors[0] }}
                  aria-hidden="true"
                />
                {status}
              </label>
            ))}
            <label>
              <input
                type="checkbox"
                checked={sourceStatusEnabled["Не определён"]}
                onChange={(event) =>
                  setSourceStatusEnabled((current) => ({
                    ...current,
                    "Не определён": event.target.checked,
                  }))
                }
              />
              <span
                className="renovation-dot"
                style={{ backgroundColor: unknownSourceStatusColor }}
                aria-hidden="true"
              />
              Не определён
            </label>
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
              Подтверждённых объектов в нашем каталоге в этой области нет.
              Попробуйте изменить масштаб карты.
            </p>
          )}
          {sourceMapError && (
            <p className="renovation-notice" role="alert">
              {sourceMapError}. Точки из внешнего источника не показаны.
            </p>
          )}
        </div>
      </aside>
      <section className="renovation-map" aria-label="Карта выселенок Москвы">
        <MapPanel
          data={visibleSourceMap ?? data}
          places={noPlaces}
          markerMode="renovation"
          clusterDataLocally
          clustered={clustered}
          rasterFallback
          selected={sourceSelected?.id ?? selected}
          onSelect={setSelected}
          onSourceSelect={(point) => {
            setSelected(null);
            setSourceSelected(point);
          }}
          onBounds={setBounds}
          showLabel
          labelText="КАРТА ВЫСЕЛЕНОК"
          onClusterChange={setClustered}
          pointHint="Нажмите на маркер, чтобы открыть карточку дома"
        />
        <div className="renovation-map-caption">
          {sourceMap
            ? `Точки MosMap: ${sourceMap.total}`
            : busy && !error
              ? "Загрузка…"
              : `Домов: ${data.total}`}{" "}
          · <a href={sourceMapUrl} target="_blank" rel="noreferrer">Источник MosMap</a>
        </div>
      </section>
      {selected !== null ? (
        <BuildingCard
          key={selected}
          id={selected}
          close={() => setSelected(null)}
        />
      ) : sourceSelected ? (
        <section
          className="renovation-card renovation-detail renovation-source-card"
          aria-label="Карточка точки MosMap"
        >
          <div className="renovation-detail-top">
            <button
              className="renovation-close"
              onClick={() => setSourceSelected(null)}
              aria-label="Закрыть карточку"
            >
              <X size={20} />
            </button>
          </div>
          <div className="renovation-detail-body">
            <span className="eyebrow">MOSMAP · ТОЧКА КАРТЫ</span>
            <h2>{sourceSelected.name}</h2>
            <p className="renovation-card-status">
              <span
                className="renovation-dot"
                style={{ background: sourceSelected.color }}
              />
              {sourceSelected.status ?? "Не определён"}
            </p>
            <dl>
              <dt>ID MosMap</dt>
              <dd>{sourceSelected.id}</dd>
            </dl>
            <h3>Таймлайн статуса</h3>
            <ol className="renovation-history">
              <li>
                <time>{dateTime(sourceLoadedAt)}</time>
                <span>
                  Текущее состояние: {sourceSelected.status ?? "Не определён"}
                </span>
                <small>
                  Запрос к MosMap
                  {sourceSelected.status
                    ? " · статус предполагается по цвету"
                    : " · статус не определён"}
                </small>
              </li>
            </ol>
          </div>
        </section>
      ) : (
        <aside className="renovation-detail detail-idle" aria-label="Карточка не выбрана">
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
            {building.demolished && " · Снесён"}
          </p>
          <dl>
            <dt>Плановый период</dt>
            <dd>{building.planned_period || "Не опубликован"}</dd>
            <dt>Завершение расселения</dt>
            <dd>{date(building.completed_at)}</dd>
            <dt>Дата сведений источника</dt>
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
