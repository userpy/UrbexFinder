"use client";
import { useEffect, useState } from "react";
import { api } from "@/shared/api";
import { PlaceTimeline, type TimelineEvent, type HistoryObservation } from "./timeline";

type History = { items: TimelineEvent[]; observations?: HistoryObservation[]; has_report: boolean; partial?: boolean };

export function PlaceHistory({ placeId, revision }: {
  placeId: number;
  revision: number;
}) {
  const [history, setHistory] = useState<History | null>(null);
  const [error, setError] = useState("");
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    const abort = new AbortController();
    api<History>(`/places/${placeId}/timeline`, { signal: abort.signal })
      .then((data) => {
        if (!abort.signal.aborted) {
          setHistory(data);
          setError("");
        }
      })
      .catch((err: Error) => {
        if (!abort.signal.aborted) setError(err.message);
      });
    return () => abort.abort();
  }, [placeId, revision, retry]);

  return (
    <section className="place-history" aria-label="История места">
      <div className="place-history-heading">
        <h3>История места</h3>
      </div>
      {error && (
        <div className="place-history-error">
          <p role="alert">Не удалось загрузить историю: {error}</p>
          <button type="button" onClick={() => setRetry((value) => value + 1)}>Повторить загрузку истории</button>
        </div>
      )}
      {!history && !error && <p className="muted" role="status">Загружаем историю…</p>}
      {history && (history.has_report || history.items.length ? (
        <>
          {history.partial && <p className="muted">Отчёт собран частично. Обновите его, чтобы дополнить историю.</p>}
          <PlaceTimeline events={history.items} observations={history.observations} />
        </>
      ) : <p className="muted">Загрузите подробный отчёт, чтобы собрать события из истории места.</p>)}
    </section>
  );
}
