"""Process-local AG-UI progress events for the single-worker application."""

import asyncio
from contextlib import contextmanager
import json
from time import time


def sse(event):
    return 'data: ' + json.dumps(event, ensure_ascii=False, separators=(',', ':')) + '\n\n'


class RunEvents:
    def __init__(self):
        self._subscribers = {}
        self._active = {}

    @contextmanager
    def subscribe(self, session_id):
        queue = asyncio.Queue(maxsize=32)
        subscribers = self._subscribers.setdefault(session_id, set())
        subscribers.add(queue)
        try:
            yield queue
        finally:
            subscribers.remove(queue)
            if not subscribers:
                self._subscribers.pop(session_id, None)

    def _publish(self, session_id, event):
        event = {**event, 'timestamp': int(time() * 1000)}
        for queue in self._subscribers.get(session_id, ()):
            if queue.full():
                while not queue.empty():
                    queue.get_nowait()
                # Reconcile durable state rather than delivering a partial lifecycle.
                queue.put_nowait(None)
                continue
            queue.put_nowait(event)

    def started(self, session_id, run_id, revision):
        self._active[session_id] = (run_id, None)
        self._publish(session_id, {'type': 'RUN_STARTED', 'threadId': session_id, 'runId': run_id,
                                   'metadata': {'revision': revision}})

    def progress(self, session_id, run_id, stage, **details):
        if self._active.get(session_id, (None,))[0] != run_id:
            return
        value = {'runId': run_id, 'stage': stage, **details}
        self._active[session_id] = (run_id, value)
        self._publish(session_id, {'type': 'CUSTOM', 'name': 'travelagent.progress', 'value': value})

    def snapshot(self, session_id, run, revision, waiting, version):
        run_id = run['run_id'] if run else None
        active_id, progress = self._active.get(session_id, (None, None))
        return {'type': 'STATE_SNAPSHOT', 'snapshot': {
            'threadId': session_id, 'runId': run_id, 'status': run['status'] if run else None,
            'revision': revision, 'waitingId': waiting['waiting_id'] if waiting else None,
            'waitingType': waiting['type'] if waiting else None, 'version': version,
            'progress': progress if active_id == run_id and run and run['status'] == 'running' else None,
        }}

    def finished(self, session_id, snapshot):
        state = snapshot['snapshot']
        run_id, status = state['runId'], state['status']
        if run_id == self._active.get(session_id, (None,))[0]:
            self._active.pop(session_id, None)
        if status in {'failed', 'cancelled', 'interrupted'}:
            message = {'failed': '本轮执行失败。', 'cancelled': '本轮已取消。', 'interrupted': '本轮执行已中断。'}[status]
            self._publish(session_id, {'type': 'RUN_ERROR', 'message': message, 'code': status,
                                       'metadata': {'runId': run_id, 'revision': state['revision']}})
            return
        outcome = {'type': 'success'}
        if state['waitingId']:
            self._publish(session_id, snapshot)
            outcome = {'type': 'interrupt', 'interrupts': [{
                'id': state['waitingId'], 'reason': 'input_required',
                'metadata': {'waitingType': state['waitingType']},
            }]}
        self._publish(session_id, {'type': 'RUN_FINISHED', 'threadId': session_id, 'runId': run_id,
                                   'outcome': outcome, 'result': {'status': status, 'revision': state['revision'],
                                                                  'version': state['version']}})
