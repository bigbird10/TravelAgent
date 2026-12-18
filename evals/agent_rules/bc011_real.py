"""Run BC-011 separately with synthetic sources and the T08H revision setup."""
import argparse
import asyncio
from dataclasses import replace
import json
import logging
import os
from pathlib import Path
from tempfile import mkdtemp
from unittest.mock import patch

from dotenv import load_dotenv

from travelagent.budget_reply import check_saved_reply
from . import t08h_real
from .p04_cases import catalog


async def main(explicit):
    if os.environ.get('MODEL_ID') != 'deepseek-flash':
        raise SystemExit('Expected deepseek-flash')
    root = Path('.local/badcases')
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    dest = Path(mkdtemp(prefix='bc011-explicit-' if explicit else 'bc011-real-', dir=root))
    print(dest, flush=True)
    case = next(c for c in catalog() if c.key == 'wrong_parent')
    if explicit:
        case = replace(case, message=case.message + '请在回复中单独一行按“全团预算目标为…元。”复述已保存的目标金额。')
    for i in range(1, 4):
        path = dest / f'wrong_parent-{i}.json'
        checks = []

        def capture(store, session_id, run_id, state, reply):
            review = check_saved_reply(store, session_id, run_id, state, reply)
            if state['versions'][-1]['number'] == 4:
                checks.append(dict(raw_reply=reply, verdict=review.verdict, claims=review.claims,
                                   corrections=review.corrections, output=review.text))
            return review

        with patch.object(t08h_real, 'catalog', return_value=[case]), patch(
                'travelagent.harness.check_saved_reply', capture):
            summary = await t08h_real.probe(case.key, i, path)
        trace = json.loads(path.read_text())
        if (summary['outcome'] != 'pass' or summary['unmatched'] or len(checks) != 1
                or t08h_real.sanitize(checks[0]['output']) != trace['final_reply']):
            print(summary['outcome'], summary['error'], summary['http'], flush=True)
            raise SystemExit(2)
        check = checks[0]
        trace['budget_review'] = {k: v for k, v in check.items() if k != 'output'}
        t08h_real.write_trace(path, trace)
        print(i, summary['http'], summary['unmatched'], check['verdict'],
              check['claims'], check['corrections'], flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--explicit', action='store_true')
    load_dotenv('.env', override=False)
    logging.disable(logging.CRITICAL)
    asyncio.run(main(parser.parse_args().explicit))
