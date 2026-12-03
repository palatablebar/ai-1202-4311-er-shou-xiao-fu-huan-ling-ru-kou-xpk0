from collections import defaultdict
from ..primitives import Problem


def pending_changes(previous, shipment):
    for edit in shipment:
        identity = edit['key']
        known = previous.rows.get(identity)
        cancelled = previous.tombstones.get(identity,0)
        head_revision = max(cancelled,known['revision'] if known else 0)
        if edit['revision'] < head_revision:
            raise Problem('STALE_SOURCE_REVISION',identity,409)
        if edit['revision'] == head_revision:
            if edit == known or (edit['withdraw'] and edit['revision'] == cancelled):
                yield identity,None
            else:
                raise Problem('EDITION_RECORD_CONFLICT',identity,409)
        else:
            yield identity,edit


def apply_changes(previous, incoming):
    verified = dict(pending_changes(previous,incoming))
    active = {name:item for name,item in previous.rows.items() if verified.get(name) is None}
    tombstones = dict(previous.tombstones)
    audience = {ref:roles for ref,roles in previous.scoped.items() if verified.get(ref) is None}
    new = []
    for identifier, patch in verified.items():
        if not patch:
            continue
        new.append(identifier)
        if patch['withdraw']:
            tombstones[identifier] = patch['revision']
        else:
            active[identifier] = patch
            audience[identifier] = patch['audience']
    return active,tombstones,audience,sorted(new),sorted(verified.keys()-set(new))


def recover_rows(active, archive):
    withdrawn = active.tombstones
    saved = {name:record for name,record in archive.rows.items() if record['revision'] > withdrawn.get(name,0)}
    for ref in saved.keys() & active.scoped.keys():
        before = saved[ref]['audience']
        after = active.scoped[ref]
        if 'all' in before:
            saved[ref] = {**saved[ref],'audience':sorted(after)}
        elif 'all' not in after:
            saved[ref] = {**saved[ref],'audience':sorted(role for role in before if role in after)}
    return saved,dict(withdrawn),dict(active.scoped)


def allocation_groups(rows):
    pools = defaultdict(lambda: defaultdict(set))
    for entry in rows.values():
        offer = entry['fields']
        for grade in offer['grades']:
            pools[offer['campaign'], offer['allocation'], grade][offer['arm']].add(offer['weight'])
    return pools


def summarize_change(before, after):
    existing = allocation_groups(before)
    launches = allocation_groups(after)
    reports = []
    for (campaign, group, grade), weights in sorted(launches.items()):
        ambiguous = sorted(arm for arm, proposals in weights.items() if len(proposals) > 1)
        agreed = {arm: next(iter(proposals)) for arm, proposals in weights.items() if len(proposals) == 1}
        total = sum(agreed.values())
        ready = not ambiguous and set(agreed) == {'direct','fitting'} and total == 10_000
        arm_set = existing.get((campaign,group,grade), {})
        changed = {arm: int(anchor) for arm, anchor in agreed.items() if arm_set.get(arm) != {anchor}}
        reports.append({'campaign': campaign, 'allocation_group': group, 'school_grade': grade,
                        'planned_basis_points': agreed, 'live_booking_ready': ready,
                        'conflicting_arms': ambiguous, 'changed_weights': changed})
    removed = [dict(campaign=campaign, allocation_group=group, school_grade=grade)
               for campaign, group, grade in sorted(existing.keys()-launches.keys())]
    return {'family_traffic_plan': reports, 'closed_allocations': removed}
