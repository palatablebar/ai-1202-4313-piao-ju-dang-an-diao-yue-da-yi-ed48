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
class FilingDialogue:
    class_: str
    purpose: str
    max_clauses: int
    copies: bool
    quote_budget: int | None

    @classmethod
    def read(cls, values):
        supported = {'class', 'copies', 'locale', 'max_clauses', 'purpose', 'quote_budget'}
        unknown = sorted(values.keys() - supported)
        if unknown:
            raise Problem('UNKNOWN_QUERY_FACT', unknown[0])
        copies = values.get('copies')
        if type(copies) is not bool:
            raise Problem('QUERY_BOOLEAN_REQUIRED', 'copies')
        budget = values.get('quote_budget')
        if budget is not None:
            budget = integer(budget, 'quote_budget', 1, 16000)
        parsed = cls(
            class_=text(values.get('class'), 'class'),
            purpose=text(values.get('purpose'), 'purpose'),
            max_clauses=integer(values.get('max_clauses'), 'max_clauses', 1, 10),
            copies=copies,
            quote_budget=budget,
        )
        return parsed
