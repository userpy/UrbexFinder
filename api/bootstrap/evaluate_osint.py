"""Run with python -m bootstrap.evaluate_osint [--live] [--baseline result.json]."""
import argparse
from copy import deepcopy
import json
from pathlib import Path

from domain.rules import DomainError
from infrastructure.osint.reports.evaluation import compare, evaluate, load_cases
from infrastructure.osint.report_runtime import report_events
from infrastructure.osint.reports.verification import _verify_report
from infrastructure.osint.service import build_osint_report


def main():
    parser = argparse.ArgumentParser(description='Evaluate OSINT using explicitly labeled repository cases')
    parser.add_argument('dataset', nargs='?', type=Path,
                        default=Path(__file__).parents[1] / 'evaluation' / 'osint_cases.json')
    parser.add_argument('--live', action='store_true', help='Query configured external services (no DB writes)')
    parser.add_argument('--baseline', type=Path, help='Compare with a previous result for the same dataset/mode')
    parser.add_argument('--output', type=Path, help='Write JSON here; otherwise print to stdout')
    args = parser.parse_args()
    try:
        dataset = load_cases(args.dataset)
        if args.live:
            if not dataset.get('live_ready'):
                parser.error('Live mode requires a live_ready=true dataset with reviewed real URLs')
            from bootstrap.config import Settings
            config = Settings()
            if not config.searxng_url:
                parser.error('Live mode requires URBEX_SEARXNG_URL')

            def runner(case):
                place = dict(case['place'])
                place.setdefault('id', 0)
                events = report_events(lambda runtime: build_osint_report(
                    config.searxng_url, config.origin, place,
                    vk_token=config.vk_access_token, semantic_url=config.semantic_url, runtime=runtime,
                ))
                for event in events:
                    if event['type'] == 'error':
                        raise DomainError(event['detail'], event['status'])
                    if event['type'] == 'complete':
                        return event['report']
        else:
            def runner(case):
                if not isinstance(case.get('report'), dict):
                    raise ValueError(f"Replay needs a saved report: {case['id']}")
                return _verify_report(deepcopy(case['report']), case['place'])
        result = evaluate(dataset, runner, mode='live' if args.live else 'replay')
        if args.baseline:
            result['delta_vs_baseline'] = compare(result, json.loads(args.baseline.read_text()))
        encoded = json.dumps(result, ensure_ascii=False, indent=2) + '\n'
        if args.output:
            args.output.write_text(encoded)
        else:
            print(encoded, end='')
    except (ValueError, OSError) as exc:
        parser.error(str(exc))


if __name__ == '__main__':
    main()
