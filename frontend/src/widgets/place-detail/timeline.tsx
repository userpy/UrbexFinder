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
  sources: { url: string; title: string }[];
};

export function PlaceTimeline({ events }: { events: TimelineEvent[] }) {
  if (!events.length) {
    return <p className="muted">В отчёте пока нет событий с указанными датами.</p>;
  }
  return (
    <div className="place-timeline">
      <p className="muted">История по материалам отчёта. У каждого события указан источник.</p>
      <ol aria-label="Хронология места">
        {events.map((event) => (
          <li key={event.id}>
            <div className="place-timeline-date">
              <time dateTime={event.precision === "day" ? event.date_start : undefined}>{event.date}</time>
            </div>
            <div className="place-timeline-event">
              <strong>{event.title}</strong>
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
      </ol>
    </div>
  );
}
