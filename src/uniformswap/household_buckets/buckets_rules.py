from ..primitives import Problem
from hashlib import blake2b

from .contracts import allow, refuse


ARMS = ('direct', 'fitting')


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


def _index_groups(hits, member):
    """Bucket candidate hits by (campaign, allocation), applying stratum checks."""
    groups, trace = {}, []
    for hit in hits:
        arm = hit.row['fields']
        signature = (arm['campaign'], arm['allocation'])
        bucket = groups.setdefault(signature, {})
        if arm['arm'] in bucket:
            trace.append(refuse(hit, 'DUPLICATE_ARM_DEFINITION'))
        elif member.grade not in arm['grades'] or member.mutual_group != arm['allocation']:
            trace.append(refuse(hit, 'HOUSEHOLD_OUT_OF_STRATUM'))
        else:
            bucket[arm['arm']] = hit
    return groups, trace


def _evaluate_group(member, arms, states):
    """Rule on one complete pair; returns the chosen hit plus every verdict."""
    control, treatment = arms['direct'], arms['fitting']
    decisions = []
    spec = treatment.row['fields']
    bucket = household_bucket(member.household, member.mutual_group)
    n, failed, rate = handover_rate(states.get(treatment.row['key']))
    reason = 'EXPERIMENT_ARM'
    if member.prior_campaign not in ('none', spec['campaign']):
        reason = 'OTHER_CAMPAIGN_HOLD'
    elif control.row['fields']['weight'] + spec['weight'] != 10_000:
        # Re-weighted catalog no longer conserves the full traffic share:
        # the whole split is paused, neither arm may issue an entry.
        reason = 'ALLOCATION_NOT_CONSERVED'
    elif rate is not None and n >= spec['min_events'] and rate >= spec['fail_limit']:
        reason = 'HANDOVER_BREAKER_OPEN'

    if reason in ('OTHER_CAMPAIGN_HOLD', 'ALLOCATION_NOT_CONSERVED'):
        # The household cannot use this split, or its catalog mix no longer
        # conserves the full traffic share: pause the whole group.
        for arm_name in ARMS:
            decisions.append(refuse(arms[arm_name], reason, bucket=bucket, receipts=n,
                                    failures=failed, failure_rate=rate,
                                    allocation_group=member.mutual_group))
        return None, decisions

    if reason == 'HANDOVER_BREAKER_OPEN':
        # Fitting handover is tripped. The only remaining channel is the still
        # serviceable direct arm of the same allocation group.
        decisions.append(refuse(treatment, reason, bucket=bucket, receipts=n,
                                failures=failed, failure_rate=rate,
                                allocation_group=member.mutual_group))
        chosen = control
    else:
        chosen = treatment if reason == 'EXPERIMENT_ARM' and bucket >= control.row['fields']['weight'] else control
        other = treatment if chosen is control else control
        decisions.append(refuse(other, 'OTHER_ARM_ASSIGNED', bucket=bucket, receipts=n,
                                failures=failed, failure_rate=rate,
                                allocation_group=member.mutual_group))

    decisions.append(allow(chosen, reason, 1, active_route=chosen.row['fields']['arm'],
                           bucket=bucket, receipts=n, failures=failed, failure_rate=rate,
                           allocation_group=member.mutual_group))
    return chosen, decisions


def evaluate(hits, member, frame, states, intent):
    groups, trace = _index_groups(hits, member)
    for signature in sorted(groups):
        arms = groups[signature]
        if set(arms) != set(ARMS):
            # Recall plus catalog completion still cannot find both arms:
            # nothing in this split may be issued.
            trace.extend(refuse(hit, 'EXPERIMENT_PAIR_INCOMPLETE') for hit in arms.values())
            continue
        _, verdicts = _evaluate_group(member, arms, states)
        trace.extend(verdicts)
    return trace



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
    effects = {reason:0 for reason in ('HOUSEHOLD_OUT_OF_STRATUM', 'EXPERIMENT_PAIR_INCOMPLETE',
                                       'ALLOCATION_NOT_CONSERVED', 'OTHER_CAMPAIGN_HOLD')}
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
