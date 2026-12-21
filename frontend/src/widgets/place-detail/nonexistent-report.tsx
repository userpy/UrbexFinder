import { useEffect, useState } from "react";
import Link from "next/link";
import { MapPinOff } from "lucide-react";
import { useSession } from "@/entities/session";
import { api } from "@/shared/api";
import { Button } from "@/shared/ui/button";

type ReportState = {
  count: number;
  user_reported: boolean;
  can_report: boolean;
  ratings_count: number;
  min_ratings: number;
  hidden: boolean;
};

type Props = { placeId: number; onChanged?: () => void };

export function NonexistentReport(props: Props) {
  const { user, loading } = useSession();
  return (
    <ReportControl
      key={`${props.placeId}:${user?.id ?? "guest"}:${loading}`}
      {...props}
      signedIn={!!user && !user.blocked}
      sessionLoading={loading}
    />
  );
}

function ReportControl({
  placeId,
  onChanged,
  signedIn,
  sessionLoading,
}: Props & { signedIn: boolean; sessionLoading: boolean }) {
  const [state, setState] = useState<ReportState | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    if (sessionLoading) return;
    const abort = new AbortController();
    api<ReportState>(`/places/${placeId}/nonexistent-report`, {
      signal: abort.signal,
    })
      .then((result) => {
        if (abort.signal.aborted) return;
        setState(result);
        setError("");
      })
      .catch((cause: Error) => {
        if (!abort.signal.aborted) setError(cause.message);
      });
    return () => abort.abort();
  }, [placeId, sessionLoading, retry]);

  async function toggle() {
    if (!state || busy || !signedIn) return;
    const removing = state.user_reported;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await api<ReportState>(
        `/places/${placeId}/nonexistent-report`,
        { method: removing ? "DELETE" : "PUT" },
      );
      setState(result);
      setNotice(removing ? "Отметка снята" : "Отметка сохранена");
      onChanged?.();
    } catch (cause) {
      setError(
        cause instanceof Error ? cause.message : "Не удалось сохранить отметку",
      );
    } finally {
      setBusy(false);
    }
  }

  return (
    <section
      className="place-nonexistent"
      aria-label="Существование места"
      aria-busy={busy}
    >
      {state && state.count > 0 && (
        <p>Пользователи отметили, что места не существует: {state.count}.</p>
      )}
      {state?.hidden && (
        <p className="muted">
          Место скрыто из общего каталога по отметкам пользователей.
        </p>
      )}
      {signedIn ? (
        <>
          {state?.user_reported && <p>Вы отметили: места не существует.</p>}
          <Button
            type="button"
            variant="outline"
            aria-pressed={state?.user_reported ?? false}
            disabled={
              busy || !state || (!state.user_reported && !state.can_report)
            }
            onClick={() => void toggle()}
          >
            <MapPinOff size={16} aria-hidden="true" />
            {state?.user_reported ? "Снять отметку" : "Места не существует"}
          </Button>
          {state && !state.user_reported && !state.can_report && (
            <p className="muted">
              Отметка доступна после оценки {state.min_ratings} мест. Вы
              оценили: {state.ratings_count}.
            </p>
          )}
        </>
      ) : (
        !sessionLoading && (
          <p className="muted">
            <Link href="/login">Войдите</Link>, чтобы отметить, что места не
            существует.
          </p>
        )
      )}
      {error && (
        <p role="alert">
          {error}
          {!state && (
            <>
              {" "}
              <button
                type="button"
                className="text-button"
                onClick={() => setRetry((value) => value + 1)}
              >
                Повторить
              </button>
            </>
          )}
        </p>
      )}
      <p className="muted" role="status">
        {busy ? "Сохраняем отметку…" : notice}
      </p>
    </section>
  );
}
