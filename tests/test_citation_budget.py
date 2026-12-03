from copy import deepcopy

from voucherlines.custody_scope.scope_rules import SENTENCE, annotate, attach_adjacent_exceptions
from voucherlines.custody_scope.contracts import FilingDialogue
from voucherlines.quotation_sheet.present import apply_quote_budget
from voucherlines.primitives import Problem
from tests import Workspace


BODY = (
    '纸质付款凭证的报账联由档案室保存。'
    '调阅原件须出示经办授权和付款编号，可申请复印副本。'
    '但稽核留存联不得复制。'
)

COPY_RULE = {
    'audience': ['reader', 'reviewer'],
    'body': BODY,
    'closes': 1796205600,
    'fields': {
        'class': 'original',
        'copy_issued': True,
        'effective_at': 1796176300,
        'locator': '卷7/第4条',
        'purpose': ['audit', 'expense'],
        'retired_at': 1796181800,
    },
    'group': 'north',
    'key': 'copy-desk',
    'label': '复印许可条款',
    'market': 'finance',
    'opens': 1796173200,
    'revision': 1,
    'tags': ['纸质', '凭证', '调阅', '复印', '副本'],
}


class TestAdjacentException(Workspace):
    def test_sentence_offsets_map_back_to_source(self):
        # Every quoted span is a full sentence whose text equals the source slice.
        for match in SENTENCE.finditer(BODY):
            left, right = match.start(), match.end()
            self.assertEqual(match.group(), BODY[left:right])

    def test_copy_request_carries_the_adjacent_exception(self):
        # The permission sentence may never be delivered without its neighbour.
        anchors = tuple(annotate(BODY, ('复印', '副本'), 4))
        self.assertEqual(len(anchors), 1)
        paired = attach_adjacent_exceptions(BODY, anchors, True)
        roles = [passage.get('role', 'anchor') for passage in paired]
        self.assertEqual(roles, ['anchor', 'adjacent_exception'])
        exception = next(passage for passage in paired if passage.get('role') == 'adjacent_exception')
        # The exception is quoted verbatim and aligned to its original offsets.
        self.assertEqual(BODY[exception['start']:exception['end']], exception['text'])
        self.assertIn('不得复制', exception['text'])
        # It is paired to the immediately preceding permission anchor.
        anchor = next(passage for passage in paired if passage.get('role') != 'adjacent_exception')
        self.assertEqual(exception['paired_with'], anchor['start'])

    def test_non_copy_request_does_not_attach_exception(self):
        anchors = tuple(annotate(BODY, ('调阅',), 4))
        plain = attach_adjacent_exceptions(BODY, anchors, False)
        self.assertTrue(plain)
        self.assertTrue(all(passage.get('role') != 'adjacent_exception' for passage in plain))

    def test_exception_never_duplicates_an_existing_anchor(self):
        anchors = tuple(annotate(BODY, ('不得复制', '副本'), 4))
        paired = attach_adjacent_exceptions(BODY, anchors, True)
        offsets = [(passage['start'], passage['end']) for passage in paired]
        self.assertEqual(len(offsets), len(set(offsets)))

    def test_end_to_end_copy_answer_includes_exception(self):
        feed = {'batch': 'copy-shipment', 'rows': [deepcopy(COPY_RULE)]}
        self.desk.stage(feed)
        self.desk.release({'batch': feed['batch'], 'expected': 0,
                           'aliases': self.case['aliases'], 'at': self.at})
        question = {
            'at': self.at,
            'request': 'copy-with-exception',
            'query': '问 复印 副本',
            'facts': {'class': 'original', 'purpose': 'expense',
                      'max_clauses': 4, 'copies': True},
            'limit': 6,
        }
        answer = self.desk.lookup(question, self.reader)
        texts = [quote['text'] for row in answer['rows'] for quote in row['details']['citations']]
        self.assertTrue(any('不得复制' in text for text in texts))
        # Every returned citation aligns byte-for-byte with its source.
        for row in answer['rows']:
            for quote in row['details']['citations']:
                self.assertEqual(BODY[quote['start']:quote['end']], quote['text'])
        # The exception travels as a pair with the permission anchor.
        citations = answer['rows'][0]['details']['citations']
        self.assertIn('adjacent_exception', [quote.get('role') for quote in citations])


