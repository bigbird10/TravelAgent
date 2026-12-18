"""Run a fixed, offline subjective review over synthetic evidence."""

import argparse
import hashlib
import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator
from pydantic_core import PydanticCustomError

PROMPT_VERSION = 'phase7-itinerary-review-v1'
DIMENSIONS = ('pace', 'stated_preferences', 'reasoning_and_tradeoffs', 'lodging', 'dining')
STRATA = ('rule_pass', 'insufficient', 'disputed')


class Contract(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)


class Evidence(Contract):
    id: str = Field(min_length=1)
    text: str = Field(min_length=1, max_length=2000)


class DimensionResult(Contract):
    status: Literal['scored', 'insufficient', 'not_applicable']
    score: int | None = Field(default=None, ge=1, le=5)
    rationale: str = Field(min_length=1, max_length=400)
    evidence_ids: list[str] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)

    @model_validator(mode='after')
    def score_requires_evidence(self):
        if self.status == 'scored':
            if self.score is None:
                raise PydanticCustomError('scored_requires_score', 'Scored dimensions require a score')
            if not self.evidence_ids:
                raise PydanticCustomError('scored_requires_evidence', 'Scored dimensions require evidence')
            if self.missing:
                raise PydanticCustomError('scored_requires_empty_missing', 'Scored dimensions require empty missing')
        elif self.score is not None:
            raise PydanticCustomError('unscored_requires_null', 'Only scored dimensions carry scores')
        if self.status == 'insufficient' and not self.missing:
            raise PydanticCustomError('insufficient_requires_missing', 'Insufficient dimensions require missing evidence')
        return self


class ReviewInput(Contract):
    case_id: str
    material: Literal['synthetic']
    evidence: list[Evidence] = Field(min_length=1)
    applicable: list[str]


class ReviewCase(ReviewInput):
    stratum: Literal['rule_pass', 'insufficient', 'disputed']
    fixed_review: dict[str, DimensionResult]

    @model_validator(mode='after')
    def review_contract(self):
        ids = {item.id for item in self.evidence}
        if len(ids) != len(self.evidence) or set(self.fixed_review) != set(DIMENSIONS):
            raise ValueError('Evidence IDs must be unique and all dimensions must be present')
        if not set(self.applicable) <= set(DIMENSIONS):
            raise ValueError('Unknown applicable dimension')
        for key, result in self.fixed_review.items():
            if (result.status == 'not_applicable') != (key not in self.applicable):
                raise ValueError('Result does not match dimension applicability')
            if not set(result.evidence_ids) <= ids:
                raise ValueError('Unknown evidence anchor')
        return self


def run_review(cases, seed, per_stratum):
    for stratum in STRATA:
        group = sorted((case for case in cases if case.stratum == stratum),
                       key=lambda case: hashlib.sha256(f'{seed}:{case.case_id}'.encode()).digest())
        for case in group[:per_stratum]:
            evidence = case.model_dump(exclude={'stratum', 'fixed_review'})
            fingerprint = hashlib.sha256(json.dumps(evidence, sort_keys=True).encode()).hexdigest()
            yield {'input': evidence, 'input_sha256': fingerprint, 'sampling_stratum': case.stratum, 'reviewer': 'fixed-fixture',
                   'prompt_version': PROMPT_VERSION, 'result_version': 1,
                   'dimensions': {key: result.model_dump() for key, result in case.fixed_review.items()},
                   'human_comparison': None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--seed', default='phase7-review')
    parser.add_argument('--per-stratum', type=int, default=1)
    args = parser.parse_args()
    if args.per_stratum < 1:
        parser.error('--per-stratum must be positive')
    cases = [ReviewCase.model_validate(case) for case in json.loads(args.input.read_text())]
    if len({case.case_id for case in cases}) != len(cases):
        parser.error('duplicate case IDs')
    result = {'seed': args.seed, 'per_stratum': args.per_stratum,
              'reviews': list(run_review(cases, args.seed, args.per_stratum))}
    with args.output.open('x', encoding='utf-8') as out:
        json.dump(result, out, ensure_ascii=False, indent=2)


if __name__ == '__main__':
    main()
