from functools import lru_cache
from .contracts import Hit, Retrieval, visible_listing
from .pairing import complete_pairs
from .postings import Postings, domain_lane, rank_fuse
from ..primitives import Problem, decode, stable


@lru_cache(maxsize=12)
def catalog_slice(number, seal, feed):
    return Postings(decode(feed))


def collect_hits(rows, dictionary, latest, budget):
    if not rows or not dictionary.positive:
        return (),dict.fromkeys(('lexical','facet','domain'),0)
    document_set = catalog_slice(latest.number,latest.stamp,stable(rows))
    unmasked = document_set.eligible(dictionary.excluded)
    terms = dictionary.positive
    indexed = document_set.lexical(terms,unmasked)
    nearby = document_set.secondary(terms,unmasked)
    labeled = domain_lane(document_set,dictionary,indexed.keys()|nearby.keys())
    lane_data = {'lexical':indexed,'facet':nearby,'domain':labeled}
    ledger = rank_fuse(lane_data,budget)
    ordered = sorted(ledger,key=lambda item:(-ledger[item][0],item))
    compact = tuple(Hit(document_set.documents[item],*ledger[item],document_set.matched(item,terms),latest.number) for item in ordered)
    return compact,{side:len(available) for side,available in lane_data.items()}


def retrieve(intent, edition, frame, live):
    versions = {intent.edition,edition.number,live.edition}
    if len(versions)!=1 or intent.stamp!=edition.stamp:
        raise Problem('RETRIEVAL_VERSION_CHANGED',status=409)
    visible_rows = [row for name,row in sorted(edition.rows.items())
                    if visible_listing(row,frame.actor,frame.at,live.states.get(name))]
    found,sizes = collect_hits(visible_rows,intent,edition,max(16,frame.size*4))
    finished,filled,group_trace = complete_pairs(found,{row['key']:row for row in visible_rows},
                                                 intent.facts,edition.number)
    sizes = {**sizes,'pair':filled}
    return Retrieval(edition.number,edition.stamp,finished,len(visible_rows),sizes,group_trace)
