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

export function PlaceTimeline({ events }: { events: TimelineEvent[] }) {
  if (!events.length) {
    return <p className="muted">В отчёте пока нет событий с указанными датами.</p>;
  }
  return (
    <div className="place-timeline">
      {events.length > 0 && <ol aria-label="Хронология места">
        {events.map((event) => (
          <li key={event.id}>
            <div className="place-timeline-date">
              <time dateTime={event.precision === "day" ? event.date_start : undefined}>{event.date}</time>
            </div>
            <div className="place-timeline-event">
              <strong>{event.title}</strong>
              {event.excerpt && <blockquote>{event.excerpt}</blockquote>}
              <ul aria-label="Источники события">
                {event.sources.slice(0, 1).map((source) => (
                  <li key={source.url}>
                    <a href={source.url} target="_blank" rel="noopener noreferrer">
                      Источник: {source.title} <ExternalLink size={12} aria-hidden="true" />
                    </a>
                  </li>
                ))}
              </ul>
            </div>
          </li>
        ))}
      </ol>}
    </div>
  );
}
