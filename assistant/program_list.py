"""Turn the programs suggested during a visit into a list for My calendar.

The chat stays stateless about questions: only the IDs of programs the
assistant suggested are kept in the session. The list shows only the schedule
fields stored with each program record (see ``planner.schedules``); a program
without them is listed but never given a made-up time. Nothing is added to a
calendar from chat: the list links to the planner, where the person chooses
programs, reviews every detail and confirms (DESIGN.md, Story 13).
"""
import re
from urllib.parse import urlencode

from django.urls import reverse

from knowledge.models import Document
from planner.schedules import parse_schedule
from .answer_builder import Answer, Citation, Recommendation, _is_activity, _recommendation_tags

SESSION_KEY = 'assistant_suggested_programs'
MAX_SAVED = 20
INTENT = 'program_list'

INTRODUCTION = 'Here are the programs I suggested in our conversation:'
EMPTY = ("Your list is empty. Ask me for activity ideas, like “Find free online morning "
         "activities”, and I’ll add the programs I suggest to your list.")
CLEARED = 'I cleared your list of suggested programs.'
NO_SCHEDULE = 'No set schedule is listed. Check with the organizer before you go.'


# A list request is about *our conversation* or a *calendar*, so plain searches
# like "list free online programs" still get fresh suggestions.
_CLEAR = re.compile(
    r'\b(?:clear|empty|reset|delete|forget|start over)\b.*\b(?:list|programs|recommendations|suggestions)\b',
    re.IGNORECASE,
)
_LIST = re.compile(
    r'\bmy\s+(?:program\s+|activity\s+)?list\b'
    r'|\b(?:you|you\'ve|you have)\s+(?:recommended|suggested|mentioned)\b'
    r'|\bwhat\s+(?:did|have)\s+you\s+(?:recommend|suggest)'
    r'|\b(?:recommended|suggested)\s+(?:programs?|activities|classes|groups|events)\b'
    r'|\blist\b.*\b(?:recommendations|suggestions)\b'
    r'|\bour\s+(?:conversation|chat)\b'
    r'|\b(?:add|put|save|create|make|export|download|send)\b.*\bcalendar\b'
    r'|\bcalendar\s+(?:events?|invites?|file)\b'
    r'|\bremind\s+me\b',
    re.IGNORECASE,
)


def request_type(question):
    """'clear', 'list', or None for an ordinary question."""
    question = question or ''
    if _CLEAR.search(question):
        return 'clear'
    if _LIST.search(question):
        return 'list'
    return None


# ---- Session list -------------------------------------------------------

def saved(session):
    return [i for i in session.get(SESSION_KEY, []) if isinstance(i, int)]


def remember(session, answer):
    """Add the programs an answer suggested, oldest first, without duplicates."""
    new = [r.document_id for r in answer.recommendations if r.document_id is not None]
    if not new:
        return
    programs = saved(session)
    programs.extend(i for i in dict.fromkeys(new) if i not in programs)
    session[SESSION_KEY] = programs[-MAX_SAVED:]
    # A visitor's list lasts only until the browser closes. A signed-in
    # session keeps its own expiry so this never signs anyone out early.
    if '_auth_user_id' not in session:
        session.set_expiry(0)


def forget(session):
    session.pop(SESSION_KEY, None)


# ---- Chat answers -------------------------------------------------------

def _schedule_excerpt(document):
    """The exact stored fields the schedule came from, for the citation."""
    metadata = document.metadata
    return f"Days: {metadata.get('days')}. Time: {metadata.get('start_time')} to {metadata.get('end_time')}."


def summary(document):
    sentences = re.split(r'(?<=[.!?])\s+', ' '.join(document.text.split()))
    return sentences[0] if sentences and sentences[0] else ''


def calendar_url(document_ids):
    """Where the person chooses and confirms programs for My calendar."""
    return reverse('planner:choose') + '?' + urlencode([('program', i) for i in document_ids])


def programs(document_ids):
    """Activity records for these IDs, in the same order; missing ones skipped."""
    found = Document.objects.select_related('source').in_bulk(document_ids)
    return [found[i] for i in document_ids if i in found and _is_activity(found[i])]


def list_answer(question, document_ids=()):
    """List the suggested programs, each with its schedule and calendar link."""
    documents = programs(list(document_ids))
    if not documents:
        return Answer(EMPTY, intent=INTENT)
    citations, recommendations, lines, scheduled, unscheduled = [], [], [], [], []
    for number, document in enumerate(documents, start=1):
        schedule = parse_schedule(document.metadata)
        about = summary(document)
        citations.append(Citation(
            number=number, document_id=document.pk, title=document.title, url=document.public_url,
            external_id=document.external_id,
            excerpt=_schedule_excerpt(document) if schedule else about,
        ))
        when = schedule.describe() if schedule else NO_SCHEDULE
        recommendations.append(Recommendation(
            document.title, about, _recommendation_tags(document), number,
            document_id=document.pk, schedule=when,
            calendar_url=calendar_url([document.pk]) if schedule else '',
        ))
        lines.append(f'{document.title} [{number}]\n{about}\nWhen: {when}')
        (scheduled if schedule else unscheduled).append(document)

    if scheduled:
        note = ('Choose “Add to My calendar” for one program, or “Choose programs for My calendar”. '
                'You’ll review the dates and reminders before anything is added.')
    else:
        note = 'None of these programs lists a set time, so I can’t make calendar events for them.'
    if scheduled and unscheduled:
        note += ' ' + ', '.join(d.title for d in unscheduled) + ' has no set time, so it can’t be added to My calendar.'
    return Answer(
        INTRODUCTION + '\n\n' + '\n\n'.join(lines) + '\n\n' + note,
        tuple(citations), INTENT, tuple(recommendations),
        calendar_url=calendar_url([d.pk for d in scheduled]) if scheduled else '',
    )


def cleared_answer(question):
    return Answer(CLEARED, intent=INTENT)
