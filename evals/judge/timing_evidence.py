"""Project verified timing facts from synthetic, source-bound schedule fixtures."""

from hashlib import sha256
import json
from pathlib import Path
from typing import Literal

from pydantic import Field, model_validator

from .contracts import Contract

TIMING_FIXTURES = Path(__file__).resolve().parents[2] / 'scripts/phase7/itinerary-timing-evidence.json'
INTERVAL_FIXTURES = TIMING_FIXTURES.with_name('itinerary-activity-intervals.json')
CLOCK = r'^(?:(?:[01][0-9]|2[0-3]):[0-5][0-9]|24:00)$'


def minute(clock):
    hour, part = map(int, clock.split(':'))
    return hour * 60 + part


class Span(Contract):
    start: str = Field(pattern=CLOCK)
    end: str = Field(pattern=CLOCK)

    @property
    def bounds(self):
        return minute(self.start), minute(self.end)

    @model_validator(mode='after')
    def positive_duration(self):
        start, end = self.bounds
        if start >= end:
            raise ValueError('Time range must have positive duration within a single day')
        return self


class Block(Span):
    kind: Literal['activity', 'seated_rest', 'other']


class BoundSchedule(Contract):
    sources: dict[str, str] = Field(min_length=1)
    blocks: list[Block]

    @model_validator(mode='after')
    def no_overlapping_blocks(self):
        bounds = sorted(block.bounds for block in self.blocks)
        if any(left[1] > right[0] for left, right in zip(bounds, bounds[1:])):
            raise ValueError('Structured activity blocks overlap')
        return self


class TimingEvidence(BoundSchedule):
    sources: dict[str, str] = Field(min_length=2)
    window: Span
    minimum_minutes: int = Field(gt=0)
    complete_schedule: bool


def describe_interval(start, end):
    minutes = end - start
    if not minutes:
        return {'minutes': 0, 'interval': None}
    start_hour, start_minute = divmod(start, 60)
    end_hour, end_minute = divmod(end, 60)
    return {'minutes': minutes, 'interval': f'{start_hour:02d}:{start_minute:02d}–{end_hour:02d}:{end_minute:02d}'}


def longest_interval(intervals):
    return describe_interval(*max(intervals, key=lambda span: span[1] - span[0], default=(0, 0)))


def verify_sources(sources, evidence):
    hashes = {row.id: sha256(row.text.encode()).hexdigest() for row in evidence}
    if any(hashes.get(key) != digest for key, digest in sources.items()):
        raise ValueError('Timing evidence no longer matches the frozen sources')


def timing_facts(fixture, evidence):
    """Only infer empty time when complete, and only count explicit seated-rest blocks."""
    verify_sources(fixture.sources, evidence)
    start, end = fixture.window.bounds
    occupied, seated = [], []
    for block in fixture.blocks:
        left, right = block.bounds
        clipped = max(start, left), min(end, right)
        if clipped[0] < clipped[1]:
            occupied.append(clipped)
            if block.kind == 'seated_rest':
                seated.append(clipped)
    boundaries = [(start, start), *sorted(occupied), (end, end)]
    gaps = [(a[1], b[0]) for a, b in zip(boundaries, boundaries[1:]) if a[1] < b[0]]
    allocated_rest = longest_interval(seated)
    return {
        '证据编号': sorted(fixture.sources),
        '需求窗口': f'{fixture.window.start}–{fixture.window.end}',
        '要求连续坐休分钟': fixture.minimum_minutes,
        '窗口日程已完整保留': fixture.complete_schedule,
        '窗口内最长计划空档': longest_interval(gaps) if fixture.complete_schedule else None,
        '窗口内已明确安排的最长一段连续坐休': allocated_rest if seated or fixture.complete_schedule else None,
    }


def load_timing_facts(case_id, evidence):
    raw = json.loads(TIMING_FIXTURES.read_text(encoding='utf-8')).get(case_id)
    return timing_facts(TimingEvidence.model_validate(raw), evidence) if raw is not None else None


def load_activity_intervals(case_id, evidence):
    raw = json.loads(INTERVAL_FIXTURES.read_text(encoding='utf-8')).get(case_id)
    if raw is None:
        return None
    fixture = BoundSchedule.model_validate(raw)
    verify_sources(fixture.sources, evidence)
    bounds = sorted(block.bounds for block in fixture.blocks)
    return {
        '证据编号': sorted(fixture.sources),
        '相邻所列活动之间的计划间隔': [
            describe_interval(before[1], after[0]) for before, after in zip(bounds, bounds[1:])
        ],
    }
