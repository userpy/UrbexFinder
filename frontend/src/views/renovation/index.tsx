"use client";
import { useEffect, useRef, useState } from "react";
import { Building2, ExternalLink, Search, X } from "lucide-react";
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
type Statistics = {
  total: number;
  statuses: Record<Status, number>;
  districts: string[];
  areas: { district: string; area: string }[];
  oldest_checked_at: string | null;
  last_checked_at: string | null;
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
const statusKeys = Object.keys(statuses) as Status[];
const date = (value: string | null) =>
  value ? new Date(value).toLocaleDateString("ru-RU") : "Не указана";

export function Renovation() {
  const [query, setQuery] = useState("");
  const [district, setDistrict] = useState("");
  const [area, setArea] = useState("");
  const [selectedStatuses, setStatuses] = useState<Status[]>(statusKeys);
  const [bounds, setBounds] = useState("36.7,54.9,38.3,56.5");
  const [data, setData] = useState<Data>(empty);
  const [stats, setStats] = useState<Statistics | null>(null);
  const [selected, setSelected] = useState<number | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  const [focusBounds, setFocusBounds] =
    useState<[number, number, number, number]>();
  const [suggestions, setSuggestions] = useState<Building[]>([]);
  const [searchError, setSearchError] = useState("");
  const [searchOpen, setSearchOpen] = useState(false);
  const [showFilters, setShowFilters] = useState(false);
  const [resultVersion, setResultVersion] = useState("");
  const params = new URLSearchParams();
  if (district) params.set("district", district);
  if (area) params.set("area", area);
  if (query.trim()) params.set("q", query.trim());
  for (const status of selectedStatuses) params.append("status", status);
  const filterKey = params.toString();
  const requestKey = `${bounds}|${filterKey}|${selectedStatuses.length}|${retry}`;
  const busy = loading || resultVersion !== requestKey;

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
          if (!selectedStatuses.length) return empty;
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
        setStats(
          selectedStatuses.length
            ? statistics
            : {
                ...statistics,
                total: 0,
                statuses: { planned: 0, in_progress: 0, completed: 0 },
              },
        );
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
  }, [filterKey, bounds, selectedStatuses.length, retry, requestKey]);

  // Address search spans Moscow, independently of the visible map bounds.
  useEffect(() => {
    const controller = new AbortController();
    const timer = setTimeout(async () => {
      if (query.trim().length < 3 || !selectedStatuses.length) {
        setSuggestions([]);
        return;
      }
      try {
        const result = await api<{ items: Building[] }>(
          `/renovation/buildings?${filterKey}&limit=8`,
          { signal: controller.signal },
        );
        if (!controller.signal.aborted) {
          setSuggestions(result.items);
          setSearchError("");
        }
      } catch {
        if (!controller.signal.aborted) {
          setSuggestions([]);
          setSearchError("Поиск временно недоступен");
        }
      }
    }, 300);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [query, filterKey, selectedStatuses.length]);

  function choose(building: Building) {
    setSelected(building.id);
    setSearchOpen(false);
    setFocusBounds([
      building.longitude - 0.003,
      building.latitude - 0.002,
      building.longitude + 0.003,
      building.latitude + 0.002,
    ]);
    setShowFilters(false);
  }
  return (
    <main className="renovation-page">
      <aside
        className={`renovation-sidebar ${showFilters ? "is-open" : ""}`}
        aria-label="Поиск и фильтры домов"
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
          <div
            className="search"
            onBlur={(event) => {
              if (!event.currentTarget.contains(event.relatedTarget))
                setSearchOpen(false);
            }}
          >
            <Search size={16} aria-hidden="true" />
            <input
              aria-label="Поиск по адресу"
              placeholder="Улица, дом, корпус"
              value={query}
              maxLength={250}
              onChange={(e) => {
                setQuery(e.target.value);
                setSearchOpen(true);
              }}
              onFocus={() => setSearchOpen(true)}
              onKeyDown={(e) => {
                if (e.key === "Escape") setSearchOpen(false);
              }}
            />
            {searchOpen && query.trim().length >= 3 && (
              <div className="search-suggestions">
                <div className="suggestion-heading">По всей Москве</div>
                {suggestions.map((building) => (
                  <button key={building.id} onClick={() => choose(building)}>
                    <span>
                      <strong>{building.address}</strong>
                      <small>{building.area}</small>
                    </span>
                  </button>
                ))}
                {!suggestions.length && (
                  <p>{searchError || "Нет подходящих адресов"}</p>
                )}
              </div>
            )}
          </div>
          <fieldset className="renovation-statuses">
            <legend>Статус расселения</legend>
            {statusKeys.map((key) => (
              <label key={key}>
                <input
                  type="checkbox"
                  checked={selectedStatuses.includes(key)}
                  onChange={(e) =>
                    setStatuses((current) =>
                      e.target.checked
                        ? [...current, key]
                        : current.filter((s) => s !== key),
                    )
                  }
                />
                <span
                  className="renovation-dot"
                  style={{ background: statuses[key].color }}
                />
                <span>{statuses[key].label}</span>
                <strong>{stats ? stats.statuses[key] : "—"}</strong>
              </label>
            ))}
          </fieldset>
          <label>
            Округ
            <select
              aria-label="Округ"
              value={district}
              onChange={(e) => {
                setDistrict(e.target.value);
                setArea("");
              }}
            >
              <option value="">Все округа</option>
              {stats?.districts.map((d) => (
                <option key={d}>{d}</option>
              ))}
            </select>
          </label>
          <label>
            Район
            <select
              aria-label="Район"
              value={area}
              onChange={(e) => setArea(e.target.value)}
            >
              <option value="">Все районы</option>
              {stats?.areas
                .filter((a) => !district || a.district === district)
                .map((a) => (
                  <option key={`${a.district}-${a.area}`} value={a.area}>
                    {a.area}
                  </option>
                ))}
            </select>
          </label>
          <button
            className="renovation-reset"
            onClick={() => {
              setQuery("");
              setDistrict("");
              setArea("");
              setStatuses(statusKeys);
            }}
          >
            Сбросить фильтры
          </button>
          <div className="renovation-summary" aria-live="polite">
            {busy && !error
              ? "Обновляем видимую область…"
              : `Домов в области карты: ${data.total}`}
            {stats?.oldest_checked_at && (
              <small>
                Проверены {date(stats.oldest_checked_at)}
                {date(stats.oldest_checked_at) !== date(stats.last_checked_at)
                  ? ` — ${date(stats.last_checked_at)}`
                  : ""}
              </small>
            )}
          </div>
          {error && (
            <div className="renovation-notice" role="alert">
              {error}. Показаны последние загруженные данные.{" "}
              <button onClick={() => setRetry((r) => r + 1)}>Повторить</button>
            </div>
          )}
          {stats?.sources.some((s) => s.error) && (
            <p className="renovation-notice">
              Источник временно недоступен. Сохранены последние успешно
              полученные сведения.
            </p>
          )}
          {!busy && !error && !data.total && (
            <p className="renovation-notice">
              Подтверждённых объектов в этой области с выбранными фильтрами нет.
              {!stats?.sources.length
                ? " Данные ещё не загружены из источников."
                : " Попробуйте изменить фильтры или масштаб карты."}
            </p>
          )}
        </div>
        <div className="renovation-results" aria-label="Дома в видимой области">
          {data.features.slice(0, 100).map(({ properties: b }) => (
            <button
              key={b.id}
              className="renovation-result"
              onClick={() => choose(b)}
              aria-pressed={selected === b.id}
            >
              <span
                className="renovation-dot"
                style={{ background: statuses[b.status].color }}
              />
              <span>
                {b.address}
                <small>
                  {b.area} · {statuses[b.status].label}
                </small>
              </span>
            </button>
          ))}
          {data.features.length > 100 && (
            <p>
              В списке первые 100 домов. Приблизьте карту или используйте поиск.
            </p>
          )}
        </div>
      </aside>
      <section className="renovation-map" aria-label="Карта выселенок Москвы">
        <MapPanel
          data={data}
          places={noPlaces}
          markerMode="renovation"
          clusterDataLocally
          rasterFallback
          selected={selected}
          onSelect={setSelected}
          onBounds={setBounds}
          focusBounds={focusBounds}
          showLabel={false}
          pointHint="Нажмите на маркер, чтобы открыть карточку дома"
        />
        <button
          className="renovation-mobile-toggle"
          onClick={() => setShowFilters(!showFilters)}
          aria-expanded={showFilters}
        >
          {showFilters ? <X size={16} /> : <Building2 size={16} />}{" "}
          {showFilters ? "К карте" : "Поиск и фильтры"}
        </button>
        <div className="renovation-map-caption">
          {busy && !error ? "Загрузка…" : `Домов: ${data.total}`} · Москва
        </div>
        {selected !== null && (
          <BuildingCard
            key={selected}
            id={selected}
            close={() => setSelected(null)}
          />
        )}
      </section>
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
      className="renovation-card"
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
