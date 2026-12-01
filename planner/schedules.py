"""Weekly program schedules, read only from a program record's own fields.

A program record can list ``days`` ("Tuesday, Thursday"), ``start_time`` and
``end_time`` ("10:00" or "2:00 PM"). A record without all three has no
schedule: nothing here guesses a time from words like "Morning".
"""
import re
from dataclasses import dataclass
from datetime import datetime, time, timedelta

DAY_NAMES = ('monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday')
DAY_CODES = ('MO', 'TU', 'WE', 'TH', 'FR', 'SA', 'SU')


def clock(value):
    """3:00 PM, not 03:00 PM."""
    return value.strftime('%I:%M %p').lstrip('0')


def describe_days(days):
    names = [DAY_NAMES[d].capitalize() + 's' for d in days]
    return names[0] if len(names) == 1 else ', '.join(names[:-1]) + ' and ' + names[-1]


@dataclass(frozen=True)
class Schedule:
    days: tuple  # weekday numbers, Monday = 0
    start: time
    end: time

    def describe(self):
        return f'{describe_days(self.days)}, {clock(self.start)} to {clock(self.end)}'

    @property
    def day_codes(self):
        return ','.join(DAY_CODES[d] for d in self.days)

    def first_date(self, now_local):
        """The next class day, skipping today if today's class has already started."""
        for ahead in range(8):
            day = now_local.date() + timedelta(days=ahead)
            if day.weekday() in self.days and (ahead or now_local.time() < self.start):
                return day
        raise AssertionError('A schedule always has a class day within a week.')


def parse_time(value):
    text = ' '.join(str(value or '').upper().replace('.', '').split())
    for pattern in ('%H:%M', '%I:%M %p', '%I:%M%p', '%I %p', '%I%p'):
        try:
            return datetime.strptime(text, pattern).time()
        except ValueError:
            continue
    return None


def parse_days(value):
    days = []
    for word in re.findall(r'[a-z]+', str(value or '').lower()):
        for number, name in enumerate(DAY_NAMES):
            if word in (name, name + 's', name[:3]) and number not in days:
                days.append(number)
    return tuple(sorted(days))


def parse_schedule(metadata):
    """Read a weekly schedule from a program record, or None if incomplete."""
    days = parse_days(metadata.get('days'))
    start = parse_time(metadata.get('start_time'))
    end = parse_time(metadata.get('end_time'))
    if not days or not start or not end or end <= start:
        return None
    return Schedule(days, start, end)
