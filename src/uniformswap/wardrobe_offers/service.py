from .contracts import ImportRequest
from .manifest import review_rows
from ..primitives import Problem, decode, fingerprint, stable


def seen(sql, identifier):
    evidence = sql.execute('SELECT * FROM freight_inbox WHERE batch=?',(identifier,)).fetchone()
    return dict(evidence) if evidence is not None else None


def register(connection, message, policy, market):
    freight = ImportRequest.read(message)
    prior = seen(connection,freight.batch)
    signature = fingerprint(freight.rows)
    if prior is None:
        loaded, detached = review_rows(freight.rows,policy,market)
        plan = {'rows':loaded,'quarantine':detached}
        connection.execute('INSERT INTO freight_inbox (stamp,batch,envelope) SELECT ?,?,?',
                           (signature,freight.batch,stable(plan)))
    elif prior['stamp']==signature:
        plan = decode(prior['envelope'])
    else:
        raise Problem('IMPORT_ID_CONFLICT','batch',409)
    note = {'batch':freight.batch,'accepted':len(plan['rows']),'replayed':prior is not None}
    note['quarantine'] = list(plan['quarantine'])
    return note


def get(connection, batch):
    prior = seen(connection,batch)
    if prior:
        return decode(prior['envelope'])
    raise Problem('IMPORT_MISSING','batch',404)
