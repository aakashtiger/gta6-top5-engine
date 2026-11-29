"""Publish due Instagram slots in the background, with an observable heartbeat.

YouTube slots need no worker: they carry a native publishAt schedule. Instagram
has no native schedule, so this process only calls the same `run-due` command the
agent would call by hand. It never invents a post: every URL in the ledger came
from the platform's own response.
"""
import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

APP = Path(__file__).resolve().parent
sys.path.insert(0, str(APP))

import publish_schedule
import social_cli
from top5_engine import ROOT, now, read, write

STATUS = ROOT / 'data' / 'publish-worker.status.json'
STOP = ROOT / 'data' / 'publish-worker.stop'
LOG = ROOT / 'data' / 'publish-worker.log'


def log(line):
    stamp = datetime.now(timezone.utc).isoformat(timespec='seconds')
    with LOG.open('a', encoding='utf-8') as stream:
        stream.write(f'{stamp} {line}\n')


def heartbeat(started, last=None):
    view = publish_schedule.describe()
    write(STATUS, {'pid': os.getpid(), 'started_at': started, 'heartbeat_at': now(),
                   'next_slot': view['next_slot'], 'pending': len(view['pending']),
                   'last_result': last})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--interval', type=int, default=60, help='Seconds between checks')
    parser.add_argument('--max-hours', type=float, default=14.0)
    args = parser.parse_args()
    started = now()
    stop_at = time.time() + args.max_hours * 3600
    log(f'worker {os.getpid()} started interval={args.interval}s max_hours={args.max_hours}')
    last = None
    while time.time() < stop_at:
        if STOP.exists():
            log('stop file present; exiting')
            break
        try:
            if publish_schedule.due():
                last = social_cli.run_due(argparse.Namespace(dry_run=False))
                log('run-due ' + json.dumps(last, ensure_ascii=False))
        except ValueError as error:
            # Another publish process holds the lock; the next tick retries.
            log('skipped: ' + str(error))
        except Exception as error:
            last = {'error': type(error).__name__ + ': ' + str(error)}
            log('failed: ' + json.dumps(last, ensure_ascii=False))
        try:
            heartbeat(started, last)
        except Exception as error:
            log('heartbeat failed: ' + str(error))
        time.sleep(max(10, args.interval))
    try:
        STATUS.unlink()
    except FileNotFoundError:
        pass
    log('worker stopped')


if __name__ == '__main__':
    main()
