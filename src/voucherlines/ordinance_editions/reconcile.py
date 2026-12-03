from collections import defaultdict
from ..primitives import Problem


def pending_changes(previous, shipment):
    for edit in shipment:
        identity = edit['key']
        known = previous.rows.get(identity)
        cancelled = previous.tombstones.get(identity,0)
        head_revision = max(cancelled,known['revision'] if known else 0)
        if edit['revision'] < head_revision:
            raise Problem('STALE_SOURCE_REVISION',identity,409)
        if edit['revision'] == head_revision:
            if edit == known or (edit['withdraw'] and edit['revision'] == cancelled):
                yield identity,None
            else:
                raise Problem('EDITION_RECORD_CONFLICT',identity,409)
        else:
            yield identity,edit


def apply_changes(previous, incoming):
    verified = dict(pending_changes(previous,incoming))
    active = {name:item for name,item in previous.rows.items() if verified.get(name) is None}
    tombstones = dict(previous.tombstones)
    audience = {ref:roles for ref,roles in previous.scoped.items() if verified.get(ref) is None}
    new = []
    for identifier, patch in verified.items():
        if not patch:
            continue
        new.append(identifier)
        if patch['withdraw']:
            tombstones[identifier] = patch['revision']
        else:
            active[identifier] = patch
            audience[identifier] = patch['audience']
    return active,tombstones,audience,sorted(new),sorted(verified.keys()-set(new))


def recover_rows(active, archive):
    withdrawn = active.tombstones
    saved = {name:record for name,record in archive.rows.items() if record['revision'] > withdrawn.get(name,0)}
    for ref in saved.keys() & active.scoped.keys():
        before = saved[ref]['audience']
        after = active.scoped[ref]
        if 'all' in before:
            saved[ref] = {**saved[ref],'audience':sorted(after)}
        elif 'all' not in after:
            saved[ref] = {**saved[ref],'audience':sorted(role for role in before if role in after)}
    return saved,dict(withdrawn),dict(active.scoped)


def effective_clause(record):
    eligibility = record['fields']
    return max(record['opens'], eligibility['effective_at']), min(record['closes'], eligibility['retired_at'])


def summarize_change(before, after):
    accession = defaultdict(list)
    missing, narrower = [], []
    for clause_id, clause in sorted(after.items()):
        rule = clause['fields']
        governing = effective_clause(clause)
        if governing[0] >= governing[1]:
            missing.append(clause_id)
            continue
        for use in rule['purpose']:
            accession[rule['class'], use].append({'clause': clause_id, 'locator': rule['locator'], 'expires_at': governing[1],
                                                  'copies_issuable': rule['copy_issued']})
        earlier = before.get(clause_id)
        if earlier:
            revoked = set(earlier['fields']['purpose'])-set(rule['purpose'])
            earlier_range = effective_clause(earlier)
            if revoked or earlier['fields']['copy_issued'] and not rule['copy_issued'] or governing[1] < earlier_range[1]:
                narrower.append({'clause': clause_id, 'removed_purposes': sorted(revoked),
                                 'earliest_end': governing[1], 'copies_issuable': rule['copy_issued']})
    inventory = [{'class': classification, 'purpose': use, 'authorized_locators': entries}
                 for (classification,use), entries in sorted(accession.items())]
    return {'custody_register': inventory, 'restricted_clauses': narrower, 'no_effective_term': missing}
