from ..primitives import Problem
from hashlib import blake2b

from .contracts import allow, refuse


def household_bucket(family, group):
    digest = blake2b(digest_size=8, person=b'wardrobe-swap')
    digest.update(f'{family}|{group}'.encode())
    return int.from_bytes(digest.digest(), 'big') % 10_000


def handover_rate(signal):
    if signal is None:
        return 0, 0, None
    exposures = {receipt['receipt'] for receipt in signal.exposure}
    success_by_receipt = {receipt['receipt']:receipt['success'] for receipt in signal.outcome if receipt['receipt'] in exposures}
    failed = sum(not achieved for achieved in success_by_receipt.values())
    measured = len(success_by_receipt)
    return measured, failed, failed/measured if measured else None


def evaluate(hits, member, frame, states, intent):
    candidates, trace = {}, []
    for hit in hits:
        arm = hit.row['fields']
        if arm['arm'] in candidates:
            trace.append(refuse(hit, 'DUPLICATE_ARM_DEFINITION'))
        elif member.grade not in arm['grades'] or member.mutual_group != arm['allocation']:
            trace.append(refuse(hit, 'HOUSEHOLD_OUT_OF_STRATUM'))
        else:
            candidates[arm['arm']] = hit
    control = candidates.get('direct')
    treatment = candidates.get('fitting')
    if control is None or treatment is None:
        return trace + [refuse(hit, 'EXPERIMENT_PAIR_INCOMPLETE') for hit in candidates.values()]
    spec = treatment.row['fields']
    bucket = household_bucket(member.household, member.mutual_group)
    n, failed, rate = handover_rate(states.get(treatment.row['key']))
    reason = 'EXPERIMENT_ARM'
    if member.prior_campaign not in ('none', spec['campaign']):
        reason = 'OTHER_CAMPAIGN_HOLD'
    elif control.row['fields']['weight'] + spec['weight'] != 10_000:
        reason = 'ALLOCATION_NOT_CONSERVED'
    elif rate is not None and n >= spec['min_events'] and rate >= spec['fail_limit']:
        reason = 'HANDOVER_BREAKER_OPEN'
    pick = treatment if reason == 'EXPERIMENT_ARM' and bucket >= control.row['fields']['weight'] else control
    result = allow(pick, reason, 1, active_route=pick.row['fields']['arm'], bucket=bucket, receipts=n,
                   failures=failed, failure_rate=rate, allocation_group=member.mutual_group)
    trace.extend(refuse(hit, 'OTHER_ARM_ASSIGNED') for hit in candidates.values() if hit is not pick)
    return [result, *trace]



def uniform_allocation(hit, requirements, frame):
    """Displayed traffic uses the same basis points as deterministic assignment."""
    listing = hit.row
    row = listing['fields']
    value = row['weight']/100
    return {
        'traffic_percent': round(value, 6),
        'published_weight': row['weight'],
        'listing_revision': listing['revision'],
        'record_opens': listing['opens'],
        'record_closes': listing['closes'],
    }


def verify_need(self):
    if self.grade not in ('jr','sr'):
        raise Problem('UNKNOWN_SCHOOL_GRADE')



def handover_disposition(requirements, confirmed, excluded):
    review = {
        'requested_grade': requirements.grade,
        'mutual_group': requirements.mutual_group,
        'prior_route': requirements.prior_campaign,
    }
    effects = {reason:0 for reason in ('HOUSEHOLD_OUT_OF_STRATUM', 'EXPERIMENT_PAIR_INCOMPLETE')}
    measurements = {}
    for decision in confirmed:
        part = decision.details.get('receipts')
        if part is not None:
            measurements[decision.hit.row['key']] = part
    for deferred in excluded:
        restriction = deferred.reason
        if restriction in effects:
            effects[restriction] += 1
    review['dispositions'] = effects
    review['observed_receipts'] = measurements
    review['material_checks_complete'] = all(item.hit.row['revision']>0 for item in confirmed)
    return {'wardrobe_handoff':review}
