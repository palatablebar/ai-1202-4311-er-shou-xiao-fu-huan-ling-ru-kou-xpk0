from collections import defaultdict

from .contracts import Listing
from ..primitives import Problem, fingerprint, integer, key, real, text, vector, words


from dataclasses import dataclass

@dataclass(frozen=True)
class WardrobeOffersAttributes:
    arm: str
    allocation: str
    grades: tuple[str, ...]
    weight: int
    campaign: str
    min_events: int
    fail_limit: float

    @classmethod
    def read(cls, attributes):
        unknown = sorted(set(attributes) - {'arm', 'allocation', 'grades', 'weight', 'campaign', 'min_events', 'fail_limit'})
        if unknown:
            raise Problem('UNRECOGNIZED_ATTRIBUTE', unknown[0])
        if 'arm' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'arm')
        arm = text(attributes['arm'], 'arm', 96)
        if arm not in ('direct', 'fitting'):
            raise Problem('ATTRIBUTE_OUT_OF_DOMAIN', 'arm')
        if 'allocation' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'allocation')
        allocation = text(attributes['allocation'], 'allocation', 96)
        if 'grades' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'grades')
        grades = words(attributes['grades'], 'grades')
        if 'weight' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'weight')
        weight = integer(attributes['weight'], 'weight', 0, 10000)
        if 'campaign' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'campaign')
        campaign = text(attributes['campaign'], 'campaign', 96)
        if 'min_events' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'min_events')
        min_events = integer(attributes['min_events'], 'min_events', 1, 10000)
        if 'fail_limit' not in attributes:
            raise Problem('ATTRIBUTE_MISSING', 'fail_limit')
        fail_limit = real(attributes['fail_limit'], 'fail_limit', 0, 1)
        return cls(
            arm=arm,
            allocation=allocation,
            grades=grades,
            weight=weight,
            campaign=campaign,
            min_events=min_events,
            fail_limit=fail_limit,
        )

    def export(self):
        return {
            'arm': self.arm,
            'allocation': self.allocation,
            'grades': self.grades,
            'weight': self.weight,
            'campaign': self.campaign,
            'min_events': self.min_events,
            'fail_limit': self.fail_limit,
        }


def grade_eligibility(fields):
    if not set(fields['grades']) <= {'jr','sr'} or not fields['grades']:
        raise Problem('UNKNOWN_SCHOOL_GRADE')


def validate_fields(fields, schema):
    verified = WardrobeOffersAttributes.read(fields).export()
    grade_eligibility(verified)
    return verified


def review_rows(stream, policy, market):
    versions = defaultdict(list)
    rejected = []
    for line, raw in enumerate(stream, 1):
        try:
            listing = Listing.read(raw, market)
            row = listing.envelope()
            if not listing.withdraw:
                row['fields'] = validate_fields(listing.fields, policy)
        except Problem as error:
            rejected.append({'line': line, **error.response()})
            continue
        versions[listing.key].append((line, row))
    ordered = []
    for identity, candidates in sorted(versions.items()):
        values = defaultdict(list)
        newest = max(row['revision'] for _, row in candidates)
        for line, row in candidates:
            if row['revision'] == newest:
                values[fingerprint(row)].append((line,row))
            else:
                rejected.append({'line': line, 'error': 'SUPERSEDED_FEED_ROW', 'key': identity})
        if len(values) != 1:
            for colliding in values.values():
                rejected.extend({'line': line, 'error': 'REVISION_CONTENT_COLLISION', 'key': identity} for line, _ in colliding)
            continue
        copies = next(iter(values.values()))
        ordered.append(copies[0][1])
        rejected.extend({'line': line, 'error': 'DUPLICATE_FEED_ROW', 'key': identity} for line, _ in copies[1:])
    return ordered, sorted(rejected, key=lambda issue: issue['line'])
