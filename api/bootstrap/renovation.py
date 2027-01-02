"""Run once: python -m bootstrap.renovation --once; otherwise run the daily worker."""
import argparse
import asyncio
import json
import logging
from infrastructure.db.engine import create_request_engine
from infrastructure.renovation.worker import synchronize, run_worker
from .config import Settings


async def run(args):
    config = Settings()
    engine = create_request_engine(config.database_url)
    try:
        if args.once:
            result = await synchronize(engine, config, force=args.force)
            print(json.dumps(result, ensure_ascii=False))
            if result.get('configured') is False or any(isinstance(v, dict) and 'error' in v for v in result.values()):
                raise SystemExit(1)
        else:
            await run_worker(engine, config)
    finally:
        await engine.dispose()


if __name__ == '__main__':
    logging.basicConfig(level=logging.INFO)
    # HTTP request logs can expose credentials in operator-configured feed URLs.
    logging.getLogger('httpx').setLevel(logging.WARNING)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--once', action='store_true')
    parser.add_argument('--force', action='store_true', help='Ignore the persisted daily schedule')
    asyncio.run(run(parser.parse_args()))
