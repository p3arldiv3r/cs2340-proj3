"""Export My calendar as an iCalendar (RFC 5545) file for Apple, Google or Outlook."""
from datetime import datetime, timedelta, timezone as dt_timezone
from zoneinfo import ZoneInfo

from django.utils import timezone

from .schedules import DAY_CODES


def _escape(text):
    return (str(text).replace('\\', '\\\\').replace(';', '\\;').replace(',', '\\,')
            .replace('\r\n', '\\n').replace('\n', '\\n'))


def _fold(line):
    """Content lines are at most 75 octets; continuation lines start with a space."""
    parts, current = [], ''
    for character in line:
        if len((current + character).encode('utf-8')) > 75:
            parts.append(current)
            current = ' ' + character
        else:
            current += character
    parts.append(current)
    return '\r\n'.join(parts)


def _offset(delta):
    minutes = int(delta.total_seconds() // 60)
    sign = '-' if minutes < 0 else '+'
    hours, minutes = divmod(abs(minutes), 60)
    return f'{sign}{hours:02d}{minutes:02d}'


def timezone_lines(name, year):
    """VTIMEZONE for a zone, with yearly rules taken from that year's transitions."""
    zone = ZoneInfo(name)
    lines = ['BEGIN:VTIMEZONE', f'TZID:{name}']
    moment = datetime(year, 1, 1, tzinfo=dt_timezone.utc)
    previous = moment.astimezone(zone)
    transitions = []
    while moment.year == year:
        moment += timedelta(hours=1)
        local = moment.astimezone(zone)
        if local.utcoffset() != previous.utcoffset():
            transitions.append((previous, local))
        previous = local
    if not transitions:
        offset = _offset(previous.utcoffset())
        return lines + ['BEGIN:STANDARD', 'DTSTART:19700101T000000', f'TZOFFSETFROM:{offset}',
                        f'TZOFFSETTO:{offset}', f'TZNAME:{previous.tzname()}', 'END:STANDARD',
                        'END:VTIMEZONE']
    for before, after in transitions:
        # DTSTART is the wall-clock moment of change, in the offset before it.
        start = after.replace(tzinfo=None) - after.utcoffset() + before.utcoffset()
        days_in_month = ((start.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)).day
        week = -1 if start.day + 7 > days_in_month else (start.day - 1) // 7 + 1
        kind = 'DAYLIGHT' if after.dst() else 'STANDARD'
        lines += [
            f'BEGIN:{kind}', f'DTSTART:{start:%Y%m%dT%H%M%S}',
            f'RRULE:FREQ=YEARLY;BYMONTH={start.month};BYDAY={week}{DAY_CODES[start.weekday()]}',
            f'TZOFFSETFROM:{_offset(before.utcoffset())}', f'TZOFFSETTO:{_offset(after.utcoffset())}',
            f'TZNAME:{after.tzname()}', f'END:{kind}',
        ]
    return lines + ['END:VTIMEZONE']


def _reminder_trigger(minutes):
    if minutes % 1440 == 0:
        return f'-P{minutes // 1440}D'
    if minutes % 60 == 0:
        return f'-PT{minutes // 60}H'
    return f'-PT{minutes}M'


def calendar_file(events, now=None, name='My calendar'):
    """One weekly repeating event, with the chosen reminders, per CalendarEvent."""
    now = now or timezone.now()
    stamp = now.astimezone(dt_timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    events = list(events)
    lines = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//Garden//My calendar//EN',
             'CALSCALE:GREGORIAN', 'METHOD:PUBLISH', 'X-WR-CALNAME:' + _escape(name)]
    for zone in sorted({event.time_zone for event in events}):
        lines += timezone_lines(zone, min(e.starts_on.year for e in events if e.time_zone == zone))
    for event in events:
        start = datetime.combine(event.starts_on, event.start_time)
        end = datetime.combine(event.starts_on, event.end_time)
        description = '\n'.join(part for part in [
            event.description, f'When: {event.schedule_text}', event.url,
            'A reminder is not a registration. Please confirm details with the organizer.'] if part)
        lines += [
            'BEGIN:VEVENT',
            f'UID:calendar-event-{event.pk}@garden',
            f'DTSTAMP:{stamp}',
            f'DTSTART;TZID={event.time_zone}:{start:%Y%m%dT%H%M%S}',
            f'DTEND;TZID={event.time_zone}:{end:%Y%m%dT%H%M%S}',
            f'RRULE:FREQ=WEEKLY;BYDAY={event.days}',
            'SUMMARY:' + _escape(event.title),
            'DESCRIPTION:' + _escape(description),
        ]
        if event.location:
            lines.append('LOCATION:' + _escape(event.location))
        if event.url:
            lines.append('URL:' + event.url)
        for minutes, label in zip(event.reminders, event.reminder_labels):
            lines += ['BEGIN:VALARM', 'ACTION:DISPLAY', f'TRIGGER:{_reminder_trigger(minutes)}',
                      'DESCRIPTION:' + _escape(f'{event.title} ({label.replace(" before", "")} away)'), 'END:VALARM']
        lines.append('END:VEVENT')
    lines.append('END:VCALENDAR')
    return '\r\n'.join(_fold(line) for line in lines) + '\r\n'
