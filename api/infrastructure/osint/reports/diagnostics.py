"""Explain retrieval losses separately from final identity decisions."""
from collections import Counter
from copy import deepcopy
from dataclasses import dataclass, field

from infrastructure.osint.sources.identity import source_key


@dataclass
class PipelineDiagnostics:
    text_hits: int = 0
    image_hits: int = 0
    source_hits: int = 0
    invalid_source_urls: int = 0
    source_keys: set[str] = field(default_factory=set)
    image_urls: set[str] = field(default_factory=set)
    selected_keys: set[str] = field(default_factory=set)
    passes: list[dict] = field(default_factory=list)
    page_events: list[dict] = field(default_factory=list)

    def retrieved(self, general_batches, image_batches, *, pass_number, elapsed_ms):
        text_rows = [row for batch in general_batches for row in batch]
        image_rows = [row for batch in image_batches for row in batch]
        self.text_hits += len(text_rows)
        self.image_hits += len(image_rows)
        for row in text_rows + image_rows:
            self.source_hits += 1
            key = source_key(row.get('url') or row.get('source_url'))
            if key:
                self.source_keys.add(key)
            else:
                self.invalid_source_urls += 1
        self.image_urls.update(row['image_url'] for row in image_rows if row.get('image_url'))
        self.passes.append({'pass': pass_number, 'text_hits': len(text_rows),
                            'image_hits': len(image_rows), 'elapsed_ms': round(elapsed_ms, 2)})

    def selected(self, candidates):
        self.selected_keys.update(key for row in candidates if (key := source_key(row.get('url'))))

    def snapshot(self):
        statuses = Counter(row['status'] for row in self.page_events)
        return {
            'version': 1,
            'retrieval': {
                'text_hits': self.text_hits, 'image_hits': self.image_hits,
                'source_hits': self.source_hits, 'invalid_source_urls': self.invalid_source_urls,
                'unique_sources': len(self.source_keys),
                'duplicates': self.source_hits - self.invalid_source_urls - len(self.source_keys),
                'selected_sources': len(self.selected_keys),
                'selected_source_keys': sorted(self.selected_keys),
                'not_selected': len(self.source_keys - self.selected_keys),
                'unique_images': len(self.image_urls),
                'duplicate_images': self.image_hits - len(self.image_urls),
                'passes': deepcopy(self.passes),
            },
            'pages': {'attempted': len(self.page_events), 'outcomes': dict(sorted(statuses.items())),
                      'cache_hits': sum(row.get('fetch', {}).get('transport') == 'cache' for row in self.page_events),
                      'fetch_errors': sum(bool(row.get('fetch', {}).get('error')) or row['status'] == 'error'
                                          for row in self.page_events),
                      'details': deepcopy(self.page_events)},
        }


def with_verification_diagnostics(report):
    """Audit includes curated links too; it is not a subset of text search only."""
    diagnostics = deepcopy(report.get('pipeline_diagnostics') or {'version': 1})
    verification = {}
    for kind in ('sources', 'photos'):
        rows = (report.get('verification') or {}).get(kind, [])
        statuses = Counter(row['status'] for row in rows)
        reasons = {status: Counter(reason for row in rows if row['status'] == status
                                   for reason in set(row.get('reasons') or []))
                   for status in ('rejected', 'unconfirmed')}
        verification[kind] = {
            'evaluated': len(rows),
            **{status: statuses[status] for status in ('accepted', 'rejected', 'unconfirmed')},
            'reasons': {status: dict(sorted(counts.items())) for status, counts in reasons.items()},
        }
    diagnostics['verification'] = verification
    selected = (diagnostics.get('retrieval') or {}).get('selected_source_keys')
    if selected is not None:
        audited = {source_key(row['candidate'].get('url'))
                   for row in (report.get('verification') or {}).get('sources', [])}
        diagnostics['verification']['sources']['selected_not_evaluated'] = len(set(selected) - audited)
    return dict(report, pipeline_diagnostics=diagnostics)
