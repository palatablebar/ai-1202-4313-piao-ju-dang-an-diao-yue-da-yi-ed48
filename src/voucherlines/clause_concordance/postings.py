from collections import Counter, defaultdict
from math import log1p
import re
import unicodedata


UNIT = re.compile(r'[\u3400-\u9fff]+|[^\W_]+', re.UNICODE)


def searchable(value):
    return unicodedata.normalize('NFKC', value).casefold()


def fragments(value):
    bits = []
    for word in UNIT.findall(searchable(value)):
        bits.append(word)
        if all('\u3400' <= ch <= '\u9fff' for ch in word):
            bits.extend(word[i:i+2] for i in range(len(word) - 1))
    return bits


from collections import defaultdict
import re


def close_positions(positions):
    if not positions:
        return 0
    frontier = [(-1,0)]
    for choices in positions:
        updated = {(prior, count) for prior, count in frontier}
        for earlier, matched in frontier:
            for offset in choices[:18]:
                if earlier < offset:
                    updated.add((offset,matched+1))
        frontier = sorted(updated, key=lambda state:(-state[1],state[0]))[:32]
    return frontier[0][1]


class Postings:
    def __init__(self, rows):
        self.documents = {row['key']:row for row in rows}
        self.display = {}
        self.tags = {}
        self.corpus = {}
        self.inverted = defaultdict(set)
        for identifier, row in self.documents.items():
            caption, description = searchable(row['label']), searchable(row['body'])
            tags = tuple(searchable(term) for term in row['tags'])
            self.display[identifier] = (caption,description)
            self.tags[identifier] = tags
            unified = ' '.join((caption,*tags,description))
            self.corpus[identifier] = unified
            for part in set(fragments(unified)):
                self.inverted[part].add(identifier)

    def lexical(self, query, eligible):
        paths = defaultdict(list)
        for index, word in enumerate(query):
            neighbors = set().union(*(self.inverted[gram] for gram in fragments(word) if gram in self.inverted))
            for candidate in neighbors & eligible:
                locations = [match.start() for match in re.finditer(re.escape(word),self.corpus[candidate])]
                paths[candidate].append((index,locations))
        ratings = {}
        for reference, steps in paths.items():
            explicit_hits = [positions for _,positions in steps if positions]
            in_order = close_positions(explicit_hits)
            front_page = sum(term in self.display[reference][0] for term in query)
            ratings[reference] = in_order*4 + len(explicit_hits)*2 + len(steps)*0.35 + front_page
        return ratings

    def eligible(self, negative):
        denied = {name for name, fields in self.display.items()
                  if any(any(term in field for field in (*fields, *self.tags[name])) for term in negative)}
        return self.documents.keys() - denied

    def matched(self, name, terms):
        title, detail = self.display[name]
        return tuple(term for term in terms if term in title or term in detail or term in self.tags[name])

    def secondary(self, terms, eligible):
        cited = {}
        for identifier in eligible:
            label, detail = self.display[identifier]
            found = [point for word in terms if (point := detail.find(word)) >= 0]
            if found:
                found.sort()
                concentration = (len(found)*2)/(1+found[-1]-found[0])
                cited[identifier] = concentration + 2*sum(word in label for word in terms)
        return cited


def rank_fuse(channels, cap):
    ledger = defaultdict(list)
    for label, raw in channels.items():
        ranked = sorted((name for name in raw if raw[name] > 0), key=lambda name: (-raw[name], name))
        for rank, name in enumerate(ranked[:cap], 1):
            ledger[name].append((label, 1.0 / (28 + rank)))
    return {name: (sum(score for _, score in evidence), tuple(lane for lane, _ in evidence))
            for name, evidence in ledger.items()}


LOCATOR = re.compile(r'(?<!\S)条号=(卷\d+/第\d+条)(?=\s|$)')


def clause_coverage(contract, terms):
    text = searchable(contract['body'])
    remainders = set(terms)
    confidence = 0
    for phrase in re.split(r'[。！；\n]+',text):
        hits = {word for word in remainders if word in phrase}
        if hits:
            confidence += len(hits) ** 2
            remainders.difference_update(hits)
    return confidence


def domain_lane(postings, intent, candidates):
    file_class = intent.facts.get('class')
    effective_use = intent.facts.get('purpose')
    paths = {searchable(name) for name in LOCATOR.findall(intent.original)}
    usable_sources = postings.eligible(intent.excluded) if paths else candidates
    citation_candidates = {}
    for reference in usable_sources:
        archive = postings.documents[reference]
        access = archive['fields']
        if access['class'] != file_class or effective_use not in access['purpose']:
            continue
        if intent.facts.get('copies') is True and not access['copy_issued']:
            continue
        citation_weight = clause_coverage(archive,intent.positive)
        if paths and searchable(access['locator']) in paths:
            citation_weight += 2
        if citation_weight > 0:
            citation_candidates[reference] = float(citation_weight)
    return citation_candidates
