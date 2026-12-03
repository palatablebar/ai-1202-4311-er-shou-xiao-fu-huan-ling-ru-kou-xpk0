"""Experiment-pair completion and group-level ranking.

Text retrieval can surface only one arm of a (campaign, allocation) split.
The desk still has to answer with one actionable channel, so when a single arm
is recalled we look the partner arm up in the *current* edition catalog, using
the same visibility/stratum rules the caller already applied. Groups are then
ranked on combined pair evidence so a strong lexical match on one arm cannot
drag the whole split ahead of a better-matching pair.
"""

from .contracts import Hit


ARMS = ('direct', 'fitting')


def pair_catalog(visible_rows, grade, allocation):
    """Index the visible catalog as (campaign, allocation) -> arm -> rows.

    Only rows this household can actually use are indexed: the right shunt
    group and a grade band covering the request.
    """
    pairs = {}
    for row in visible_rows.values():
        arm = row['fields']
        if arm['allocation'] != allocation or grade not in arm['grades']:
            continue
        signature = (arm['campaign'], arm['allocation'])
        pairs.setdefault(signature, {}).setdefault(arm['arm'], []).append(row)
    return pairs


def completed_hit(row, edition):
    return Hit(row=row, score=0.0, routes=('pair',), overlap=(), edition=edition)


def complete_pairs(hits, visible_rows, facts, edition):
    """Finish one-sided recalls with the partner arm and rank whole groups.

    Returns ``(ordered_hits, completed_count, group_trace)``. A group only
    exists when at least one of its arms carried positive retrieval evidence;
    the catalog can fill a missing arm but cannot conjure relevance on its
    own. Group strength is the sum of every recalled arm's fused scores, so
    neither arm can dominate the ranking alone.
    """
    grade = facts.get('grade')
    allocation = facts.get('mutual_group')
    catalog = pair_catalog(visible_rows, grade, allocation)

    groups = {}
    stranded = []
    for hit in hits:
        arm = hit.row['fields']
        signature = (arm['campaign'], arm['allocation'])
        partners = catalog.get(signature)
        if not partners or arm['arm'] not in partners:
            stranded.append(hit)
            continue
        bucket = groups.setdefault(signature, {arm_name: [] for arm_name in ARMS})
        bucket[arm['arm']].append(hit)

    completed = 0
    ordered = []
    trace = []
    for signature, bucket in sorted(groups.items(),
                                    key=lambda item: (-sum(hit.score for hits_ in item[1].values()
                                                           for hit in hits_), item[0])):
        partners = catalog[signature]
        group_hits = [hit for arm_name in ARMS for hit in bucket[arm_name]]
        if set(partners) != set(ARMS):
            # The catalog cannot supply one arm of this split at all.
            stranded.extend(group_hits)
            trace.append({'campaign': signature[0], 'allocation_group': signature[1],
                          'complete': False,
                          'group_score': sum(hit.score for hit in group_hits)})
            continue
        filled = []
        for arm_name in ARMS:
            if not bucket[arm_name]:
                row = sorted(partners[arm_name], key=lambda entry: entry['key'])[0]
                synthetic = completed_hit(row, edition)
                bucket[arm_name].append(synthetic)
                filled.append(arm_name)
                completed += 1
        group_hits = [hit for arm_name in ARMS for hit in bucket[arm_name]]
        trace.append({'campaign': signature[0], 'allocation_group': signature[1],
                      'complete': True,
                      'group_score': sum(hit.score for hit in group_hits),
                      'filled_arms': tuple(sorted(filled))})
        ordered.extend(sorted(group_hits, key=lambda hit: (-hit.score, hit.row['fields']['arm'],
                                                           hit.row['key'])))

    ordered.extend(stranded)
    return tuple(ordered), completed, tuple(trace)
