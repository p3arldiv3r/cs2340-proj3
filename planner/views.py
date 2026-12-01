"""Story 13: suggested programs -> choose -> review and confirm -> My calendar."""
from dataclasses import dataclass
from datetime import date, datetime
import calendar as monthcalendar
from urllib.parse import urlencode

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from assistant import program_list
from knowledge.models import Document
from .forms import ConfirmEventsForm
from .ics import calendar_file
from .models import CalendarEvent, CalendarFeed
from .schedules import Schedule, parse_schedule

def _ids(values):
    return list(dict.fromkeys(int(v) for v in values if str(v).isdigit()))[:program_list.MAX_SAVED]


def _added_ids(user):
    return set(user.calendar_events.values_list('external_id', flat=True))


@dataclass
class Draft:
    """Every field that will be created, shown before the person confirms."""
    document: Document
    schedule: Schedule
    starts_on: date
    time_zone: str

    @property
    def first_start(self):
        return datetime.combine(self.starts_on, self.schedule.start, tzinfo=timezone.get_current_timezone())

    @property
    def first_end(self):
        return datetime.combine(self.starts_on, self.schedule.end, tzinfo=timezone.get_current_timezone())

    @property
    def location(self):
        metadata = self.document.metadata
        return str(metadata.get('location') or metadata.get('format') or '')

    @property
    def summary(self):
        return program_list.summary(self.document)

    def create(self, user, reminders):
        return CalendarEvent.objects.create(
            user=user, program=self.document, external_id=self.document.external_id,
            title=self.document.title, description=self.summary, location=self.location,
            url=self.document.public_url, days=self.schedule.day_codes,
            start_time=self.schedule.start, end_time=self.schedule.end,
            time_zone=self.time_zone, starts_on=self.starts_on, reminders=reminders)


def _drafts(user, ids):
    now_local = timezone.localtime()
    added = _added_ids(user)
    drafts = []
    for document in program_list.programs(ids):
        schedule = parse_schedule(document.metadata)
        if schedule and document.external_id not in added:
            drafts.append(Draft(document, schedule, schedule.first_date(now_local), timezone.get_current_timezone_name()))
    return drafts


@login_required
@require_GET
def choose(request):
    """Step 2: pick which suggested programs become events. Nothing is created yet."""
    chosen = _ids(request.GET.getlist('program'))
    candidates = program_list.programs(list(dict.fromkeys(program_list.saved(request.session) + chosen)))
    added = _added_ids(request.user)
    rows = []
    for document in candidates:
        schedule = parse_schedule(document.metadata)
        already = document.external_id in added
        selectable = bool(schedule) and not already
        rows.append({
            'document': document, 'schedule': schedule, 'already': already, 'selectable': selectable,
            'checked': selectable and (not chosen or document.pk in chosen),
            'summary': program_list.summary(document),
            'tags': [str(document.metadata[k]) for k in ('format', 'time_of_day', 'cost') if document.metadata.get(k)],
        })
    return render(request, 'planner/choose.html', {
        'title': 'Choose programs', 'rows': rows,
        'selectable_count': sum(row['selectable'] for row in rows)})


@login_required
@require_http_methods(['GET', 'POST'])
def review(request):
    """Step 3: show every field and ask for consent. POST creates the events."""
    data = request.POST if request.method == 'POST' else request.GET
    ids = _ids(data.getlist('program'))
    drafts = _drafts(request.user, ids)
    if not drafts:
        messages.info(request, 'Choose at least one program with a set schedule that isn’t already in My calendar.')
        return redirect('planner:choose')
    form = ConfirmEventsForm(request.POST if request.method == 'POST' else None)
    if request.method == 'POST' and form.is_valid():
        reminders = sorted(set(form.cleaned_data['reminders']), reverse=True)
        with transaction.atomic():
            created = [draft.create(request.user, reminders) for draft in drafts]
        chosen_pks = {draft.document.pk for draft in drafts}
        not_selected = [d for d in program_list.programs(program_list.saved(request.session))
                        if d.pk not in chosen_pks and d.external_id not in {e.external_id for e in created}
                        and d.external_id not in _added_ids(request.user)]
        return render(request, 'planner/added.html', {
            'title': 'Added to My calendar', 'created': created, 'not_selected': not_selected})
    return render(request, 'planner/review.html', {
        'title': 'Review events', 'drafts': drafts, 'form': form,
        'back_url': reverse('planner:choose') + '?' + urlencode([('program', d.document.pk) for d in drafts])})


