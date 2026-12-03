"""Offline/live evaluation against explicit source labels, never inferred ground truth."""
from hashlib import sha256
import json
from math import ceil
from statistics import median
from time import perf_counter

from domain.rules import DomainError
from infrastructure.osint.sources.identity import source_key


def load_cases(path):
    dataset = json.loads(path.read_text())
    if not isinstance(dataset, dict):
        raise ValueError('Dataset must be a JSON object')
    cases = dataset.get('cases')
    if dataset.get('version') != 1 or not isinstance(cases, list) or not cases:
        raise ValueError('Expected a version=1 dataset with non-empty cases')
    ids = set()
    for case in cases:
        if not isinstance(case, dict) or not isinstance(case.get('id'), str) or not case['id'] or case['id'] in ids:
            raise ValueError('Case IDs must be unique strings')
        ids.add(case['id'])
        if not isinstance(case.get('place'), dict) or not isinstance(case.get('labels'), list) or not case['labels']:
            raise ValueError(f"Missing place or labels: {case['id']}")
        keys = set()
        for label in case['labels']:
            if not isinstance(label, dict):
                raise ValueError(f"Invalid label: {case['id']}")
            key = source_key(label.get('url'))
            if not key or key in keys or label.get('status') not in {'accepted', 'rejected', 'unconfirmed'}:
                raise ValueError(f"Invalid or duplicate label: {case['id']}")
            keys.add(key)
    return dataset


def ratio(numerator, denominator):
    return round(numerator / denominator, 6) if denominator else None


def evaluate(dataset, runner, *, mode):
    if mode not in {'replay', 'live'}:
        raise ValueError('Mode must be replay or live')
    results = []
    for case in dataset['cases']:
        labels = {source_key(row['url']): row['status'] for row in case['labels']}
        expected = {key for key, status in labels.items() if status == 'accepted'}
        started = perf_counter()
        error = None
        try:
            report = runner(case)
        except DomainError as exc:
            report = {}
            error = {'status': exc.status, 'detail': exc.message}
        elapsed_ms = (perf_counter() - started) * 1000
        decisions = {source_key(row['candidate'].get('url')): row['status']
                     for row in (report.get('verification') or {}).get('sources', [])}
        # Only displayed, confirmed sources count as successful retrieval.
        found = {source_key(row.get('url')) for row in report.get('confirmed_items', [])}
        found.discard('')
        tp = len(found & expected)
        fp = len((found & labels.keys()) - expected)
        results.append({
            'id': case['id'], 'name': case['place'].get('name'),
            'true_positive': tp, 'false_positive': fp, 'false_negative': len(expected - found),
            'labeled': len(labels), 'correct_status': sum(decisions.get(key) == status for key, status in labels.items()),
            'confirmed': len(found), 'unlabeled_confirmed': len(found - labels.keys()),
            'missing_expected': sorted(expected - found),
            'unexpected_confirmed': sorted((found & labels.keys()) - expected),
            'status_mismatches': [{'source_key': key, 'expected': status, 'actual': decisions.get(key)}
                                  for key, status in labels.items() if decisions.get(key) != status],
            'elapsed_ms': round(elapsed_ms, 3), 'partial': bool(report.get('partial')),
            'error': error, 'pipeline_diagnostics': report.get('pipeline_diagnostics'),
        })
    totals = {key: sum(row[key] for row in results) for key in (
        'true_positive', 'false_positive', 'false_negative', 'labeled', 'correct_status',
        'confirmed', 'unlabeled_confirmed',
    )}
    times = sorted(row['elapsed_ms'] for row in results)
    summary = {
        **totals, 'cases': len(results),
        'precision_on_labeled': ratio(totals['true_positive'], totals['true_positive'] + totals['false_positive']),
        'recall_on_expected': ratio(totals['true_positive'], totals['true_positive'] + totals['false_negative']),
        'status_accuracy': ratio(totals['correct_status'], totals['labeled']),
        'judged_fraction': ratio(totals['confirmed'] - totals['unlabeled_confirmed'], totals['confirmed']),
        'errors': sum(row['error'] is not None for row in results),
        'partial': sum(row['partial'] for row in results),
        'median_ms': median(times), 'p95_ms': times[ceil(len(times) * .95) - 1],
    }
    return {
        'version': 1, 'mode': mode,
        'timing_scope': 'verification_only' if mode == 'replay' else 'report_generation',
        'dataset_sha256': sha256(json.dumps(dataset, sort_keys=True, ensure_ascii=False).encode()).hexdigest(),
        'dataset_description': dataset.get('description', ''),
        'summary': summary, 'cases': results,
    }


def compare(current, baseline):
    for key in ('version', 'mode', 'dataset_sha256', 'timing_scope'):
        if current.get(key) != baseline.get(key):
            raise ValueError(f'Cannot compare different {key}')
    keys = ('precision_on_labeled', 'recall_on_expected', 'status_accuracy',
            'false_positive', 'false_negative', 'errors', 'partial', 'median_ms', 'p95_ms')
    return {key: (round(current['summary'][key] - baseline['summary'][key], 6)
                  if current['summary'][key] is not None and baseline['summary'].get(key) is not None else None)
            for key in keys}
