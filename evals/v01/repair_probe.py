"""Controlled one-call source-key injection; all following responses use the real model."""
import argparse
import asyncio
import json
from pathlib import Path
from unittest.mock import patch
from dotenv import load_dotenv
from . import runner
from .catalog import load_catalog


async def run(output):
    output.mkdir(parents=True, exist_ok=False)
    original = runner.model_for
    injection = {'injected': False, 'boundary': 'first present_candidates model tool arguments only'}

    def model_for(config, direct=False):
        model = original(config, direct=True)
        model.stream = False
        injection['model_stream'] = False
        class Probe:
            def __getattr__(self, name):
                return getattr(model, name)

            async def __call__(self, **kwargs):
                response = await model(**kwargs)
                def mutate(response):
                    injection['response_type'] = type(response).__name__
                    injection['block_types'] = [type(block).__name__ for block in response.content]
                    for block in response.content:
                        if (block.get('name') if isinstance(block, dict) else getattr(block, 'name', None)) != 'present_candidates' or injection['injected']:
                            continue
                        raw_input = block.get('input') if isinstance(block, dict) else block.input
                        args = json.loads(raw_input) if isinstance(raw_input, str) else json.loads(json.dumps(raw_input))
                        refs = [ref for card in args.get('candidates', []) for ref in card.get('evidence', []) if ref.get('id')]
                        if refs:
                            injection['original_arguments'] = json.loads(json.dumps(args))
                            injection['tool_call_id'] = block.get('id') if isinstance(block, dict) else block.id
                            refs[0]['evidence_id'] = refs[0].pop('id')
                            injection['injected_arguments'] = args
                            if isinstance(block, dict):
                                block['input'] = args
                            else:
                                block.input = json.dumps(args, ensure_ascii=False)
                            injection['injected'] = True
                    return response
                if hasattr(response, '__aiter__'):
                    async def stream():
                        async for chunk in response:
                            try:
                                yield mutate(chunk)
                            except Exception as error:
                                import traceback
                                injection['probe_error'] = {'type': type(error).__name__, 'message': str(error)[:200],
                                    'frames': [{'file': frame.filename.split('/')[-1], 'line': frame.lineno}
                                               for frame in traceback.extract_tb(error.__traceback__)]}
                                raise
                    return stream()
                return mutate(response)
        return Probe()

    trace = {'trace_id': 'controlled-source-key-injection', 'turns': [], 'injection': injection}
    with patch.object(runner, 'model_for', model_for):
        report = await runner.run_case(load_catalog()['CORE-03'], 'real', direct=True, trace=trace)
    (output / 'trace.json').write_text(json.dumps(trace, ensure_ascii=False, indent=2) + '\n')
    (output / 'report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'outcome': report['outcome'], 'injected': injection['injected']}, ensure_ascii=False))


if __name__ == '__main__':
    load_dotenv()
    parser = argparse.ArgumentParser()
    parser.add_argument('output', type=Path)
    asyncio.run(run(parser.parse_args().output))
