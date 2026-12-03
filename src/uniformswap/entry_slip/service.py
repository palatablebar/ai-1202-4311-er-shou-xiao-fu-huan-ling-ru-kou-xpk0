from collections import Counter

from .present import render
from ..primitives import Problem, decode, fingerprint, stable


def stored(connection, owner, request):
    found = connection.execute('SELECT edition,signal_head,question,input_stamp,response FROM served_requests '
                               'WHERE owner=? AND request_id=?',(owner,request)).fetchone()
    if found is None:
        return None
    number,observed,question,signature,report = found
    return dict(edition=number,signal_head=observed,question=question,input_stamp=signature,result=decode(report))


def guard(connection, owner, request, message):
    signature = fingerprint(message)
    record = stored(connection,owner,request)
    if record and record['input_stamp'] != signature:
        raise Problem('REQUEST_ID_CONFLICT','request',409)
    return record,signature


def issue(connection, original, owner, stamp, frame, terms, retrieval, policy):
    values = render(frame,terms,retrieval,policy).summary()
    row = (owner,frame.request,stamp,values['edition'],values['signal_head'],terms.original,stable(values))
    info = connection.execute('''INSERT INTO served_requests VALUES (?,?,?,?,?,?,?)
        ON CONFLICT(owner,request_id) DO UPDATE SET
        edition=excluded.edition,signal_head=excluded.signal_head,question=excluded.question,response=excluded.response
        WHERE served_requests.input_stamp=excluded.input_stamp AND served_requests.response<>excluded.response''',row)
    if not info.rowcount and original is None:
        raise Problem('REQUEST_ID_CONFLICT','request',409)
    return values


def previous(connection, actor, follows):
    row = connection.execute('SELECT question,edition FROM served_requests WHERE owner=? AND request_id=?',(actor,follows)).fetchone()
    return {'question':row['question'],'edition':row['edition']} if row is not None else None


def reconcile(connection, capacity=150):
    recent = connection.execute("SELECT response FROM served_requests ORDER BY rowid DESC LIMIT ?",(capacity,))
    receipts = tuple(decode(row[0]) for row in recent)
    reasons = Counter()
    for receipt in receipts:
        counts = receipt['metrics']
        if counts['considered'] != counts['eligible'] + counts['withheld']:
            raise RuntimeError('stored disposition does not reconcile')
        reasons.update(receipt['filters'])
    return {'recent_receipts':len(receipts),'outcomes':dict(Counter(r['status'] for r in receipts)),
            'by_edition':dict(Counter(str(r['edition']) for r in receipts)),
            'observed_signal_head':max((r['signal_head'] for r in receipts),default=0),
            'uncovered':sum(not r['metrics']['query_coverage'] for r in receipts),
            'reason_totals':dict(reasons),'handover_assignment':inspect_household_split(receipts)}


def inspect_household_split(receipts):
    cohorts, broken, bucket_routes = {}, {}, {}
    for placement in receipts:
        for offer in placement['rows']:
            assignment = offer['details']
            group = assignment['allocation_group']
            variant = assignment['active_route']
            family = cohorts.setdefault(group, {})
            family[variant] = family.get(variant, 0) + 1
            history = bucket_routes.setdefault((placement['edition'],group,assignment['bucket']),set())
            if offer['reason'] == 'HANDOVER_BREAKER_OPEN':
                broken[group] = max(broken.get(group,0), assignment['failure_rate'])
            else:
                history.add(variant)
    changed_buckets = [{'group': group, 'edition': edition, 'bucket': bucket} for (edition,group,bucket),arms in sorted(bucket_routes.items()) if len(arms)>1]
    return {'routing_by_household_group': cohorts, 'maximum_breaker_rate': broken,
            'buckets_with_mixed_normal_assignments': changed_buckets, 'version_traffic': experiment_stability(receipts)}


def experiment_stability(responses):
    active_splits = {}
    for response in responses:
        for row in response['rows']:
            choice = row['details']
            signature = choice['allocation_group'],response['edition']
            counts = active_splits.setdefault(signature,{'fits':0,'direct':0,'fallbacks':0})
            if row['reason'] == 'HANDOVER_BREAKER_OPEN':
                counts['fallbacks'] += 1
                continue
            route = 'fits' if choice['active_route'] == 'fitting' else 'direct'
            counts[route] += 1
    return [{'group':group,'edition':edition,**sample} for (group,edition),sample in sorted(active_splits.items())]
