from ..primitives import Problem
import re

from .contracts import allow, refuse


SENTENCE = re.compile(r'[^。！？；\n]+[。！？；]?')
EXCEPTION = re.compile(r'不得|不准|除外|例外|但书|禁止|不适用|另有规定')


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


def _sentence_spans(body):
    spans = []
    for sentence in SENTENCE.finditer(body):
        line = sentence.group()
        left = sentence.start() + len(line) - len(line.lstrip())
        right = sentence.end() - (len(line) - len(line.rstrip()))
        if right > left:
            spans.append((left, right))
    return spans


def attach_adjacent_exceptions(body, anchors, copies_requested):
    """A copy permission only stays correct with its neighbouring restriction.

    When the clerk asks whether copies may be issued, each cited permission
    sentence is delivered together with the adjacent exception sentence as one
    indivisible unit. The exception is dropped as a whole only when the sheet
    budget cannot fit it; a permission sentence is never quoted on its own while
    its exception is silently omitted.
    """
    if not copies_requested or not anchors:
        return anchors
    chosen = {(item['start'], item['end']) for item in anchors}
    spans = _sentence_spans(body)
    additions = []
    for item in anchors:
        position = next((index for index, span in enumerate(spans) if span == (item['start'], item['end'])), None)
        if position is None:
            continue
        for neighbour in (position - 1, position + 1):
            if not 0 <= neighbour < len(spans):
                continue
            left, right = spans[neighbour]
            text = body[left:right]
            if (left, right) in chosen or not EXCEPTION.search(text):
                continue
            chosen.add((left, right))
            additions.append({'start': left, 'end': right, 'text': text,
                              'terms': [], 'role': 'adjacent_exception',
                              'paired_with': item['start']})
    return sorted((anchors + tuple(additions)), key=lambda passage: passage['start'])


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
        anchors = attach_adjacent_exceptions(document['body'], tuple(anchors), request.copies)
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
