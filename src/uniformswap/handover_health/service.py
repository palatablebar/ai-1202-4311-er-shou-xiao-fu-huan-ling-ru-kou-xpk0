from .contracts import LiveEvent
from .fold import fold
from ..primitives import Problem, decode, integer, key, moment, real, stable


def validate(event):
    data = event.values
    kind = event.kind
    if kind == 'exposure':
        key(data.get('receipt'), 'receipt')
        key(data.get('arm'), 'arm')
        real(data.get('propensity'), 'propensity', 0.01, 1)
    elif kind == 'outcome':
        key(data.get('receipt'), 'receipt')
        if type(data.get('success')) is not bool:
            raise Problem('BOOLEAN_REQUIRED', 'success')
    elif kind == 'reservation':
        left = integer(data.get('opens'), 'opens')
        right = integer(data.get('closes'), 'closes')
        if right <= left:
            raise Problem('EMPTY_RESERVATION')
        key(data.get('request'), 'request')
    elif kind == 'reading':
        key(data.get('schema'), 'schema')
    return event


def write(connection, document, edition):
    supplied = validate(LiveEvent.parse(document))
    existing = connection.execute('''SELECT sequence,target,revision,event_type,observed_at,report FROM service_events
        WHERE event_id = ?''',(supplied.event,)).fetchone()
    content = stable(supplied.values)
    data = (supplied.target,supplied.revision,supplied.kind,supplied.at,content)
    if existing is not None:
        if tuple(existing)[1:] == data:
            return {'event':supplied.event,'sequence':existing['sequence'],'replayed':True}
        raise Problem('EVENT_ID_CONFLICT','event',409)
    served = edition.rows.get(supplied.target)
    if served is None or served['revision'] != supplied.revision:
        message = 'EVENT_TARGET_MISSING' if served is None else 'STALE_EVENT_REVISION'
        field,status = ('target',404) if served is None else ('revision',409)
        raise Problem(message,field,status)
    verify_transition(connection,supplied,served)
    allocated = connection.execute('''INSERT INTO service_events(event_id,target,revision,event_type,observed_at,report)
        SELECT ?,?,?,?,?,?''',(supplied.event,*data))
    return {'event':supplied.event,'sequence':allocated.lastrowid,'replayed':False}


def snapshot(connection, edition, at):
    return fold(connection, edition, at, max(at,moment()))




def verify_transition(connection, event, listing):
    """Apply handover feedback checks before appending an observation."""
    if event.kind == 'resume':
        cutoff = connection.execute("""SELECT MAX(observed_at) FROM service_events
            WHERE target=? AND event_type IN ('block','resume')""",(event.target,)).fetchone()[0]
        if cutoff is not None and event.at <= cutoff:
            raise Problem('STALE_RESUME','at',409)

    if event.kind == 'exposure' and (event.values['arm'] != listing['fields']['arm']):
        raise Problem('EXPOSURE_WRONG_VARIANT','arm',409)
    if event.kind in ('exposure','outcome'):
        cursor = connection.execute("""SELECT event_type,observed_at,report FROM service_events
            WHERE target=? AND revision=? AND event_type IN ('exposure','outcome')""",(event.target,event.revision))
        response = event.values['receipt']
        exposed = False
        for entry in cursor:
            evidence = decode(entry['report'])
            if evidence['receipt'] != response:
                continue
            if entry['event_type'] == event.kind:
                if evidence != event.values:
                    raise Problem('OBSERVATION_RECEIPT_CONFLICT','receipt',409)
            if entry['event_type'] == 'exposure' and entry['observed_at'] <= event.at:
                exposed = True
        if event.kind == 'outcome' and not exposed:
            raise Problem('OUTCOME_WITHOUT_PRIOR_EXPOSURE','receipt',409)
