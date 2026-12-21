import { useEffect, useState } from "react";
import Link from "next/link";
import { useSession } from "@/entities/session";
import { api, body } from "@/shared/api";
import { Star } from "lucide-react";

export function RatingSummary({
  ratingAverage = 0,
  ratingCount = 0,
}: {
  ratingAverage?: number;
  ratingCount?: number;
}) {
  const rating = ratingCount > 0 ? Math.min(5, Math.max(0, ratingAverage)) : 0;
  return (
    <div
      className="gallery-rating"
      aria-label={`Рейтинг места: ${rating.toFixed(1)} из 5, оценок: ${ratingCount}`}
      title="Рейтинг места"
    >
      <span className="gallery-rating-stars" aria-hidden="true">
        {Array.from({ length: 5 }, (_, index) => (
          <span className="gallery-rating-star" key={index}>
            <Star size={14} />
            <span
              style={{
                width: `${Math.min(1, Math.max(0, rating - index)) * 100}%`,
              }}
            >
              <Star size={14} fill="currentColor" />
            </span>
          </span>
        ))}
      </span>
      <strong>{ratingCount ? rating.toFixed(1) : "—"}</strong>
      <span>{ratingCount > 0 ? `Оценок: ${ratingCount}` : "Нет оценок"}</span>
    </div>
  );
}

export type RatingState = {
  rating_avg: number;
  rating_count: number;
  user_rating: number | null;
};

type Props = {
  placeId: number;
  ratingAverage?: number;
  ratingCount?: number;
  onChanged?: (rating: RatingState) => void;
};

export function PlaceRating(props: Props) {
  const { user, loading } = useSession();
  return (
    <RatingControl
      key={`${props.placeId}:${user?.id ?? "guest"}:${loading}`}
      {...props}
      canRate={!!user && !user.blocked}
      sessionLoading={loading}
    />
  );
}

function RatingControl({
  placeId,
  ratingAverage = 0,
  ratingCount = 0,
  onChanged,
  canRate,
  sessionLoading,
}: Props & { canRate: boolean; sessionLoading: boolean }) {
  const [rating, setRating] = useState<RatingState>({
    rating_avg: ratingAverage,
    rating_count: ratingCount,
    user_rating: null,
  });
  const [ready, setReady] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    if (sessionLoading) return;
    const abort = new AbortController();
    api<RatingState>(`/places/${placeId}/rating`, { signal: abort.signal })
      .then((result) => {
        if (abort.signal.aborted) return;
        setRating(result);
        setReady(true);
        setError("");
      })
      .catch((e: Error) => {
        if (!abort.signal.aborted) setError(e.message);
      });
    return () => abort.abort();
  }, [placeId, sessionLoading, retry]);

  async function save(score: number | null) {
    if (busy || !ready) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await api<RatingState>(`/places/${placeId}/rating`, {
        method: score === null ? "DELETE" : "PUT",
        ...(score === null ? {} : { body: body({ score }) }),
      });
      setRating(result);
      onChanged?.(result);
      setNotice(score === null ? "Оценка снята" : "Оценка сохранена");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Не удалось сохранить оценку");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section
      className="place-rating-control"
      aria-label="Оценка места"
      aria-busy={busy}
    >
      <RatingSummary
        ratingAverage={rating.rating_avg}
        ratingCount={rating.rating_count}
      />
      {canRate ? (
        <div className="place-rating-actions">
          <span>
            {rating.user_rating
              ? `Ваша оценка: ${rating.user_rating}/5`
              : "Оцените место:"}
          </span>
          <div
            className="place-rating-buttons"
            role="group"
            aria-label="Выберите оценку от 1 до 5"
          >
            {[1, 2, 3, 4, 5].map((score) => (
              <button
                key={score}
                type="button"
                aria-label={`Поставить оценку ${score} из 5`}
                aria-pressed={rating.user_rating === score}
                disabled={!ready || busy}
                onClick={() => void save(score)}
              >
                <Star
                  size={22}
                  fill={
                    (rating.user_rating ?? 0) >= score ? "currentColor" : "none"
                  }
                  aria-hidden="true"
                />
              </button>
            ))}
          </div>
          {rating.user_rating != null && (
            <button
              type="button"
              className="place-rating-remove"
              disabled={!ready || busy}
              onClick={() => void save(null)}
            >
              Снять оценку
            </button>
          )}
        </div>
      ) : (
        !sessionLoading && (
          <p className="muted">
            <Link href="/login">Войдите</Link>, чтобы оценить место.
          </p>
        )
      )}
      {error && (
        <p role="alert">
          {error}
          {!ready && (
            <>
              {" "}
              <button
                type="button"
                onClick={() => setRetry((value) => value + 1)}
              >
                Повторить
              </button>
            </>
          )}
        </p>
      )}
      <span className="muted" role="status">
        {busy ? "Сохраняем оценку…" : notice}
      </span>
    </section>
  );
}
