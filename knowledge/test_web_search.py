from unittest.mock import patch
from urllib.error import URLError
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from accounts.models import User
from assistant.rag import answer_question
from .models import Document, WebCandidate
from .pipeline import reload_knowledge_base

PAGE = {
    'url': 'https://www.ncoa.org/article/chair-yoga',
    'title': 'Chair yoga for older adults',
    'content': 'Chair yoga is gentle.',
    'raw_content': 'Chair yoga is a gentle form of yoga done while seated. '
                   'Many senior centers offer free chair yoga classes each week.',
}
OTHER = {'url': 'https://www.aarp.org/unrelated', 'title': 'Tax season', 'raw_content': 'File your taxes by April.'}


@override_settings(TAVILY_API_KEY='tvly-test', TAVILY_DOMAINS=['ncoa.org'])
class WebSearchFallbackTests(TestCase):
    def ask(self, results, question='Where can I do chair yoga?'):
        with patch('knowledge.web_search._tavily', return_value=results) as search:
            return answer_question(question), search

    def test_no_local_answer_uses_web_page_and_queues_it_for_review(self):
        answer, _ = self.ask([PAGE, OTHER])
        self.assertTrue(answer.from_web)
        self.assertEqual([s.url for s in answer.sources], [PAGE['url']])
        self.assertIn('chair yoga', answer.text.lower())
        candidate = WebCandidate.objects.get()
        self.assertEqual((candidate.url, candidate.status), (PAGE['url'], WebCandidate.PENDING))
        # Nothing joins the knowledge base before review.
        self.assertFalse(Document.objects.exists())

    def test_reusing_a_pending_page_counts_it_once(self):
        self.ask([PAGE])
        self.ask([PAGE])
        self.assertEqual(WebCandidate.objects.get().times_used, 2)

    def test_rejected_page_is_never_used_again(self):
        self.ask([PAGE])
        WebCandidate.objects.update(status=WebCandidate.REJECTED)
        answer, _ = self.ask([PAGE])
        self.assertFalse(answer.from_web)
        self.assertEqual(answer.sources, ())

    def test_local_answer_skips_web_search(self):
        from .web_search import approve
        candidate = WebCandidate.objects.create(url=PAGE['url'], title=PAGE['title'], text=PAGE['raw_content'])
        approve(candidate, None)
        answer, search = self.ask([PAGE])
        search.assert_not_called()
        self.assertFalse(answer.from_web)
        self.assertEqual(answer.sources[0].url, PAGE['url'])

    def test_search_failure_falls_back_to_no_answer(self):
        with patch('knowledge.web_search._tavily', side_effect=URLError('down')):
            answer = answer_question('Where can I do chair yoga?')
        self.assertFalse(answer.from_web)
        self.assertIn("couldn't find", answer.text)

    @override_settings(TAVILY_API_KEY='')
    def test_without_api_key_web_search_is_off(self):
        answer, search = self.ask([PAGE])
        search.assert_not_called()
        self.assertFalse(answer.from_web)

    def test_evaluation_can_turn_web_search_off(self):
        with patch('knowledge.web_search._tavily', return_value=[PAGE]) as search:
            answer_question('Where can I do chair yoga?', allow_web=False)
        search.assert_not_called()

    def test_web_answer_skips_page_furniture_and_explains(self):
        # The shape of a real answer that came back as logos and reading times.
        cdc = {'url': 'https://www.cdc.gov/cancer-survivors/sleep.html',
               'title': 'Sleeping Well | Cancer Survivors | CDC',
               'content': 'Most adults need at least 7 hours of sleep each night.',
               'raw_content': 'What to know. Sleep allows your body to refresh, replenish, and rebuild. '
                              'Most adults need at least 7 hours of sleep each night.'}
        ncoa = {'url': 'https://www.ncoa.org/article/how-to-fall-asleep-fast',
                'title': 'How to Fall Asleep Fast: 10 Expert-Recommended Tips',
                'content': 'Keep a regular sleep schedule, even on weekends. [...] '
                           'Keep your bedroom dark, quiet, and cool so you can sleep better at night.',
                'raw_content': 'National Council on Aging logo. How to Fall Asleep Fast: 10 Tips. '
                               'Sleep 14 min read. Related Topics Sleep Personal Care. '
                               'Have you memorized every blemish on your bedroom ceiling? '
                               'Keep a regular sleep schedule, even on weekends. '
                               'Keep your bedroom dark, quiet, and cool so you can sleep better at night.'}
        with override_settings(TAVILY_DOMAINS=[]):
            answer, _ = self.ask([cdc, ncoa], 'How can I sleep better at night?')
        self.assertTrue(answer.from_web)
        for junk in ('logo', 'min read', 'Related Topics', 'memorized'):
            self.assertNotIn(junk, answer.text)
        self.assertIn('dark, quiet, and cool', answer.text)
        self.assertIn('“Sleeping Well (cdc.gov)”', answer.text)

    def test_popup_endpoint_reports_web_answers(self):
        with patch('knowledge.web_search._tavily', return_value=[PAGE]):
            response = Client().post(reverse('assistant:ask'), {'question': 'Where can I do chair yoga?'})
        self.assertTrue(response.json()['from_web'])


@override_settings(TAVILY_API_KEY='tvly-test')
class ReviewQueueTests(TestCase):
    def setUp(self):
        self.staff = User.objects.create_user('staff', password='pw', is_staff=True)
        self.client.force_login(self.staff)
        self.candidate = WebCandidate.objects.create(url=PAGE['url'], title=PAGE['title'], text=PAGE['raw_content'])

    def post(self, action):
        return self.client.post(reverse('knowledge:manage'), {'action': action, 'candidate': self.candidate.pk}, follow=True)

    def test_pending_pages_are_listed_for_staff(self):
        response = self.client.get(reverse('knowledge:manage'))
        self.assertContains(response, PAGE['title'])
        self.assertContains(response, 'Read the text that would be added')

    def test_approve_adds_page_and_survives_reload_without_network(self):
        self.post('approve')
        self.candidate.refresh_from_db()
        self.assertEqual(self.candidate.status, WebCandidate.APPROVED)
        self.assertEqual(self.candidate.reviewed_by, self.staff)
        self.assertEqual(Document.objects.get().public_url, PAGE['url'])
        with patch('urllib.request.urlopen', side_effect=AssertionError('no network')):
            self.assertEqual(reload_knowledge_base(), 1)
        self.assertEqual(answer_question('chair yoga classes').sources[0].url, PAGE['url'])

    def test_reject_then_undo(self):
        self.post('reject')
        self.candidate.refresh_from_db()
        self.assertEqual(self.candidate.status, WebCandidate.REJECTED)
        self.post('reopen')
        self.candidate.refresh_from_db()
        self.assertEqual(self.candidate.status, WebCandidate.PENDING)

    def test_undo_approval_removes_page_from_knowledge_base(self):
        self.post('approve')
        self.post('reopen')
        self.assertFalse(Document.objects.exists())

    def test_non_staff_cannot_review(self):
        self.client.logout()
        self.post('approve')
        self.candidate.refresh_from_db()
        self.assertEqual(self.candidate.status, WebCandidate.PENDING)
