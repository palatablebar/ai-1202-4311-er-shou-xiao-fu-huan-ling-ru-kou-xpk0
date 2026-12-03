from dataclasses import replace

from uniformswap.swap_launches.service import head
from uniformswap.household_lookup.service import prepare
from uniformswap.garment_lookup.service import retrieve
from uniformswap.household_buckets.service import decide
from uniformswap.handover_health.service import snapshot
from uniformswap.primitives import Problem, RequestFrame
from tests import Workspace
from tests.test_recall import make_row


class TestDecision(Workspace):
    def split_catalog(self, *, direct_weight=1000, fitting_weight=9000,
                      batch='split-feed', grades=('jr',)):
        rows = [
            make_row('pair-direct', arm='direct', weight=direct_weight, grades=grades),
            make_row('pair-fitting', arm='fitting', weight=fitting_weight, grades=grades),
        ]
        self.desk.stage({'batch': batch, 'rows': rows})
        self.desk.release({'batch': batch, 'expected': 0,
                           'aliases': self.case['aliases'], 'at': self.at})

    def lookup_decisions(self, request=None):
        body = request or {**self.case['normal'], 'request': 'split-query',
                           'query': '校服 换领'}
        with self.desk.store.transaction() as tx:
            edition = head(tx)
            live = snapshot(tx, edition, body['at'])
        frame = RequestFrame.read(body, self.reader)
        terms = prepare(frame, edition)
        supply = retrieve(terms, edition, frame, live)
        return decide(supply, live, frame, terms), supply
    def choose(self, *, facts=None, altered=None, at=None):
        with self.desk.store.transaction() as tx:
            edition=head(tx)
            live=snapshot(tx,edition,self.at if at is None else at)
        frame=RequestFrame.read({**self.case['normal'],'facts':facts or self.case['normal']['facts'],
                                'at':self.at if at is None else at},self.reader)
        terms=prepare(frame,edition)
        supply=retrieve(terms,edition,frame,live)
        if altered is not None:
            hits=[]
            for hit in supply.hits:
                row=hit.row
                if row['key']=='desk-a':
                    row={**row,'fields':{**row['fields'],**altered}}
                hits.append(replace(hit,row=row))
            supply=replace(supply,hits=tuple(hits))
        return decide(supply,live,frame,terms),supply

    def test_business_rules_select_expected_result(self):
        self.install_catalog()
        self.install_observations()
        choices, evidence=self.choose()
        self.assertGreater(len(evidence.hits),0)
        self.assertEqual(choices.allowed[0].reason,self.case['expect']['baseline'])
        self.assertTrue(choices.allowed[0].details)

    def test_experiment_pair_incomplete(self):
        self.install_catalog()
        self.install_observations()
        choices, _ = self.choose(facts={**self.case['normal']['facts'], **{'grade': 'sr'}})
        self.assertIn('EXPERIMENT_PAIR_INCOMPLETE',{entry.reason for entry in choices.withheld})

    def test_domain_signal_changes_fulfillment_or_visible_results(self):
        self.install_catalog()
        self.install_observations()
        before,_=self.choose()
        for event in self.case['after']:
            self.desk.update(event)
        after,_=self.choose(at=self.at+90)
        evidence = [(r.hit.row['key'],r.reason,r.details) for r in after.allowed]
        previous = [(r.hit.row['key'],r.reason,r.details) for r in before.allowed]
        self.assertNotEqual(evidence,previous)
        self.assertEqual(after.allowed[0].reason, 'HANDOVER_BREAKER_OPEN')

    def test_each_candidate_has_exactly_one_disposition(self):
        self.install_catalog()
        self.install_observations()
        choices, supply=self.choose()
        accepted=[entry.hit.row['key'] for entry in (*choices.allowed,*choices.withheld)]
        self.assertCountEqual(accepted,[hit.row['key'] for hit in supply.hits])
        self.assertTrue(all(hit.hit.edition==1 for hit in choices.allowed))

    def test_rejects_unknown_request_facts(self):
        self.install_catalog()
        with self.assertRaisesRegex(Problem,'UNKNOWN_QUERY_FACT'):
            self.choose(facts={**self.case['normal']['facts'],'undefined-runtime-fact':123})

    def test_empty_query_evidence_does_not_admit_out_of_domain_candidate(self):
        self.install_catalog()
        request={**self.case['normal'],'query':'zxqvvpermuted','request':'foreign-input'}
        result=self.desk.lookup(request,self.reader)
        self.assertEqual(result['rows'],[])
        self.assertEqual(result['metrics']['considered'],0)

    def test_reweighted_catalog_pauses_the_whole_split(self):
        # New edition changes the mix: 8000+1500 != 10000, neither arm may issue.
        self.split_catalog(direct_weight=8000, fitting_weight=1500, batch='reweighted')
        choices, supply = self.lookup_decisions()
        self.assertEqual(choices.allowed, ())
        reasons = {entry.reason for entry in choices.withheld}
        self.assertEqual(reasons, {'ALLOCATION_NOT_CONSERVED'})
        self.assertEqual(len(choices.withheld), len(supply.hits))
        result = self.desk.lookup({**self.case['normal'], 'request': 'paused',
                                   'query': '校服 换领'}, self.reader)
        self.assertEqual(result['status'], 'insufficient_evidence')
        self.assertEqual(result['filters'], {'ALLOCATION_NOT_CONSERVED': 2})

    def test_breaker_open_falls_back_to_same_group_direct_arm(self):
        self.split_catalog()
        for event in (
            {'event': 'view-1', 'kind': 'exposure', 'target': 'pair-fitting', 'revision': 1,
             'at': self.at - 30, 'data': {'arm': 'fitting', 'receipt': 'h-1', 'propensity': 0.9}},
            {'event': 'view-2', 'kind': 'exposure', 'target': 'pair-fitting', 'revision': 1,
             'at': self.at - 29, 'data': {'arm': 'fitting', 'receipt': 'h-2', 'propensity': 0.9}},
            {'event': 'out-1', 'kind': 'outcome', 'target': 'pair-fitting', 'revision': 1,
             'at': self.at - 20, 'data': {'receipt': 'h-1', 'success': False}},
            {'event': 'out-2', 'kind': 'outcome', 'target': 'pair-fitting', 'revision': 1,
             'at': self.at - 19, 'data': {'receipt': 'h-2', 'success': False}},
        ):
            self.desk.update(event)
        choices, _ = self.lookup_decisions()
        self.assertEqual(len(choices.allowed), 1)
        chosen = choices.allowed[0]
        self.assertEqual(chosen.reason, 'HANDOVER_BREAKER_OPEN')
        self.assertEqual(chosen.details['active_route'], 'direct')
        self.assertEqual(chosen.hit.row['key'], 'pair-direct')
        self.assertIn('HANDOVER_BREAKER_OPEN', {entry.reason for entry in choices.withheld})

    def test_completed_pair_still_issues_exactly_one_channel(self):
        # Fitting arm has no shared vocabulary and is filled by pair completion.
        self.split_catalog()
        choices, supply = self.lookup_decisions()
        recalled = {hit.row['key'] for hit in supply.hits}
        self.assertEqual(recalled, {'pair-direct', 'pair-fitting'})
        self.assertEqual(len(choices.allowed), 1)
        self.assertEqual(len(choices.withheld), 1)
        chosen = choices.allowed[0]
        self.assertIn(chosen.details['active_route'], ('direct', 'fitting'))

    def test_stratum_mismatch_leaves_split_incomplete(self):
        self.install_catalog()
        self.install_observations()
        choices, _ = self.choose(facts={**self.case['normal']['facts'], **{'grade': 'sr'}})
        reasons = {entry.reason for entry in choices.withheld}
        self.assertIn('EXPERIMENT_PAIR_INCOMPLETE', reasons)

    def test_other_campaign_hold_pauses_the_whole_split(self):
        self.split_catalog()
        body = {**self.case['normal'], 'request': 'other-campaign',
                'query': '校服 换领',
                'facts': {**self.case['normal']['facts'], 'prior_campaign': 'summer-drive'}}
        choices, supply = self.lookup_decisions(body)
        self.assertEqual(choices.allowed, ())
        self.assertEqual({entry.reason for entry in choices.withheld},
                         {'OTHER_CAMPAIGN_HOLD'})
        self.assertEqual(len(choices.withheld), len(supply.hits))
