from collections import Counter
from itertools import islice


def project_rows(source, cap):
    for place, decision in enumerate(islice(source,cap),1):
        context, material = decision.hit, decision.hit.row
        yield dict(group=material['group'],key=material['key'],revision=material['revision'],label=material['label'],
                   rank=place,score=round(decision.value,6),reason=decision.reason,details={**decision.details},
                   until=material['closes'],sources=list(context.routes),matched=list(context.overlap))


def _citation_groups(citations):
    """Group a permission anchor with the exception sentences paired to it.

    An anchor and every adjacent exception citing ``paired_with`` are kept as
    one indivisible unit. A sentence is never cut in half: the budget can only
    drop a whole group, and a permission anchor is never kept while its paired
    exception is removed.
    """
    anchor_index = {passage['start']: index for index, passage in enumerate(citations)
                    if passage.get('role') != 'adjacent_exception'}
    groups, owner = [], {}
    for index, passage in enumerate(citations):
        anchor = passage.get('paired_with', passage['start'])
        if anchor not in anchor_index:
            anchor = passage['start']
        if anchor not in owner:
            owner[anchor] = len(groups)
            groups.append([])
        groups[owner[anchor]].append(index)
    return groups


def apply_quote_budget(rows, budget):
    """Enforce a whole-sheet character budget at whole-sentence granularity.

    Rows and citation groups are processed in their ranked order. The first
    group that would exceed the remaining budget, and every later group, are
    dropped whole. Sentence text and offsets stay byte-for-byte identical to the
    source so quotations remain aligned; no sentence is ever truncated.
    """
    if not budget:
        return rows, {'quote_budget': None, 'budgeted_characters': sum(
            len(passage['text']) for row in rows for passage in row['details'].get('citations', ())),
            'sentences_omitted_for_budget': 0, 'documents_omitted_for_budget': 0}
    remaining = budget
    kept_rows, dropped_sentences, dropped_documents = [], 0, 0
    for row in rows:
        citations = row['details'].get('citations', ())
        kept = [False] * len(citations)
        for group in _citation_groups(citations):
            cost = sum(len(citations[index]['text']) for index in group)
            if cost > remaining:
                dropped_sentences += len(group)
                continue
            for index in group:
                kept[index] = True
            remaining -= cost
        if any(kept):
            trimmed = dict(row)
            trimmed['details'] = {**row['details'],
                                  'citations': [passage for passage, take in zip(citations, kept) if take]}
            kept_rows.append(trimmed)
        elif citations:
            dropped_documents += 1
    stats = {'quote_budget': budget, 'budgeted_characters': budget - remaining,
             'sentences_omitted_for_budget': dropped_sentences,
             'documents_omitted_for_budget': dropped_documents}
    return kept_rows, stats


def compile_result(frame, query, retrieved, decided):
    count = Counter(entry.eligible for entry in (*decided.allowed,*decided.withheld))
    if sum(count.values()) != len(retrieved.hits):
        raise RuntimeError('unaccounted result in ranking projection')
    projected = list(project_rows(decided.allowed,frame.size))
    projected, budget_stats = apply_quote_budget(projected, decided.quote_budget)
    rendered = projected
    contribution = Counter(term for record in rendered for term in record['matched'])
    attribution = Counter(discard.reason for discard in decided.withheld)
    rates = {term: int(contribution[term]>0) for term in query.positive}
    output = dict(rendered=len(rendered),indexed=retrieved.pool_size,considered=len(retrieved.hits),
                  eligible=count[True],withheld=count[False],query_coverage=sum(rates.values())/max(1,len(rates)),
                  **budget_stats)
    return rendered,attribution,output


from collections import Counter
from dataclasses import asdict

from .contracts import Receipt
from ..primitives import Problem


def render(frame, terms, retrieval, policy):
    if terms.edition != policy.edition or retrieval.edition != terms.edition:
        raise Problem('RECEIPT_VERSION_MISMATCH', status=409)
    entries, reasons, metrics = compile_result(frame, terms, retrieval, policy)
    receipt = {'status':'matched' if entries else 'insufficient_evidence', 'operation':'ask-voucher',
               'rows':entries, 'metrics':metrics, 'filters':dict(sorted(reasons.items())),
               'query':{'effective':terms.changed,'follows_context':terms.carried,
                        'changes':[asdict(span) for span in terms.rewrites]},
               'business_checks':policy.review,'retrieval_paths':retrieval.route_counts, 'versions':{'terms':terms.edition,'index':retrieval.edition,
                   'policy':policy.edition,'receipt':policy.edition},
               'business_result':operational_view(entries,reasons,terms), 'custody_quotes': custody_quotes(entries,metrics)}
    return Receipt(policy.edition, terms.stamp, policy.signal_head, frame.request, receipt)


def operational_view(rows, suppressed, query):
    citations, revisions = [], {}
    for doc in rows:
        revisions[doc['key']] = doc['revision']
        for passage in doc['details'].get('citations',()):
            citations.append(passage)
    return {'answer': '\n'.join(quote['text'] for quote in citations) or None,
            'citations':citations,'cited_revisions':revisions,'has_evidence':bool(citations)}


def custody_quotes(rows, stat):
    issued = tuple(row for row in rows if row['revision'] > 0)
    earliest_rule_expiry = min((line['details']['valid_until'] for line in issued if line['details'].get('valid_until') is not None),default=None)
    scoped = {}
    for delivered in issued:
        bucket = delivered['group']
        row = {'record':delivered['key'], 'revision':delivered['revision'], 'reason':delivered['reason']}
        scoped.setdefault(bucket,[]).append(row)
    spans = [clause for item in issued for clause in item['details'].get('citations',())]
    markers = {clause['locator'] for clause in spans}
    return {'distinct_cited_locators':len(markers), 'quoted_characters':sum(len(item['text']) for item in spans),
            'earliest_rule_expiry':earliest_rule_expiry,'issued_by_group':scoped,
            'omitted_candidates':stat['eligible']-stat['rendered'],
            'quote_budget': stat.get('quote_budget'),
            'sentences_omitted_for_budget': stat.get('sentences_omitted_for_budget', 0),
            'documents_omitted_for_budget': stat.get('documents_omitted_for_budget', 0)}
