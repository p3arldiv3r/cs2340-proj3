"""My calendar: events a signed-in person chose to add from suggested programs."""
import secrets
from datetime import datetime, timedelta
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import models

from .schedules import DAY_CODES, Schedule, describe_days

REMINDER_CHOICES = [(1440, '1 day before'), (60, '1 hour before'), (30, '30 minutes before')]
DEFAULT_REMINDERS = [1440, 30]
REMINDER_LABELS = dict(REMINDER_CHOICES)


class CalendarEvent(models.Model):
    """A weekly repeating event.

    The program's details are copied when the event is created, so reloading
    the knowledge base never changes or deletes what a person already added.
    """
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='calendar_events')
    program = models.ForeignKey('knowledge.Document', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    external_id = models.CharField(max_length=2048, help_text='Source record the event came from.')
    title = models.CharField(max_length=500)
    description = models.TextField(blank=True)
    location = models.CharField(max_length=500, blank=True)
    url = models.URLField(max_length=2048, blank=True)
    days = models.CharField(max_length=20, help_text='iCalendar weekday codes, e.g. "TU,TH".')
    start_time = models.TimeField()
    end_time = models.TimeField()
    time_zone = models.CharField(max_length=64)
    starts_on = models.DateField()
    reminders = models.JSONField(default=list, help_text='Minutes before the start.')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['starts_on', 'start_time', 'pk']
        constraints = [models.UniqueConstraint(fields=['user', 'external_id'], name='one_event_per_program')]

    def __str__(self):
        return self.title

    @property
    def zone(self):
        return ZoneInfo(self.time_zone)

    @property
    def weekdays(self):
        return tuple(DAY_CODES.index(code) for code in self.days.split(',') if code in DAY_CODES)

    @property
    def schedule(self):
        return Schedule(self.weekdays, self.start_time, self.end_time)

    @property
    def schedule_text(self):
        return self.schedule.describe()

    @property
    def days_text(self):
        return describe_days(self.weekdays)

    @property
    def reminder_labels(self):
        return [REMINDER_LABELS.get(m, f'{m} minutes before') for m in self.reminders]

    def occurrences(self, first_day, last_day):
        """Start datetimes (aware, local) between two dates, inclusive."""
        day = max(first_day, self.starts_on)
        found = []
        while day <= last_day:
            if day.weekday() in self.weekdays:
                found.append(datetime.combine(day, self.start_time, tzinfo=self.zone))
            day += timedelta(days=1)
        return found

    def google_url(self):
        """Opens Google Calendar with this event filled in; the person clicks Save."""
        start = datetime.combine(self.starts_on, self.start_time)
        end = datetime.combine(self.starts_on, self.end_time)
        details = '\n'.join(part for part in [self.description, self.url,
                                              'Added from My calendar. A reminder is not a registration.'] if part)
        return 'https://calendar.google.com/calendar/render?' + urlencode({
            'action': 'TEMPLATE', 'text': self.title,
            'dates': f'{start:%Y%m%dT%H%M%S}/{end:%Y%m%dT%H%M%S}', 'ctz': self.time_zone,
            'details': details, 'location': self.location,
            'recur': f'RRULE:FREQ=WEEKLY;BYDAY={self.days}',
        })


class CalendarFeed(models.Model):
    """A private, unguessable address that calendar apps can subscribe to."""
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='calendar_feed')
    token = models.CharField(max_length=64, unique=True)

    @staticmethod
    def new_token():
        return secrets.token_urlsafe(32)

    @classmethod
    def for_user(cls, user):
        feed, _ = cls.objects.get_or_create(user=user, defaults={'token': cls.new_token()})
        return feed

    def reset(self):
        self.token = self.new_token()
        self.save(update_fields=['token'])
