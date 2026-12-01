"""User story: the chatbot lists the programs it suggested and links them to My calendar."""
from django.conf import settings
from django.test import TestCase
from django.urls import reverse

from knowledge.models import Document, Source
from knowledge.pipeline import ingest_source
from . import program_list
from planner.schedules import parse_schedule
from .program_list import request_type

SUGGEST = 'Find free online morning activities'  # Suggests Chair Yoga only.
LIST = 'Make a list of the programs you recommended and add them to my calendar'


class RequestTypeTests(TestCase):
    def test_list_and_calendar_requests(self):
        for question in [LIST, 'What did you recommend?', 'Show my list',
                         'Add those to my calendar', 'Remind me about the suggested programs',
                         'list the suggestions from our conversation']:
            self.assertEqual(request_type(question), 'list', question)

    def test_clear_requests(self):
        for question in ['Clear my list', 'Forget the programs you suggested']:
            self.assertEqual(request_type(question), 'clear', question)

    def test_ordinary_questions_are_not_list_requests(self):
        for question in [SUGGEST, 'List free online programs', 'Recommend some classes',
                         'What happens at Chair Yoga?', 'When does the Book Circle meet?']:
            self.assertIsNone(request_type(question), question)


class ScheduleTests(TestCase):
    def test_parses_days_and_times(self):
        schedule = parse_schedule({'days': 'Tuesdays and thu', 'start_time': '2:00 PM', 'end_time': '15:30'})
        self.assertEqual(schedule.days, (1, 3))
        self.assertEqual(schedule.describe(), 'Tuesdays and Thursdays, 2:00 PM to 3:30 PM')

    def test_incomplete_schedule_is_not_guessed(self):
        for metadata in [{}, {'days': 'Monday'}, {'days': 'Someday', 'start_time': '10:00', 'end_time': '11:00'},
                         {'days': 'Monday', 'start_time': '11:00', 'end_time': '10:00'}]:
            self.assertIsNone(parse_schedule(metadata), metadata)


class ProgramListChatTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        ingest_source(Source(method='upload', location=str(settings.BASE_DIR / 'sample_data/programs.json')))
        cls.yoga = Document.objects.get(external_id='prog-101')
        cls.watercolor = Document.objects.get(external_id='prog-102')
        cls.coffee = Document.objects.get(external_id='prog-103')

    def ask(self, question):
        response = self.client.post(reverse('assistant:ask'), {'question': question})
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_empty_list_explains_how_to_fill_it(self):
        answer = self.ask(LIST)
        self.assertEqual(answer['intent'], 'program_list')
        self.assertIn('Your list is empty', answer['text'])
        self.assertEqual(answer['calendar_url'], '')

    def test_suggestions_from_the_conversation_become_a_list_with_calendar_links(self):
        self.ask(SUGGEST)
        self.ask('Recommend in person afternoon classes')  # Watercolor Basics
        self.ask('What happens at Chair Yoga?')  # Not a suggestion: not added twice.
        answer = self.ask(LIST)
        self.assertEqual(answer['intent'], 'program_list')
        self.assertEqual([r['title'] for r in answer['recommendations']], ['Chair Yoga', 'Watercolor Basics'])
        yoga = answer['recommendations'][0]
        self.assertEqual(yoga['schedule'], 'Tuesdays and Thursdays, 10:00 AM to 10:45 AM')
        self.assertEqual(yoga['calendar_url'], f'/calendar/add/?program={self.yoga.pk}')
        self.assertEqual(answer['calendar_url'],
                         f'/calendar/add/?program={self.yoga.pk}&program={self.watercolor.pk}')
        # Every schedule is cited from the program record it came from.
        self.assertEqual(answer['sources'][0]['external_id'], 'prog-101')
        self.assertIn('Days: Tuesday, Thursday', answer['sources'][0]['excerpt'])

    def test_program_without_schedule_is_listed_but_not_put_on_calendar(self):
        self.ask('Recommend in person morning activities')  # Coffee and Conversation
        answer = self.ask(LIST)
        coffee = answer['recommendations'][0]
        self.assertEqual(coffee['title'], 'Coffee and Conversation')
        self.assertEqual(coffee['schedule'], program_list.NO_SCHEDULE)
        self.assertEqual(coffee['calendar_url'], '')
        self.assertEqual(answer['calendar_url'], '')
        self.assertIn('can’t make calendar events', answer['text'])

    def test_clear_list(self):
        self.ask(SUGGEST)
        self.assertEqual(self.ask('Clear my list')['text'], program_list.CLEARED)
        self.assertIn('Your list is empty', self.ask(LIST)['text'])

    def test_full_page_chat_shows_list_and_calendar_buttons(self):
        self.client.post(reverse('assistant:chat'), {'question': SUGGEST})
        response = self.client.post(reverse('assistant:chat'), {'question': LIST})
        self.assertContains(response, 'Your list')
        self.assertContains(response, 'Choose programs for My calendar')
        self.assertContains(response, f'href="/calendar/add/?program={self.yoga.pk}"')

    def test_list_is_kept_only_for_the_browser_session(self):
        self.ask(SUGGEST)
        self.assertTrue(self.client.session.get_expire_at_browser_close())
        self.assertEqual(self.client.session[program_list.SESSION_KEY], [self.yoga.pk])
