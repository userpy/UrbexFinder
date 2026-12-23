import { ExternalLink } from "lucide-react";

export type TimelineEvent = {
  id: string;
  date: string;
  date_start: string;
  date_end: string;
  precision: "day" | "year" | "range" | "decade";
  approximate: boolean;
  kind: string;
  title: string;
  excerpt: string;
  evidence_type?: "comment";
  date_basis?: "comment_age";
  author?: string;
  sources: { url: string; title: string }[];
};

export type HistoryObservation = {
  id: string;
  title: string;
  excerpt: string;
  author: string;
  source_url: string;
  source_title: string;
  evidence_type: "comment";
  date?: string;
  date_basis?: "comment_age";
};

export function PlaceTimeline({ events, observations = [] }: {
  events: TimelineEvent[];
  observations?: HistoryObservation[];
}) {
  if (!events.length && !observations.length) {
    return <p className="muted">В отчёте пока нет событий с указанными датами.</p>;
  }
  return (
    <div className="place-timeline">
      {events.length > 0 && <p className="muted">История по материалам отчёта. У каждого события указан источник.</p>}
      {events.length > 0 && <ol aria-label="Хронология места">
        {events.map((event) => (
          <li key={event.id}>
            <div className="place-timeline-date">
              <time dateTime={event.precision === "day" ? event.date_start : undefined}>{event.date}</time>
            </div>
            <div className="place-timeline-event">
              <strong>{event.title}</strong>
              {event.evidence_type === "comment" && (
                <p className="muted">По комментарию · {event.author || "Посетитель"}</p>
              )}
              {event.date_basis === "comment_age" && (
                <p className="muted">Год публикации комментария — ориентировочный; дата посещения не указана.</p>
              )}
              <blockquote>{event.excerpt}</blockquote>
              <ul aria-label="Источники события">
                {event.sources.map((source) => (
                  <li key={source.url}>
                    <a href={source.url} target="_blank" rel="noopener noreferrer">
                      {source.title} <ExternalLink size={12} aria-hidden="true" />
                    </a>
                  </li>
                ))}
              </ul>
            </div>
          </li>
        ))}
      </ol>}
      {observations.length > 0 && (
        <section aria-label="Сообщения посетителей">
          <h4>Сообщения посетителей</h4>
          <p className="muted">Возраст комментария даёт примерный год публикации, а не дату закрытия.</p>
          {observations.map((observation) => (
            <article className="place-timeline-event" key={observation.id}>
              <strong>{observation.title}</strong>
              <p className="muted">Комментарий · {observation.author}</p>
              {observation.date_basis === "comment_age" && observation.date && (
                <p className="muted">Комментарий опубликован примерно в {observation.date} году.</p>
              )}
              <blockquote>{observation.excerpt}</blockquote>
              <a href={observation.source_url} target="_blank" rel="noopener noreferrer">
                {observation.source_title} <ExternalLink size={12} aria-hidden="true" />
              </a>
            </article>
          ))}
        </section>
      )}
    </div>
  );
}
