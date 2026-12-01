"""Story 13: suggested programs -> choose -> review and confirm -> My calendar -> export."""
from datetime import date, datetime, time
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from knowledge.models import Document, Source
from knowledge.pipeline import ingest_source
from .ics import calendar_file
from .models import CalendarEvent, CalendarFeed

EASTERN = ZoneInfo('America/New_York')
# Monday 1 December 2025, 8:00 AM Eastern.
MONDAY_MORNING = datetime(2025, 12, 1, 8, 0, tzinfo=EASTERN)


def make_event(user, **fields):
    values = dict(external_id='p1', title='Tai Chi, Gentle; Slow', description='Slow movements.',
                  location='In person', url='https://example.org/tai-chi', days='MO,FR',
                  start_time=time(9, 30), end_time=time(10, 30), time_zone='America/New_York',
                  starts_on=date(2025, 12, 1), reminders=[1440, 30])
    values.update(fields)
    return CalendarEvent.objects.create(user=user, **values)


class FlowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        ingest_source(Source(method='upload', location=str(settings.BASE_DIR / 'sample_data/programs.json')))
        cls.yoga = Document.objects.get(external_id='prog-101')
        cls.watercolor = Document.objects.get(external_id='prog-102')
        cls.coffee = Document.objects.get(external_id='prog-103')
        cls.user = get_user_model().objects.create_user(username='rosa', password='a-long-password-1')

    def suggest_all(self):
        for question in ['Find free online morning activities', 'Recommend in person afternoon classes',
                         'Recommend in person morning activities']:
            self.client.post(reverse('assistant:ask'), {'question': question})

    def confirm(self, programs, **extra):
        data = {'program': programs, 'reminders': ['1440', '30'], 'consent': 'on', **extra}
        return self.client.post(reverse('planner:review'), data)

    def test_calendar_pages_require_sign_in(self):
        for name in ['planner:calendar', 'planner:choose', 'planner:review', 'planner:export']:
            response = self.client.get(reverse(name))
            self.assertRedirects(response, reverse('accounts:login') + '?next=' + reverse(name),
                                 fetch_redirect_response=False)

    def test_suggestions_made_before_sign_in_are_kept(self):
        self.suggest_all()
        self.client.post(reverse('accounts:login'), {'username': 'rosa', 'password': 'a-long-password-1'})
        self.assertFalse(self.client.session.get_expire_at_browser_close())
        response = self.client.get(reverse('planner:choose'))
        for title in ['Chair Yoga', 'Watercolor Basics', 'Coffee and Conversation']:
            self.assertContains(response, title)

    def test_choose_marks_programs_without_schedule_as_not_addable(self):
        self.client.force_login(self.user)
        self.suggest_all()
        response = self.client.get(reverse('planner:choose'), {'program': self.yoga.pk})
        rows = {row['document'].pk: row for row in response.context['rows']}
        self.assertTrue(rows[self.yoga.pk]['checked'])
        self.assertFalse(rows[self.watercolor.pk]['checked'])  # Only the chosen one is preselected.
        self.assertTrue(rows[self.watercolor.pk]['selectable'])
        self.assertFalse(rows[self.coffee.pk]['selectable'])
        self.assertContains(response, 'No set schedule is listed')

    def test_review_shows_every_field_and_creates_nothing(self):
        self.client.force_login(self.user)
        with patch('django.utils.timezone.now', return_value=MONDAY_MORNING):
            response = self.client.get(reverse('planner:review'), {'program': [self.yoga.pk, self.watercolor.pk]})
        self.assertContains(response, 'Review 2 events')
        self.assertContains(response, 'Tue, Dec 2, 10:00–10:45 AM')
        self.assertContains(response, 'Every week: Tuesdays and Thursdays, 10:00 AM to 10:45 AM')
        self.assertContains(response, 'America/New_York')
        self.assertContains(response, 'allow Assistant to create 2 events in My calendar')
        self.assertFalse(CalendarEvent.objects.exists())

    def test_events_are_not_created_without_consent(self):
        self.client.force_login(self.user)
        response = self.client.post(reverse('planner:review'), {'program': [self.yoga.pk], 'reminders': ['30']})
        self.assertContains(response, 'Please check the box to confirm')
        self.assertFalse(CalendarEvent.objects.exists())

    def test_confirm_creates_events_and_reports_what_was_not_added(self):
        self.client.force_login(self.user)
        self.suggest_all()
        with patch('django.utils.timezone.now', return_value=MONDAY_MORNING):
            response = self.confirm([self.yoga.pk])
        self.assertContains(response, '1 event added to My calendar')
        self.assertContains(response, 'Watercolor Basics was not selected and has not been added')
        event = CalendarEvent.objects.get(user=self.user)
        self.assertEqual((event.title, event.days, event.start_time, event.end_time, event.starts_on, event.reminders),
                         ('Chair Yoga', 'TU,TH', time(10), time(10, 45), date(2025, 12, 2), [1440, 30]))
        self.assertEqual(event.time_zone, 'America/New_York')
        self.assertEqual(event.location, 'Online')

    def test_unscheduled_programs_and_duplicates_are_never_created(self):
        self.client.force_login(self.user)
        self.confirm([self.yoga.pk, self.coffee.pk])
        self.assertEqual(list(CalendarEvent.objects.values_list('title', flat=True)), ['Chair Yoga'])
        response = self.confirm([self.yoga.pk])  # Already in My calendar.
        self.assertRedirects(response, reverse('planner:choose'), fetch_redirect_response=False)
        self.assertEqual(CalendarEvent.objects.count(), 1)

    def test_events_survive_knowledge_base_reload(self):
        self.client.force_login(self.user)
        self.confirm([self.yoga.pk])
        Document.objects.all().delete()
        self.assertEqual(CalendarEvent.objects.get().title, 'Chair Yoga')

    def test_my_calendar_agenda_and_exports(self):
        self.client.force_login(self.user)
        event = make_event(self.user)
        with patch('django.utils.timezone.now', return_value=MONDAY_MORNING):
            response = self.client.get(reverse('planner:calendar'))
        weeks = response.context['weeks']
        self.assertEqual(weeks[0][0]['date'], date(2025, 11, 30))  # Weeks start on Sunday.
        days = {day['date']: day for week in weeks for day in week}
        self.assertTrue(days[date(2025, 12, 1)]['is_today'])
        self.assertEqual([e.title for _, e in days[date(2025, 12, 5)]['items']], ['Tai Chi, Gentle; Slow'])
        self.assertEqual(days[date(2025, 12, 2)]['items'], [])
        self.assertEqual(response.context['month_count'], 9)  # Mondays and Fridays from Dec 1.
        self.assertContains(response, 'December 2025')
        self.assertContains(response, 'aria-current="date"', count=1)
        self.assertContains(response, f'href="#event-{event.pk}"', count=9)
        google = parse_qs(urlsplit(event.google_url()).query)
        self.assertEqual(google['dates'], ['20251201T093000/20251201T103000'])
        self.assertEqual(google['recur'], ['RRULE:FREQ=WEEKLY;BYDAY=MO,FR'])
        self.assertEqual(google['ctz'], ['America/New_York'])
        self.assertContains(response, 'calendar.google.com/calendar/render?action=TEMPLATE')
        feed = CalendarFeed.objects.get(user=self.user)
        self.assertContains(response, f'webcal://testserver/calendar/feed/{feed.token}.ics')
        self.assertContains(response, 'calendar.google.com/calendar/render?cid=webcal')

    def test_month_navigation(self):
        self.client.force_login(self.user)
        make_event(self.user)
        with patch('django.utils.timezone.now', return_value=MONDAY_MORNING):
            response = self.client.get(reverse('planner:calendar'), {'month': '2026-01'})
            self.assertContains(response, 'January 2026')
            self.assertContains(response, 'Back to this month')
            self.assertEqual(response.context['previous_month'], '2025-12')
            self.assertEqual(response.context['next_month'], '2026-02')
            self.assertNotContains(response, 'aria-current="date"')
            # Classes before the first date are not shown.
            earlier = self.client.get(reverse('planner:calendar'), {'month': '2025-11'})
            self.assertEqual(earlier.context['month_count'], 0)
            self.assertContains(earlier, 'No classes this month.')
            for bad in ['nonsense', '2025-13', '0-1']:
                self.assertContains(self.client.get(reverse('planner:calendar'), {'month': bad}), 'December 2025')

    def test_export_download(self):
        self.client.force_login(self.user)
        self.assertRedirects(self.client.get(reverse('planner:export')), reverse('planner:calendar'))
        make_event(self.user)
        response = self.client.get(reverse('planner:export'))
        self.assertEqual(response['Content-Type'], 'text/calendar; charset=utf-8')
        self.assertIn('attachment; filename="my-calendar.ics"', response['Content-Disposition'])
        self.assertIn('RRULE:FREQ=WEEKLY;BYDAY=MO,FR', response.content.decode())

    def test_subscription_feed_uses_private_token_that_can_be_reset(self):
        make_event(self.user)
        feed = CalendarFeed.for_user(self.user)
        url = reverse('planner:feed', args=[feed.token])
        response = self.client.get(url)  # Calendar apps don't sign in.
        self.assertEqual(response.status_code, 200)
        self.assertIn('SUMMARY:Tai Chi', response.content.decode())
        self.assertEqual(self.client.get(reverse('planner:feed', args=['wrong'])).status_code, 404)
        self.client.force_login(self.user)
        self.client.post(reverse('planner:reset_feed'))
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_remove_only_own_events(self):
        other = get_user_model().objects.create_user(username='other')
        theirs = make_event(other)
        mine = make_event(self.user)
        self.client.force_login(self.user)
        self.assertEqual(self.client.post(reverse('planner:remove', args=[theirs.pk])).status_code, 404)
        self.assertEqual(self.client.get(reverse('planner:remove', args=[mine.pk])).status_code, 405)
        response = self.client.post(reverse('planner:remove', args=[mine.pk]), follow=True)
        self.assertContains(response, 'was removed from My calendar')
        self.assertEqual(list(CalendarEvent.objects.all()), [theirs])
        self.assertNotContains(self.client.get(reverse('planner:calendar')), 'Tai Chi')


class CalendarFileTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.event = make_event(get_user_model().objects.create_user(username='u'))

    def test_event_repeats_weekly_with_chosen_reminders_in_local_time(self):
        body = calendar_file([self.event], now=MONDAY_MORNING)
        self.assertTrue(body.startswith('BEGIN:VCALENDAR\r\nVERSION:2.0\r\n'))
        self.assertTrue(body.endswith('END:VCALENDAR\r\n'))
        unfolded = body.replace('\r\n ', '')
        self.assertIn('DTSTART;TZID=America/New_York:20251201T093000', unfolded)
        self.assertIn('DTEND;TZID=America/New_York:20251201T103000', unfolded)
        self.assertIn('RRULE:FREQ=WEEKLY;BYDAY=MO,FR', unfolded)
        self.assertIn(f'UID:calendar-event-{self.event.pk}@garden', unfolded)
        self.assertIn('SUMMARY:Tai Chi\\, Gentle\\; Slow', unfolded)
        self.assertIn('URL:https://example.org/tai-chi', unfolded)
        self.assertIn('TRIGGER:-P1D', unfolded)
        self.assertIn('TRIGGER:-PT30M', unfolded)
        self.assertEqual(unfolded.count('BEGIN:VALARM'), 2)
        # US Eastern daylight saving rules: second Sunday in March, first in November.
        self.assertIn('RRULE:FREQ=YEARLY;BYMONTH=3;BYDAY=2SU', unfolded)
        self.assertIn('RRULE:FREQ=YEARLY;BYMONTH=11;BYDAY=1SU', unfolded)

    def test_lines_are_folded_to_75_octets(self):
        self.event.description = 'Très ' * 60
        for line in calendar_file([self.event], now=MONDAY_MORNING).split('\r\n'):
            self.assertLessEqual(len(line.encode('utf-8')), 75)

    def test_first_date_skips_a_class_that_already_started(self):
        from .schedules import parse_schedule
        schedule = parse_schedule({'days': 'Monday, Friday', 'start_time': '9:30 AM', 'end_time': '10:30 AM'})
        self.assertEqual(schedule.first_date(MONDAY_MORNING), date(2025, 12, 1))
        self.assertEqual(schedule.first_date(MONDAY_MORNING.replace(hour=10)), date(2025, 12, 5))


class AccountTests(TestCase):
    def test_sign_up_signs_in_and_returns_to_next_page(self):
        response = self.client.post(reverse('accounts:signup'), {
            'username': 'newperson', 'password1': 'a-long-password-1', 'password2': 'a-long-password-1',
            'next': reverse('planner:choose')})
        self.assertRedirects(response, reverse('planner:choose'))
        self.assertEqual(int(self.client.session['_auth_user_id']), get_user_model().objects.get(username='newperson').pk)

    def test_sign_up_ignores_offsite_next(self):
        response = self.client.post(reverse('accounts:signup'), {
            'username': 'newperson', 'password1': 'a-long-password-1', 'password2': 'a-long-password-1',
            'next': 'https://evil.example/'})
        self.assertRedirects(response, reverse('planner:calendar'))

    def test_header_shows_sign_in_or_sign_out(self):
        self.assertContains(self.client.get(reverse('core:home')), 'Sign in')
        self.client.force_login(get_user_model().objects.create_user(username='rosa'))
        response = self.client.get(reverse('core:home'))
        self.assertContains(response, 'Signed in as rosa')
        self.assertContains(response, 'My calendar')
        self.assertRedirects(self.client.post(reverse('accounts:logout')), reverse('core:home'))