class TestQuoteBudget(Workspace):
    def _rows(self):
        citations = [
            {'start': 0, 'end': 17, 'text': '纸质付款凭证的报账联由档案室保存。', 'terms': ['纸质'],
             'document': 'copy-desk', 'locator': '卷7/第4条', 'revision': 1},
            {'start': 17, 'end': 42, 'text': '调阅原件须出示经办授权和付款编号，可申请复印副本。', 'terms': ['副本'],
             'document': 'copy-desk', 'locator': '卷7/第4条', 'revision': 1},
            {'start': 42, 'end': 53, 'text': '但稽核留存联不得复制。', 'terms': [],
             'role': 'adjacent_exception', 'paired_with': 17,
             'document': 'copy-desk', 'locator': '卷7/第4条', 'revision': 1},
        ]
        return [{'key': 'copy-desk', 'revision': 1, 'group': 'north',
                 'details': {'citations': citations, 'valid_until': 1796181800},
                 'matched': ['纸质', '副本']}], citations

    def test_no_budget_keeps_every_sentence(self):
        rows, citations = self._rows()
        kept, stats = apply_quote_budget(rows, None)
        self.assertEqual(len(kept[0]['details']['citations']), len(citations))
        self.assertIsNone(stats['quote_budget'])
        self.assertEqual(stats['sentences_omitted_for_budget'], 0)

    def test_over_budget_drops_whole_sentences_never_truncates(self):
        rows, citations = self._rows()
        full_cost = sum(len(passage['text']) for passage in citations)
        kept, stats = apply_quote_budget(rows, full_cost - 1)
        remaining = kept[0]['details']['citations']
        # The exception travels with its anchor: the paired group is dropped whole.
        starts = {passage['start'] for passage in remaining}
        self.assertNotIn(17, starts)
        self.assertNotIn(42, starts)
        # Nothing is cut mid-sentence; every kept quote is an intact source span.
        for passage in remaining:
            self.assertEqual(passage['text'], BODY[passage['start']:passage['end']])
        self.assertEqual(stats['sentences_omitted_for_budget'], 2)
        self.assertLessEqual(stats['budgeted_characters'], full_cost - 1)

    def test_budget_never_splits_a_permission_exception_pair(self):
        rows, citations = self._rows()
        # A budget that fits the anchor alone must still reject it while its
        # paired exception cannot fit, rather than shipping the anchor by itself.
        anchor_cost = len(citations[1]['text'])
        kept, stats = apply_quote_budget(rows, anchor_cost)
        self.assertEqual(kept[0]['details']['citations'], [citations[0]])
        self.assertEqual(stats['sentences_omitted_for_budget'], 2)

    def test_budget_fact_is_validated(self):
        with self.assertRaisesRegex(Problem, 'INTEGER_OUT_OF_RANGE'):
            FilingDialogue.read({'class': 'original', 'purpose': 'expense',
                                 'max_clauses': 2, 'copies': True, 'quote_budget': 0})
        parsed = FilingDialogue.read({'class': 'original', 'purpose': 'expense',
                                      'max_clauses': 2, 'copies': True})
        self.assertIsNone(parsed.quote_budget)

    def test_end_to_end_budget_omits_whole_sentences(self):
        feed = {'batch': 'budget-shipment', 'rows': [deepcopy(COPY_RULE)]}
        self.desk.stage(feed)
        self.desk.release({'batch': feed['batch'], 'expected': 0,
                           'aliases': self.case['aliases'], 'at': self.at})
        # 17 fits the first standalone sentence; the 25+11 anchor/exception pair
        # cannot fit and is dropped as a whole.
        question = {
            'at': self.at,
            'request': 'tight-budget',
            'query': '问 复印 副本 调阅 纸质',
            'facts': {'class': 'original', 'purpose': 'expense',
                      'max_clauses': 4, 'copies': True, 'quote_budget': 17},
            'limit': 6,
        }
        answer = self.desk.lookup(question, self.reader)
        self.assertEqual(answer['metrics']['quote_budget'], 17)
        citations = answer['rows'][0]['details']['citations']
        for quote in citations:
            self.assertEqual(BODY[quote['start']:quote['end']], quote['text'])
        self.assertEqual([quote['start'] for quote in citations], [0])
        self.assertEqual(answer['metrics']['sentences_omitted_for_budget'], 2)
        self.assertEqual(answer['metrics']['budgeted_characters'], 17)

    def test_unknown_budget_fact_is_rejected(self):
        question = {
            'at': self.at,
            'request': 'bad-fact',
            'query': '问 复印',
            'facts': {'class': 'original', 'purpose': 'expense',
                      'max_clauses': 2, 'copies': True, 'unlisted': 1},
            'limit': 6,
        }
        with self.assertRaisesRegex(Problem, 'UNKNOWN_QUERY_FACT'):
            self.desk.lookup(question, self.reader)

    def test_budget_walks_multiple_volumes_and_can_empty_the_sheet(self):
        # When space is tight the clerk pulls from several volumes, but the
        # whole-sheet budget drops later whole groups and never truncates.
        first, citations = self._rows()
        second_citations = [
            {'start': 0, 'end': 10, 'text': '另卷规定调阅须登记。', 'terms': ['调阅'],
             'document': 'other-desk', 'locator': '卷8/第2条', 'revision': 1},
        ]
        second = [{'key': 'other-desk', 'revision': 1, 'group': 'south',
                   'details': {'citations': second_citations, 'valid_until': 1796181800},
                   'matched': ['调阅']}]
        rows = first + second
        full_cost = sum(len(p['text']) for r in rows for p in r['details']['citations'])
        kept, stats = apply_quote_budget(rows, full_cost)
        self.assertEqual(len(kept), 2)
        self.assertEqual(stats['budgeted_characters'], full_cost)
        # A budget that fits nothing drops every document and yields empty rows.
        empty, empty_stats = apply_quote_budget(rows, 1)
        self.assertEqual(empty, [])
        self.assertEqual(empty_stats['documents_omitted_for_budget'], 2)
        self.assertEqual(empty_stats['budgeted_characters'], 0)
