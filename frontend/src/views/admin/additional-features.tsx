"use client";

import { useState } from "react";
import { Building2 } from "lucide-react";
import { useFeatures, type Features } from "@/entities/features";
import { api, body } from "@/shared/api";
import { Button } from "@/shared/ui/button";

export function AdditionalFeatures() {
  const { features, error: loadError, refresh, apply } = useFeatures();
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState("");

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
    </section>
  );
}
