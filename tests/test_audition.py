from tests.support import GuideTest


class AuditionTests(GuideTest):
    def _prepare_head(self):
        self.open_alpha()
        self.digit('d1', '1', 1)
        self.digit('d2', '2', 2)
        self.reports('d1', 'd2')
        self.switch_beta()

    def _open(self, request='trial', selection='selection:d2', code='1', status=200):
        return self.guide.post('/selection', 'audition-open', status, call_id=self.call_id,
                               request_id=request, selection_id=selection, intro_code=code)

    def _sheet(self, audition_id, status=200):
        return self.guide.get('/selection', 'audition', status, call_id=self.call_id,
                              audition_id=audition_id)

    def _intro(self, request, audition_id, status=200):
        return self.guide.post('/selection', 'audition-intro', status, call_id=self.call_id,
                               request_id=request, audition_id=audition_id)

    def _confirm(self, request, audition_id, intro_id, status=200):
        return self.guide.post('/selection', 'audition-confirm', status, call_id=self.call_id,
                               request_id=request, audition_id=audition_id, intro_id=intro_id)

    def _abandon(self, request, audition_id, intro_id, status=200):
        return self.guide.post('/selection', 'audition-abandon', status, call_id=self.call_id,
                               request_id=request, audition_id=audition_id, intro_id=intro_id)

    def test_open_sheet_and_query_makes_no_sound(self):
        self._prepare_head()
        opened = self._open()
        self.assertEqual(opened['selection_id'], 'selection:d2')
        self.assertEqual(opened['source'], {'menu_id': 'alpha-v1', 'code': '1',
                                            'exhibit_id': 'alpha-short', 'revision_id': 'r1',
                                            'audio_id': 'audio:gears:intro:r1'})
        self.assertEqual(opened['intros'], [])
        self.assertIsNone(opened['eligible_intro_id'])
        self.assertIsNone(opened['outcome'])
        self.assertIsNone(opened['body_receipt'])
        self.assertIsNone(opened['introduced_by'])
        audition_id = opened['audition_id']
        intro = self._intro('intro-one', audition_id)
        self.assertEqual(intro['source'], opened['source'])
        self.assertEqual(self._sheet(audition_id)['eligible_intro_id'], intro['intro_id'])
        self.assertEqual(self._sheet(audition_id), self._sheet(audition_id))
        self.assertEqual(self.state()['actual'], [])
        self.assertEqual(len(self._sheet(audition_id)['intros']), 1)

    def test_ordinary_playback_held_during_audition(self):
        self._prepare_head()
        self._open()
        self.guide.post('/selection', 'play-one', 202, call_id=self.call_id)
        self.guide.post('/selection', 'play-one', 202, call_id=self.call_id, confirm=False)
        self.guide.post('/selection', 'drain', 202, call_id=self.call_id)
        self.assertEqual(self.state()['actual'], [])
        self.assertEqual(self.state()['queued'], 1)

    def test_confirm_before_intro_is_pending(self):
        self._prepare_head()
        audition_id = self._open()['audition_id']
        self._confirm('too-early', audition_id, 'future', 202)
        self._abandon('too-early-drop', audition_id, 'future', 202)
        self.assertEqual(self.state()['actual'], [])

    def test_prompt_ring_disqualifies_intro_and_rehear(self):
        self._prepare_head()
        audition_id = self._open()['audition_id']
        first = self._intro('intro-one', audition_id)
        self.prompt('switch', 'p-b', 3)
        self.assertIsNone(self._sheet(audition_id)['eligible_intro_id'])
        self._confirm('stale', audition_id, first['intro_id'], 409)
        self.assertEqual(self.state()['actual'], [])
        second = self._intro('intro-two', audition_id)
        self.assertNotEqual(second['intro_id'], first['intro_id'])
        self.assertEqual(second['source'], first['source'])
        self.assertEqual(self._sheet(audition_id)['eligible_intro_id'], second['intro_id'])
        receipt = self._confirm('confirm', audition_id, second['intro_id'])
        self.assertEqual((receipt['selection_id'], receipt['audio_id'], receipt['actual_order']),
                         ('selection:d2', 'audio:gears:ratio:r1', 1))
        sheet = self._sheet(audition_id)
        self.assertEqual(sheet['outcome'], 'played')
        self.assertEqual(sheet['introduced_by'], second['intro_id'])
        self.assertEqual(sheet['body_receipt'], receipt)
        self.assertEqual([row['intro_id'] for row in sheet['intros']],
                         [first['intro_id'], second['intro_id']])

    def test_late_report_does_not_change_eligibility(self):
        self._prepare_head()
        audition_id = self._open()['audition_id']
        first = self._intro('intro-one', audition_id)
        self.prompt('switch', 'p-b', 3)
        second = self._intro('intro-two', audition_id)
        receipt = self._confirm('confirm', audition_id, second['intro_id'])
        self.assertEqual(receipt['audio_id'], 'audio:gears:ratio:r1')
        self.reports('p-b')
        self.assertEqual(self._sheet(audition_id)['body_receipt'], receipt)
        self.assertEqual(self.original('d2')['receipt'], receipt)

    def test_continue_queue_after_confirm(self):
        self._prepare_head()
        audition_id = self._open()['audition_id']
        intro = self._intro('intro-one', audition_id)
        body = self._confirm('confirm', audition_id, intro['intro_id'])
        self.prompt('switch', 'p-b', 3)
        self.digit('b2', '2', 4)
        self.reports('p-b', 'b2')
        rest = self.play()
        self.assertEqual([item['exhibit_id'] for item in rest], ['beta-item'])
        self.assertEqual([item['audio_id'] for item in self.state()['actual']],
                         [body['audio_id'], rest[0]['audio_id']])
        self.end_call()
        sealed = self.seal()
        self.assertEqual([entry['selection_id'] for entry in sealed['entries']],
                         ['selection:d2', 'selection:b2'])
        self.assertEqual(sealed['audition']['introduced_by'], intro['intro_id'])

    def test_abandon_settles_head_not_played(self):
        self._prepare_head()
        audition_id = self._open()['audition_id']
        intro = self._intro('intro-one', audition_id)
        dropped = self._abandon('drop', audition_id, intro['intro_id'])
        self.assertEqual(dropped['outcome'], 'abandoned')
        self.assertIsNone(dropped['body_receipt'])
        self.assertIsNone(dropped['introduced_by'])
        original = self.original('d2')
        self.assertEqual(original['status'], 'not_played')
        self.assertIn('decision', original)
        self.assertNotIn('receipt', original)
        self.prompt('switch', 'p-b', 3)
        self.digit('b2', '2', 4)
        self.reports('p-b', 'b2')
        self.assertEqual([item['exhibit_id'] for item in self.play()], ['beta-item'])
        self.end_call()
        sealed = self.seal()
        self.assertEqual([entry['selection_id'] for entry in sealed['entries']],
                         ['selection:b2'])
        sheet = sealed['audition']
        self.assertEqual(sheet['outcome'], 'abandoned')
        self.assertEqual([row['intro_id'] for row in sheet['intros']], [intro['intro_id']])
        self.assertEqual(self.guide.get('/review', 'original', review_id=sealed['review_id']),
                         sealed)

    def test_hangup_during_audition(self):
        self._prepare_head()
        audition_id = self._open()['audition_id']
        intro = self._intro('intro-one', audition_id)
        self.end_call()
        self._intro('again', audition_id, 409)
        self._confirm('late-confirm', audition_id, intro['intro_id'], 409)
        self._abandon('late-drop', audition_id, intro['intro_id'], 409)
        self.assertEqual(self.original('d2')['status'], 'not_played')
        self.assertEqual(self.state()['actual'], [])
        sheet = self._sheet(audition_id)
        self.assertEqual(sheet['outcome'], 'hung_up')
        sealed = self.seal()
        self.assertEqual(sealed['entries'], [])
        self.assertEqual(sealed['audition']['outcome'], 'hung_up')
        self.assertEqual([row['intro_id'] for row in sealed['audition']['intros']],
                         [intro['intro_id']])

    def test_successful_requests_replay_after_restart_and_hangup(self):
        self._prepare_head()
        opened = self._open()
        audition_id = opened['audition_id']
        intro = self._intro('intro-one', audition_id)
        body = self._confirm('confirm', audition_id, intro['intro_id'])
        self.end_call()
        self.guide.restart()
        self.assertEqual(self._open(), opened)
        self.assertEqual(self._intro('intro-one', audition_id), intro)
        self.assertEqual(self._confirm('confirm', audition_id, intro['intro_id']), body)
        self.assertEqual(self.state()['actual'], [body])

    def test_request_id_conflicts(self):
        self._prepare_head()
        audition_id = self._open()['audition_id']
        self._open(request='trial', code='03', status=409)
        self._open(request='second', selection='selection:d2', status=409)
        self._intro('trial', audition_id, 409)
        intro = self._intro('intro-one', audition_id)
        self._confirm('intro-one', audition_id, intro['intro_id'], 409)
        self._confirm('confirm', audition_id, intro['intro_id'])
        self._confirm('confirm', audition_id, 'changed', 409)
        self._intro('intro-two', audition_id, 409)
        self._abandon('drop', audition_id, intro['intro_id'], 409)

    def test_unknown_references(self):
        self._prepare_head()
        self._open(selection='selection:unknown', status=404)
        self._open(code='9', status=404)
        self._open(code='12', status=409)
        audition_id = self._open()['audition_id']
        self._intro('intro-one', 'audition:unknown', 404)
        self._confirm('confirm', 'audition:unknown', 'intro:x', 404)
        self._sheet('audition:unknown', 404)
        intro = self._intro('intro-one', audition_id)
        self._confirm('confirm', audition_id, 'intro:unknown', 404)
        self._abandon('drop', audition_id, 'intro:unknown', 404)
        self._confirm('confirm', audition_id, intro['intro_id'])
        self.guide.get('/selection', 'audition', 404, call_id='unknown',
                       audition_id=audition_id)

    def test_field_errors(self):
        self._prepare_head()
        self.guide.post('/selection', 'audition-open', 400, call_id=self.call_id,
                        request_id='trial', selection_id='selection:d2')
        self._open(code='', status=400)
        audition_id = self._open()['audition_id']
        self.guide.post('/selection', 'audition-confirm', 400, call_id=self.call_id,
                        request_id='confirm', audition_id=audition_id)
        self._confirm('confirm', audition_id, '', 400)
        self.guide.get('/selection', 'audition', 400, call_id=self.call_id)
        self.guide.post('/selection', 'audition-intro', 400, call_id=self.call_id,
                        request_id='intro-one')
