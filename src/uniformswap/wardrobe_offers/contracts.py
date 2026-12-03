from dataclasses import dataclass, asdict
from typing import Any

from ..primitives import Problem, integer, key, record, text, vector, words


def visibility(draft):
    policy = words(draft.get('audience',['reader','reviewer']),'audience',4)
    checked = {'reader','reviewer','operator','all'}
    if not policy or not set(policy).issubset(checked):
        raise Problem('UNKNOWN_AUDIENCE','audience')
    return policy


def active_window(draft):
    left = integer(draft.get('opens'),'opens')
    right = integer(draft.get('closes'),'closes',1)
    if not left<right:
        raise Problem('EMPTY_INTERVAL','closes')
    return left,right


@dataclass(frozen=True)
class Listing:
    key: str
    revision: int
    label: str
    body: str
    market: str
    group: str
    opens: int
    closes: int
    audience: tuple[str, ...]
    tags: tuple[str, ...]
    fields: dict[str, Any]
    withdraw: bool = False

    def envelope(self):
        source = {**asdict(self), 'audience':list(self.audience), 'tags':list(self.tags)}
        return source

    @classmethod
    def read(cls, raw, market):
        change = record(raw,'row')
        identity = key(change.get('key'),'key')
        revision = integer(change.get('revision'),'revision',1)
        request = change.get('withdraw',False)
        match request:
            case True if type(request) is bool:
                if change.keys() - frozenset(('key','revision','withdraw')):
                    raise Problem('WITHDRAW_MUST_BE_BARE')
                return cls(identity,revision,'','',market,'',0,0,(),(),{},True)
            case False if type(request) is bool:
                pass
            case _:
                raise Problem('BOOLEAN_REQUIRED','withdraw')
        begin,finish = active_window(change)
        scope = visibility(change)
        if key(change.get('market'),'market') != market:
            raise Problem('FOREIGN_MARKET','market')
        details = record(change.get('fields'),'fields')
        if len(details)>30:
            raise Problem('TOO_MANY_FIELDS','fields')
        anchors = {p:text(change.get(p),p,n) for p,n in [('label',100),('body',1600)]}
        return cls(identity,revision,**anchors,market=market,group=key(change.get('group'),'group'),opens=begin,closes=finish,
                   fields=details,audience=scope,tags=words(change.get('tags',[]),'tags',18))


@dataclass(frozen=True)
class ImportRequest:
    batch: str
    rows: tuple

    @classmethod
    def read(cls, raw):
        return cls(key(raw.get('batch'), 'batch'), tuple(vector(raw.get('rows'), 'rows', 400)))
