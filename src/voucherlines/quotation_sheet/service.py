from collections import Counter

from .present import render
from ..primitives import Problem, decode, fingerprint, stable


def stored(connection, owner, request):
    item = connection.execute('SELECT * FROM served_requests WHERE owner=? AND request_id=?', (owner,request)).fetchone()
    if item is None:
        return None
    return {'edition':item['edition'],'signal_head':item['signal_head'],
            'question':item['question'],'input_stamp':item['input_stamp'],'result':decode(item['response'])}


def guard(connection, owner, request, message):
    key = fingerprint(message)
    old = stored(connection, owner, request)
    if old and old['input_stamp'] != key:
        raise Problem('REQUEST_ID_CONFLICT','request',409)
    return old,key


def issue(connection, original, owner, stamp, frame, terms, retrieval, policy):
    receipt = render(frame,terms,retrieval,policy)
    response = receipt.summary()
    payload = stable(response)
    if original and payload == stable(original['result']):
        return response
    connection.execute('''INSERT INTO served_requests VALUES (?,?,?,?,?,?,?)
                       ON CONFLICT(owner, request_id) DO UPDATE SET edition=excluded.edition,
                       signal_head=excluded.signal_head, question=excluded.question,response=excluded.response''',
                       (owner,frame.request,stamp,receipt.edition,receipt.signal_head,terms.original,payload))
    return response


def previous(connection, actor, follows):
    if follows is None:
        return None
    line = stored(connection, actor, follows)
    if line is None:
        return None
    return {'edition':line['edition'],'question':line['question']}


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
            'reason_totals':dict(reasons),'custody_quotes':inspect_custody_receipts(receipts)}


def inspect_custody_receipts(receipts):
    sources, permission_signals = {}, set()
    missing = 0
    for answer in receipts:
        if not answer['rows']:
            missing += 1
        for document in answer['rows']:
            details = document['details']
            for citation in details['citations']:
                # Record locators and spans, without keeping text in the operations report.
                source = citation['document'], citation['revision']
                ledger = sources.setdefault(source, {'locators': set(), 'characters': 0, 'citations': 0})
                ledger['locators'].add(citation['locator'])
                ledger['characters'] += citation['end']-citation['start']
                ledger['citations'] += 1
        if not answer['rows'] and answer['query']['follows_context']:
            permission_signals.add(answer['edition'])
    trail = [{'document': document, 'revision': revision, **values, 'locators': sorted(values['locators'])}
             for (document,revision), values in sorted(sources.items())]
    return {'citation_provenance': trail, 'no_citation_answers': missing,
            'versions_with_empty_followup': sorted(permission_signals), 'review_deadlines': expiring_custody(receipts)}


def expiring_custody(locators):
    reminders = {}
    for receipt in locators:
        for archive in receipt['rows']:
            rule = archive['details']
            for clause in rule['citations']:
                previous = reminders.get(clause['locator'])
                candidate = (rule['valid_until'],clause['revision'],clause['document'])
                if previous is None or candidate < previous:
                    reminders[clause['locator']] = candidate
    return [{'locator':locator,'expires_at':advice[0],'revision':advice[1],'source':advice[2]}
            for locator,advice in sorted(reminders.items(),key=lambda entry:(entry[1][0],entry[0]))]
