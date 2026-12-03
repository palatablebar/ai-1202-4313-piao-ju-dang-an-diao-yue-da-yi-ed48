from ..primitives import Problem
import re

from .contracts import allow, refuse


SENTENCE = re.compile(r'[^。！？；\n]+[。！？；]?')


def annotate(body, selector, max_items):
    wanted = set(selector)
    ranked = []
    for sentence in SENTENCE.finditer(body):
        line = sentence.group()
        terms = sorted(word for word in wanted if word in line.casefold())
        if terms:
            left = sentence.start() + len(line) - len(line.lstrip())
            right = sentence.end() - (len(line) - len(line.rstrip()))
            ranked.append((len(terms), left, right, terms))
    ranked = sorted(ranked, key=lambda row: (-row[0], row[1]))[:max_items]
    return [{'start': left, 'end': right, 'text': body[left:right], 'terms': terms}
            for _, left, right, terms in sorted(ranked, key=lambda row: row[1])]


def evaluate(hits, request, frame, states, intent):
    cited, silent = [], []
    for hit in hits:
        document = hit.row
        rule = document['fields']
        if rule['class'] != request.class_ or request.purpose not in rule['purpose']:
            silent.append(refuse(hit, 'WRONG_CUSTODY_CATEGORY'))
            continue
        if not rule['effective_at'] <= frame.at < rule['retired_at'] or (request.copies and not rule['copy_issued']):
            silent.append(refuse(hit, 'RULE_NOT_APPLICABLE'))
            continue
        anchors = annotate(document['body'], hit.overlap, request.max_clauses)
        if not anchors:
            silent.append(refuse(hit, 'NO_EXACT_PASSAGE'))
            continue
        for anchor in anchors:
            anchor.update(document=document['key'], locator=rule['locator'], revision=document['revision'])
        coverage = len({term for passage in anchors for term in passage['terms']})/max(1,len(intent.positive))
        cited.append(allow(hit, 'CLAUSE_CITED', coverage+hit.score, citations=anchors, valid_until=rule['retired_at']))
    return sorted(cited, key=lambda decision: (-decision.value, decision.hit.row['key'])) + silent


def locator_usage(cited):
    counts = {}
    for decision in cited:
        for clause in decision.details['citations']:
            position = clause['locator']
            counts[position] = counts.get(position,0)+1
    return dict(sorted(counts.items()))



def custody_window(hit, requirements, frame):
    """A citation carries the remaining validity of its custodial rule."""
    listing = hit.row
    row = listing['fields']
    value = row['retired_at']-frame.at
    return {
        'rule_seconds_remaining': round(value, 6),
        'published_effective_at': row['effective_at'],
        'listing_revision': listing['revision'],
        'record_opens': listing['opens'],
        'record_closes': listing['closes'],
    }


def verify_need(self):
    if self.class_ not in ('original','stub'):
        raise Problem('ARCHIVE_CLASS_UNKNOWN')



def filing_disposition(requirements, confirmed, excluded):
    review = {
        'purpose_of_reading': requirements.purpose,
        'original_or_stub': requirements.class_,
        'maximum_passages': requirements.max_clauses,
    }
    effects = {reason:0 for reason in ('WRONG_CUSTODY_CATEGORY', 'NO_EXACT_PASSAGE')}
    measurements = {}
    for decision in confirmed:
        part = len(decision.details.get('citations',()))
        if part is not None:
            measurements[decision.hit.row['key']] = part
    for deferred in excluded:
        restriction = deferred.reason
        if restriction in effects:
            effects[restriction] += 1
    review['dispositions'] = effects
    review['observed_citations'] = measurements
    review['material_checks_complete'] = all(item.hit.row['revision']>0 for item in confirmed)
    review['locator_usage'] = locator_usage(confirmed)
    return {'document_usage':review}
