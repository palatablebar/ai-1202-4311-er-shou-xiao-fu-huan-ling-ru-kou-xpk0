from dataclasses import replace

from uniformswap.swap_launches.service import head
from uniformswap.household_lookup.service import prepare
from uniformswap.garment_lookup.postings import rank_fuse
from uniformswap.garment_lookup.pairing import complete_pairs
from uniformswap.garment_lookup.contracts import Hit
from uniformswap.garment_lookup.service import retrieve
from uniformswap.handover_health.contracts import LiveView, Signal
from uniformswap.primitives import Problem, RequestFrame
from tests import Workspace


def make_row(key, *, arm, campaign='exchange', allocation='counter', grades=('jr',),
             weight=5000, label='校服 换领 窗口', tags=('校服', '换领')):
    return {
        'key': key, 'revision': 1, 'label': label,
        'body': '在籍家庭校服换领窗口说明。', 'market': 'school', 'group': 'north',
        'opens': 1796173200, 'closes': 1796205600, 'audience': ['reader', 'reviewer'],
        'tags': list(tags),
        'fields': {'allocation': allocation, 'arm': arm, 'campaign': campaign,
                   'fail_limit': 0.5, 'grades': list(grades), 'min_events': 2,
                   'weight': weight},
    }


def make_hit(row, score, routes=('lexical',), edition=1):
    return Hit(row=row, score=score, routes=routes, overlap=(), edition=edition)


