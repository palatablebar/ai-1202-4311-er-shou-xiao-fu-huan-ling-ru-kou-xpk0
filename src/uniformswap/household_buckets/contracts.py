from dataclasses import dataclass, field
from typing import Mapping

from ..primitives import Problem, integer, real, text, words


@dataclass(frozen=True)
class Decision:
    hit: object
    eligible: bool
    reason: str
    value: float = 0.0
    details: Mapping = field(default_factory=dict)

    def alternatives(self):
        return self.hit.row['key'], self.reason


def allow(hit, reason, value, **evidence):
    return Decision(hit, True, reason, value, evidence)


def refuse(hit, reason, **evidence):
    return Decision(hit, False, reason, 0.0, evidence)


@dataclass(frozen=True)
class HouseholdLookup:
    household: str
    grade: str
    mutual_group: str
    prior_campaign: str

    @classmethod
    def read(cls, values):
        supported = {'grade', 'household', 'locale', 'mutual_group', 'prior_campaign'}
        unknown = sorted(values.keys() - supported)
        if unknown:
            raise Problem('UNKNOWN_QUERY_FACT', unknown[0])
        parsed = cls(
            household=text(values.get('household'), 'household'),
            grade=text(values.get('grade'), 'grade'),
            mutual_group=text(values.get('mutual_group'), 'mutual_group'),
            prior_campaign=text(values.get('prior_campaign'), 'prior_campaign'),
        )
        return parsed
