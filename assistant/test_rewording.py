"""Conversational wording should find the same programs as short keyword questions."""
from django.conf import settings
from django.test import TestCase

from knowledge.models import Source
from knowledge.pipeline import ingest_source
from knowledge.retrieval import terms
from .prompts import classify_intent
from .rag import answer_question


class RewordingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        for name in ['programs.json', 'programs.csv', 'faq.txt']:
            ingest_source(Source(method='upload', location=str(settings.BASE_DIR / 'sample_data' / name)))

    def titles(self, question):
        answer = answer_question(question, allow_web=False)
        return answer.intent, [source.title for source in answer.sources]

    def test_filler_words_are_ignored(self):
        self.assertEqual(terms("what's an activity that you recommend for me im a morning person"),
                         ['activity', 'morn'])

    def test_reworded_suggestion_requests(self):
        cases = {
            "what's an activity that you recommend for me im a morning person": 'Morning',
            "I'm a morning person, any ideas?": 'Morning',
            'Is there something fun to do in the evening?': 'Evening',
            'can you suggest an afternoon program': 'Afternoon',
        }
        for question, time_of_day in cases.items():
            with self.subTest(question=question):
                answer = answer_question(question, allow_web=False)
                self.assertEqual(answer.intent, 'recommendation')
                self.assertTrue(answer.recommendations)
                for recommendation in answer.recommendations:
                    self.assertIn(time_of_day, recommendation.tags)

    def test_constraints_still_apply_with_extra_words(self):
        intent, titles = self.titles('I would love a free class I can do online in the morning')
        self.assertEqual((intent, titles), ('recommendation', ['Chair Yoga']))

    def test_generic_word_alone_does_not_match_unrelated_topic(self):
        # "group" fits every program, but the topic (astronomy) must match too.
        self.assertEqual(self.titles('any groups for someone who is really into astronomy')[1], [])

    def test_specific_questions_keep_their_intent(self):
        self.assertEqual(classify_intent('What happens at Chair Yoga?'), 'explanation')
        self.assertEqual(classify_intent('How much does Watercolor Basics cost?'), 'factual')
        self.assertEqual(classify_intent('When does the Afternoon Book Circle meet?'), 'factual')
        self.assertEqual(self.titles('Can I bring a friend?')[1], ['Faq'])
