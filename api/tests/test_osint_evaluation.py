from copy import deepcopy
import json
from pathlib import Path

import pytest

from domain.rules import DomainError
from infrastructure.osint.reports.evaluation import compare, evaluate, load_cases
from infrastructure.osint.reports.verification import _verify_report


def dataset():
    return {'version': 1, 'cases': [{
        'id': 'one', 'place': {'name': 'Завод'}, 'labels': [
            {'url': 'https://example.org/right', 'status': 'accepted'},
            {'url': 'https://example.org/missing', 'status': 'accepted'},
            {'url': 'https://example.org/wrong', 'status': 'rejected'},
        ],
    }]}


def test_metrics_do_not_treat_unlabeled_results_as_false_positives():
    rows = [{'url': f'https://example.org/{name}'} for name in ('right', 'wrong', 'unknown')]
    report = {'confirmed_items': rows, 'verification': {'sources': [
        {'candidate': row, 'status': 'accepted'} for row in rows
    ]}}
    result = evaluate(dataset(), lambda case: report, mode='live')
    summary = result['summary']
    assert summary['true_positive'] == summary['false_positive'] == summary['false_negative'] == 1
    assert summary['unlabeled_confirmed'] == 1
    assert summary['precision_on_labeled'] == summary['recall_on_expected'] == 0.5
    assert summary['judged_fraction'] == 0.666667
    assert result['timing_scope'] == 'report_generation'


def test_failed_search_counts_missing_expected_and_has_no_fake_precision():
    def fail(case):
        raise DomainError('offline', 502)
    result = evaluate(dataset(), fail, mode='live')
    assert result['summary']['errors'] == 1
    assert result['summary']['false_negative'] == 2
    assert result['summary']['precision_on_labeled'] is None
    assert result['summary']['recall_on_expected'] == 0


@pytest.mark.parametrize('field', ['mode', 'dataset_sha256', 'timing_scope', 'version'])
def test_incompatible_baselines_are_rejected(field):
    current = evaluate(dataset(), lambda case: {}, mode='replay')
    baseline = deepcopy(current)
    baseline[field] = 'different'
    with pytest.raises(ValueError, match=field):
        compare(current, baseline)


def test_baseline_delta_and_no_network_reference_dataset():
    data = load_cases(Path(__file__).parents[1] / 'evaluation' / 'osint_cases.json')
    assert len(data['cases']) == 32
    assert data['live_ready'] is False
    assert all(case['origin']['test'].startswith('test_') for case in data['cases'])
    result = evaluate(data, lambda case: _verify_report(deepcopy(case['report']), case['place']), mode='replay')
    assert result['timing_scope'] == 'verification_only'
    assert result['summary']['labeled'] == 32
    assert all(value == 0 for value in compare(result, result).values())


def test_duplicate_canonical_labels_are_rejected(tmp_path):
    data = dataset()
    data['cases'][0]['labels'].append({'url': 'https://example.org/right?utm_source=x', 'status': 'rejected'})
    path = tmp_path / 'cases.json'
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match='duplicate label'):
        load_cases(path)
