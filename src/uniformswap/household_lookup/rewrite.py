import unicodedata
from ..primitives import integer, key, real
from string import ascii_lowercase, digits
import re

from .contracts import Span, normalize_with_offsets, normalized
from ..primitives import Problem


WORDS = re.compile(r'[\u3400-\u9fff]+|[a-z0-9]+(?:[.:-][a-z0-9]+)*|[^\W_\u3400-\u9fff]+', re.UNICODE)
FILLERS = frozenset({'找', '查', '问', '看', '借', '办', '调', '配', '约', '还有呢', '同前', '呢', 'where', 'please'})


def tokens(value):
    return tuple(dict.fromkeys(word.group(0) for word in WORDS.finditer(normalized(value))
                               if word.group(0) not in FILLERS))


class Dictionary:
    def __init__(self, rules, locale, at):
        self.branches = {}
        for rule in rules:
            term = normalized(rule['term'])
            supported = rule['locale'] in ('any',locale)
            if not term or not supported or not rule['from'] <= at < rule['until']:
                continue
            node = self.branches
            for char in term:
                node = node.setdefault(char,{})
            priority = rule['priority']*2+int(locale!='any' and rule['locale']==locale)
            node.setdefault(None,set()).add((normalized(rule['target']),priority))

    @staticmethod
    def word_char(char):
        return bool(char) and char.isascii() and char.isalnum()

    def matches(self, query, denied):
        size = len(query)
        for left in range(size):
            if left in denied:
                continue
            if left and self.word_char(query[left]) and self.word_char(query[left-1]):
                continue
            node = self.branches
            for pos in range(left,size):
                if pos in denied or query[pos] not in node:
                    break
                node = node[query[pos]]
                right = pos+1
                if right < size and self.word_char(query[pos]) and self.word_char(query[right]):
                    continue
                for replacement,preference in sorted(node.get(None,())):
                    yield left,right,replacement,preference


def select_matches(options):
    # Prefer a high-priority compound even when its shorter prefix starts first.
    result = []
    for candidate in sorted(options,key=lambda row:(-row[3],row[0]-row[1],row[0],row[2])):
        start, end, _, _ = candidate
        if all(end <= prior[0] or start >= prior[1] for prior in result):
            result.append(candidate)
    result.sort(key=lambda row: row[0])
    return tuple(result)


def expand(raw, aliases, locale, at):
    normalized_text, coordinates = normalize_with_offsets(raw)
    deny = set()
    for clause in re.finditer(r'(?<![^\s；;,，、])(?:[-!]|排除:)[^\s；;,，、]+',normalized_text):
        deny.update(range(clause.start(),clause.end()))
    lexicon = Dictionary(aliases,locale,at)
    edits = select_matches(tuple(lexicon.matches(normalized_text,deny)))
    cursor = 0
    seen, expanded = [], []
    for begin,end,value,weight in edits:
        start,finish = coordinates[begin][0],coordinates[end-1][1]
        if cursor > start:
            continue
        expanded.append(raw[cursor:start])
        expanded.append(' '+value+' ')
        seen.append(Span(start,finish,raw[start:finish],value,weight))
        cursor = finish
    expanded.append(raw[cursor:])
    report = ' '.join(''.join(expanded).split())
    if len(report)>640:
        raise Problem('QUERY_EXPANSION_TOO_LARGE')
    return report,tuple(seen)


def signed_terms(line):
    active, suppressed = [], []
    translated = line.translate(str.maketrans({each:' ' for each in '；;,，、'}))
    for term in translated.split():
        if term.startswith('排除:'):
            suppressed.extend(tokens(term[3:]))
        elif term.startswith(('!','-')):
            suppressed.extend(tokens(term.lstrip('!-')))
        else:
            active.extend(tokens(term))
    return tuple(dict.fromkeys(active)),tuple(dict.fromkeys(suppressed))

INLINE_FOCUS = re.compile(r'(?<!\S)年段=([^，；、,;\s]+)')


def extract_focus(body, facts):
    qualifier = None
    filtered = dict(facts)
    for occurrence in INLINE_FOCUS.finditer(body):
        value = unicodedata.normalize('NFKC',occurrence[1])
        try:
            parsed = key(value, 'grade')
        except (ValueError, OverflowError):
            raise Problem('INVALID_INLINE_GRADE', 'grade') from None
        if qualifier is not None and qualifier != parsed:
            raise Problem('CONFLICTING_INLINE_GRADE', 'grade')
        qualifier = parsed
    if qualifier is not None:
        if 'grade' in filtered and filtered['grade'] != qualifier:
            raise Problem('CONFLICTING_INLINE_GRADE', 'grade')
        filtered['grade'] = qualifier
    masked = INLINE_FOCUS.sub(lambda match: ' '*len(match[0]),body)
    return masked, filtered