class TestRecall(Workspace):
    def search(self, *, state=None, at=None, query=None):
        with self.desk.store.transaction() as tx:
            current = head(tx)
        request = {**self.case['normal'],'at':self.at if at is None else at}
        if query is not None:
            request['query'] = query
        frame = RequestFrame.read(request,self.reader)
        terms = prepare(frame,current)
        health = LiveView(current.number,1,state or {})
        return retrieve(terms,current,frame,health)

    def test_rank_fusion_is_invariant_under_channel_scaling(self):
        # TRAP-50: unrelated scales must not swamp the other retrieval path.
        raw = {'lex':{'first':2,'second':1},'metadata':{'second':500,'first':2}}
        expected = rank_fuse(raw,20)
        scaled = {**raw,'metadata':{'second':500_000_000,'first':2_000_000}}
        self.assertEqual(rank_fuse(scaled,20),expected)
        self.assertAlmostEqual(expected['first'][0],1/29+1/30)
        self.assertEqual(expected['first'][1],('lex','metadata'))

    def test_all_masked_returns_empty(self):
        # TRAP-35: an empty authorized set cannot cause an invalid score or ranking.
        self.install_catalog()
        live={row['key']:Signal(blocked=True) for row in self.case['feed']['rows']}
        results = self.search(state=live)
        self.assertEqual(results.hits,())
        self.assertEqual(results.pool_size,0)
        self.assertEqual(sum(results.route_counts.values()),0)

    def test_protected_documents_absent_from_retrieval(self):
        self.install_catalog()
        candidates=self.search().hits
        self.assertIn('desk-a',{hit.row['key'] for hit in candidates})
        self.assertTrue(all(hit.row['key']!='restricted-proof' for hit in candidates))
        self.assertTrue(all(hit.edition==1 for hit in candidates))

    def test_expiry_is_half_open(self):
        # TRAP-23: the end boundary belongs to the following interval.
        self.install_catalog()
        row=self.case['feed']['rows'][0]
        self.assertIn('desk-a',{hit.row['key'] for hit in self.search(at=row['closes']-1).hits})
        self.assertNotIn('desk-a',{hit.row['key'] for hit in self.search(at=row['closes']).hits})

    def test_exclusion_applies_to_every_channel(self):
        self.install_catalog()
        term=self.case['feed']['rows'][0]['tags'][0]
        result=self.search(query=self.case['normal']['query']+' -'+term)
        self.assertEqual(result.hits,())

    def test_retrieval_is_version_bound(self):
        self.install_catalog()
        with self.desk.store.transaction() as tx:
            catalog=head(tx)
        frame=RequestFrame.read(self.case['normal'],self.reader)
        terms=replace(prepare(frame,catalog),stamp='outdated')
        with self.assertRaisesRegex(Problem,'RETRIEVAL_VERSION_CHANGED'):
            retrieve(terms,catalog,frame,LiveView(catalog.number,0,{}))

    def test_one_sided_recall_is_completed_from_current_catalog(self):
        # Only one arm carries text evidence: the partner arm is filled from
        # the same edition catalog under the same campaign and shunt group.
        direct = make_row('route-direct', arm='direct', weight=1000)
        fitting = make_row('route-fitting', arm='fitting', weight=9000)
        visible = {direct['key']: direct, fitting['key']: fitting}
        facts = {'grade': 'jr', 'mutual_group': 'counter'}
        finished, filled, trace = complete_pairs((make_hit(fitting, 0.3),), visible, facts, 1)
        keys = [hit.row['key'] for hit in finished]
        self.assertEqual(set(keys), {'route-direct', 'route-fitting'})
        self.assertEqual(filled, 1)
        partner = next(hit for hit in finished if hit.row['key'] == 'route-direct')
        self.assertEqual(partner.routes, ('pair',))
        self.assertEqual(partner.score, 0.0)
        self.assertTrue(trace[0]['complete'])
        self.assertEqual(trace[0]['filled_arms'], ('direct',))

    def test_completion_respects_household_grade_and_shunt_group(self):
        # The catalog partner only counts when this household can actually use it.
        direct = make_row('route-direct', arm='direct', weight=1000, grades=('sr',))
        fitting = make_row('route-fitting', arm='fitting', weight=9000)
        other = make_row('other-direct', arm='direct', weight=1000, allocation='east-gate')
        visible = {row['key']: row for row in (direct, fitting, other)}
        facts = {'grade': 'jr', 'mutual_group': 'counter'}
        finished, filled, trace = complete_pairs((make_hit(fitting, 0.3),), visible, facts, 1)
        self.assertEqual(filled, 0)
        self.assertFalse(trace[0]['complete'])
        self.assertNotIn('other-direct', [hit.row['key'] for hit in finished])

    def test_group_ranking_uses_combined_pair_evidence(self):
        # A strong single arm cannot drag its whole split ahead of a better pair.
        weak_direct = make_row('weak-direct', arm='direct', weight=5000)
        weak_fitting = make_row('weak-fitting', arm='fitting', weight=5000)
        loud_direct = make_row('loud-direct', arm='direct', weight=5000,
                               campaign='exchange-loud')
        loud_fitting = make_row('loud-fitting', arm='fitting', weight=5000,
                                campaign='exchange-loud')
        visible = {row['key']: row for row in (weak_direct, weak_fitting,
                                               loud_direct, loud_fitting)}
        facts = {'grade': 'jr', 'mutual_group': 'counter'}
        hits = (
            make_hit(loud_direct, 0.9), make_hit(loud_fitting, 0.02),
            make_hit(weak_direct, 0.5), make_hit(weak_fitting, 0.55),
        )
        finished, _, trace = complete_pairs(hits, visible, facts, 1)
        self.assertEqual([entry['campaign'] for entry in trace],
                         ['exchange', 'exchange-loud'])
        # Within a group the stronger arm still sorts first.
        self.assertEqual([hit.row['key'] for hit in finished[:2]],
                         ['weak-fitting', 'weak-direct'])

    def test_group_without_text_evidence_is_never_invented(self):
        direct = make_row('route-direct', arm='direct')
        fitting = make_row('route-fitting', arm='fitting')
        visible = {direct['key']: direct, fitting['key']: fitting}
        facts = {'grade': 'jr', 'mutual_group': 'counter'}
        finished, filled, trace = complete_pairs((), visible, facts, 1)
        self.assertEqual(finished, ())
        self.assertEqual(filled, 0)
        self.assertEqual(trace, ())

    def test_end_to_end_single_arm_query_still_returns_one_channel(self):
        # The fitting record shares no query vocabulary; recall only finds the
        # direct arm, and pair completion makes the family's one channel issuable.
        rows = [
            make_row('pair-direct', arm='direct', weight=1000,
                     label='校服 换领 直领 窗口', tags=('校服', '换领'),
                     ),
            make_row('pair-fitting', arm='fitting', weight=9000,
                     label='量身 预约 登记', tags=('量体', '预约')),
        ]
        rows[1]['body'] = '衣长胸围登记后另行留言确认领取时段。'
        self.desk.stage({'batch': 'split-feed', 'rows': rows})
        self.desk.release({'batch': 'split-feed', 'expected': 0,
                           'aliases': self.case['aliases'], 'at': self.at})
        request = {**self.case['normal'], 'request': 'one-arm',
                   'query': '校服 换领'}
        result = self.desk.lookup(request, self.reader)
        self.assertEqual(result['status'], 'matched')
        self.assertEqual(len(result['rows']), 1)
        self.assertEqual(result['retrieval_paths']['pair'], 1)
        hits = self.search(query='校服 换领').hits
        keys = {hit.row['key'] for hit in hits}
        self.assertEqual(keys, {'pair-direct', 'pair-fitting'})
        partner = next(hit for hit in hits if hit.row['key'] == 'pair-fitting')
        self.assertEqual(partner.routes, ('pair',))
        self.assertEqual(partner.score, 0.0)
