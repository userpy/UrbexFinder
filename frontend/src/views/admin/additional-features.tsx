"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Building2 } from "lucide-react";
import { useFeatures, type Features } from "@/entities/features";
import { api, body } from "@/shared/api";
import { Button } from "@/shared/ui/button";

type RenovationSyncSettings = {
  interval_minutes: number;
  last_started_at: string | null;
};

function formatLastRun(value: string | null) {
  if (!value) return "Ещё не запускался";
  const date = new Date(value);
  if (!Number.isFinite(date.getTime())) return "Время недоступно";
  return new Intl.DateTimeFormat("ru-RU", {
    dateStyle: "medium",
    timeStyle: "short",
  }).format(date);
}

export function AdditionalFeatures() {
  const { features, error: loadError, refresh, apply } = useFeatures();
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState("");
  const [syncSettings, setSyncSettings] =
    useState<RenovationSyncSettings | null>(null);
  const [intervalMinutes, setIntervalMinutes] = useState("");
  const [syncLoading, setSyncLoading] = useState(true);
  const [syncSaving, setSyncSaving] = useState(false);
  const [syncError, setSyncError] = useState("");
  const [syncSaved, setSyncSaved] = useState("");

  const fetchSyncSettings = useCallback(
    () => api<RenovationSyncSettings>("/admin/renovation-sync"),
    [],
  );

  useEffect(() => {
    let active = true;
    fetchSyncSettings()
      .then((result) => {
        if (!active) return;
        setSyncSettings(result);
        setIntervalMinutes(String(result.interval_minutes));
      })
      .catch((cause: unknown) => {
        if (!active) return;
        setSyncError(
          cause instanceof Error
            ? cause.message
            : "Не удалось загрузить настройки запуска.",
        );
      })
      .finally(() => {
        if (active) setSyncLoading(false);
      });
    return () => {
      active = false;
    };
  }, [fetchSyncSettings]);

  async function loadSyncSettings() {
    setSyncLoading(true);
    setSyncError("");
    try {
      const result = await fetchSyncSettings();
      setSyncSettings(result);
      setIntervalMinutes(String(result.interval_minutes));
    } catch (cause) {
      setSyncError(
        cause instanceof Error
          ? cause.message
          : "Не удалось загрузить настройки запуска.",
      );
    } finally {
      setSyncLoading(false);
    }
  }

  async function saveSyncSettings(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const value = Number(intervalMinutes);
    if (!Number.isInteger(value) || value < 1 || value > 10080 || syncSaving) {
      return;
    }
    setSyncSaving(true);
    setSyncError("");
    setSyncSaved("");
    try {
      const result = await api<RenovationSyncSettings>(
        "/admin/renovation-sync",
        {
          method: "PUT",
          body: body({ interval_minutes: value }),
        },
      );
      setSyncSettings(result);
      setIntervalMinutes(String(result.interval_minutes));
      setSyncSaved("Период обновления сохранён.");
    } catch (cause) {
      setSyncError(
        cause instanceof Error
          ? cause.message
          : "Не удалось сохранить период обновления.",
      );
    } finally {
      setSyncSaving(false);
    }
  }

  async function toggle() {
    if (!features || saving) return;
    setSaving(true);
    setError("");
    setSaved("");
    try {
      const result = await api<Features>("/admin/features/renovation", {
        method: "PUT",
        body: body({ enabled: !features.renovation }),
      });
      apply(result);
      setSaved(
        result.renovation
          ? "Раздел «Выселенки» включён."
          : "Раздел «Выселенки» выключен.",
      );
    } catch (cause) {
      setError(
        cause instanceof Error
          ? cause.message
          : "Не удалось сохранить настройку.",
      );
    } finally {
      setSaving(false);
    }
  }

  return (
    <section
      className="additional-features"
      aria-label="Настройки дополнительного функционала"
    >
      <p className="muted">
        Включайте и выключайте дополнительные разделы для всех пользователей
        сайта.
      </p>
      {loadError && (
        <p className="notice" role="alert">
          {loadError}{" "}
          <Button variant="ghost" onClick={() => void refresh()}>
            Повторить загрузку
          </Button>
        </p>
      )}
      {!features ? (
        <p role="status">
          {loadError ? "Настройки недоступны." : "Загрузка настроек…"}
        </p>
      ) : (
        <div className="panel feature-setting">
          <div className="feature-setting-heading">
            <h2>
              <Building2 size={20} aria-hidden="true" /> Выселенки
            </h2>
            <button
              type="button"
              role="switch"
              aria-checked={features.renovation}
              aria-label="Выселенки"
              aria-describedby="renovation-feature-description"
              className="feature-switch"
              disabled={saving}
              onClick={() => void toggle()}
            >
              <span />
            </button>
          </div>
          <p id="renovation-feature-description">
            Карта расселения домов и лента изменений статусов. При выключении
            раздел скрывается, доступ к нему и обновление данных
            приостанавливаются. Сохранённые дома и история остаются.
          </p>
          <span className="feature-setting-status">
            {saving
              ? "Сохранение…"
              : features.renovation
                ? "Включено"
                : "Выключено"}
          </span>
        </div>
      )}
      {error && (
        <p className="notice" role="alert">
          {error}
        </p>
      )}
      {saved && <p role="status">{saved}</p>}
      <div className="panel feature-setting">
        <div className="feature-setting-heading">
          <h2>Запуск обновления домов</h2>
        </div>
        {syncLoading ? (
          <p role="status">Загрузка настроек запуска…</p>
        ) : syncError && !syncSettings ? (
          <p className="notice" role="alert">
            {syncError}{" "}
            <Button variant="ghost" onClick={() => void loadSyncSettings()}>
              Повторить загрузку
            </Button>
          </p>
        ) : syncSettings ? (
          <>
            <form className="feature-schedule-form" onSubmit={saveSyncSettings}>
              <label>
                Периодичность, минут
                <input
                  type="number"
                  min={1}
                  max={10080}
                  step={1}
                  required
                  value={intervalMinutes}
                  disabled={syncSaving}
                  onChange={(event) => setIntervalMinutes(event.target.value)}
                />
              </label>
              <Button
                type="submit"
                disabled={
                  syncSaving ||
                  !/^\d+$/.test(intervalMinutes) ||
                  Number(intervalMinutes) < 1 ||
                  Number(intervalMinutes) > 10080
                }
              >
                {syncSaving ? "Сохранение…" : "Сохранить период"}
              </Button>
            </form>
            <p>
              Последний запуск: {formatLastRun(syncSettings.last_started_at)}
            </p>
            <p className="muted">
              Проверка запускается каждую минуту; период можно задать от 1
              минуты до 7 дней.
            </p>
          </>
        ) : null}
        {syncError && syncSettings && (
          <p className="notice" role="alert">
            {syncError}
          </p>
        )}
        {syncSaved && <p role="status">{syncSaved}</p>}
      </div>
    </section>
  );
}