def _month(value, today):
    """The month to show, from ?month=YYYY-MM; this month if missing or invalid."""
    try:
        year, month = (int(part) for part in str(value).split('-'))
        return date(year, month, 1) if 1900 <= year <= 2999 else today.replace(day=1)
    except (TypeError, ValueError):
        return today.replace(day=1)


def _shift(first, months):
    index = first.year * 12 + first.month - 1 + months
    return date(index // 12, index % 12 + 1, 1)


@login_required
@require_GET
def my_calendar(request):
    """A month grid (Sunday first, as on US wall calendars) with each class on its day."""
    events = list(request.user.calendar_events.all())
    today = timezone.localdate()
    first = _month(request.GET.get('month'), today)
    weeks = monthcalendar.Calendar(firstweekday=6).monthdatescalendar(first.year, first.month)
    by_day = {}
    for event in events:
        for start in event.occurrences(weeks[0][0], weeks[-1][-1]):
            by_day.setdefault(start.date(), []).append((start, event))
    grid = [[{
        'date': day, 'in_month': day.month == first.month, 'is_today': day == today,
        'items': sorted(by_day.get(day, []), key=lambda item: (item[0], item[1].pk)) if day.month == first.month else [],
    } for day in week] for week in weeks]
    feed = CalendarFeed.for_user(request.user)
    feed_url = request.build_absolute_uri(reverse('planner:feed', args=[feed.token]))
    webcal_url = 'webcal://' + feed_url.split('://', 1)[1]
    return render(request, 'planner/calendar.html', {
        'title': 'My calendar', 'events': events, 'month': first, 'weeks': grid, 'today': today,
        'weekdays': [('Sun', 'Sunday'), ('Mon', 'Monday'), ('Tue', 'Tuesday'), ('Wed', 'Wednesday'),
                     ('Thu', 'Thursday'), ('Fri', 'Friday'), ('Sat', 'Saturday')],
        'previous_month': f'{_shift(first, -1):%Y-%m}', 'next_month': f'{_shift(first, 1):%Y-%m}',
        'is_this_month': first == today.replace(day=1),
        'month_count': sum(len(day['items']) for week in grid for day in week),
        'feed_url': feed_url, 'webcal_url': webcal_url,
        'google_subscribe_url': 'https://calendar.google.com/calendar/render?' + urlencode({'cid': webcal_url})})


@login_required
@require_POST
def remove(request, pk):
    event = get_object_or_404(CalendarEvent, pk=pk, user=request.user)
    event.delete()
    messages.success(request, f'{event.title} was removed from My calendar.')
    return redirect('planner:calendar')


def _calendar_response(events, filename, attachment=True):
    response = HttpResponse(calendar_file(events), content_type='text/calendar; charset=utf-8')
    disposition = 'attachment' if attachment else 'inline'
    response['Content-Disposition'] = f'{disposition}; filename="{filename}"'
    response['Cache-Control'] = 'private, no-store'
    return response


@login_required
@require_GET
def export(request):
    events = request.user.calendar_events.all()
    if not events:
        messages.info(request, 'My calendar has no events to export yet.')
        return redirect('planner:calendar')
    return _calendar_response(events, 'my-calendar.ics')


@require_GET
def feed(request, token):
    """Subscription address for calendar apps. The token is the only key, so it can be reset."""
    feed = get_object_or_404(CalendarFeed, token=token)
    return _calendar_response(feed.user.calendar_events.all(), 'my-calendar.ics', attachment=False)


@login_required
@require_POST
def reset_feed(request):
    CalendarFeed.for_user(request.user).reset()
    messages.success(request, 'Your subscription link was changed. Calendars using the old link will stop updating.')
    return redirect('planner:calendar')
