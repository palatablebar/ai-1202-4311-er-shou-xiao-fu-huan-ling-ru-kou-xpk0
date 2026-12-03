from dataclasses import dataclass, field

from ..primitives import Problem, integer, key, text, vector


@dataclass(frozen=True)
class Edition:
    number: int = 0
    stamp: str = 'empty'
    written_at: int = 0
    rows: dict = field(default_factory=dict)
    aliases: tuple = ()
    tombstones: dict = field(default_factory=dict)
    scoped: dict = field(default_factory=dict)

    def payload(self):
        return {'rows': self.rows, 'aliases': list(self.aliases),
                'tombstones': self.tombstones, 'scoped': self.scoped}


from itertools import combinations
import unicodedata


def alias_entries(data):
    dictionary = []
    for record in vector(data,'aliases',80):
        if not isinstance(record,dict):
            raise Problem('ALIAS_OBJECT_REQUIRED','aliases')
        phrases = {part:text(record.get(part),part,70) for part in ('term','target')}
        market = key(record.get('locale','any'),'locale')
        start = integer(record.get('from',0),'from')
        stop = integer(record.get('until',4_102_444_800),'until')
        if start>=stop:
            raise Problem('EMPTY_ALIAS_WINDOW','aliases')
        rank = integer(record.get('priority',0),'priority',0,100)
        identity = (unicodedata.normalize('NFKC',phrases['term']).casefold(),market,rank)
        line = dict(phrases,locale=market,priority=rank,**{'from':start,'until':stop})
        dictionary.append((identity,line))
    for (kind,left),(other,right) in combinations(dictionary,2):
        intersects = left['from'] < right['until'] and right['from'] < left['until']
        if kind == other and intersects:
            raise Problem('OVERLAPPING_ALIASES','aliases')
    return tuple(line for _,line in dictionary)
