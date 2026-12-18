"""Detect repeated source failures within one Agent run."""

from collections import deque
from hashlib import sha256
import json


class LoopDetector:
    def __init__(self):
        self._history = deque(maxlen=6)
        self._triggered = False
        self._pending = None

    def observe(self, tool, arguments, result):
        encoded = json.dumps(arguments, sort_keys=True, ensure_ascii=False).encode()
        request = (tool, sha256(encoded).digest())
        status = result.get('status')
        failure = None
        if status in {'timeout', 'unavailable'} and not result.get('evidence_ids'):
            reasons = {
                (item.get('category'), item.get('status'))
                for item in result.get('missing', ())
            }
            failure = (status, reasons)

        self._history.append((request, failure))
        if self._pending is not None:
            pending_request, pending_failure = self._pending
            if request == pending_request and failure != pending_failure:
                self._pending = None
        if self._triggered or failure is None:
            return False

        count = 0
        for previous_request, previous_failure in reversed(self._history):
            if previous_request != request:
                continue
            if previous_failure != failure:
                break
            count += 1
        if count < 3:
            return False
        self._triggered = True
        self._pending = (request, failure)
        return True

    def take_hint(self):
        if self._pending is None:
            return None
        (tool, _), (status, _) = self._pending
        self._pending = None
        reason = '超时' if status == 'timeout' else '暂不可用'
        return (f'运行提示：{tool} 在相同查询条件下已三次返回{reason}，没有获得新证据。'
                '请优先利用仍适用的已有资料继续。无法核实的事项标为待核实，'
                '确实缺少继续所需的用户信息时再提问。')
