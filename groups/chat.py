"""Retrieve live community records and compose evidence-only group answers.

This uses the existing RAG tokenizer with a separate community dataset so
user-created groups cannot overwrite the curated wellness knowledge base.
Chat only offers review links; all writes require an authenticated CSRF POST.
"""
import re
from urllib.parse import urlencode
from django.urls import reverse
from knowledge.retrieval import terms, correct_typos
from assistant.answer_builder import Answer, Citation
from .models import InterestGroup

_GROUP = re.compile(r'\b(?:groups?|clubs?)\b', re.I)
_CREATE = re.compile(r'\b(?:create|start|make|set up)\b', re.I)
_JOIN = re.compile(r'\bjoin\b', re.I)
# Action/category words carry no interest information.
_GENERIC = set(terms('create start make set up join group club special interest called named new existing online social help available'))


def handles(question):
    if _GROUP.search(question):
        return True
    return bool(_JOIN.search(question) and any(
        group.name.casefold() in question.casefold() for group in InterestGroup.objects.all()))


def answer_groups(question, user=None):
    actions = []
    if _CREATE.search(question):
        named = re.search(r'\b(?:called|named)\s+[“\"]?(.+?)[”\"]?[?.!]*$', question, re.I)
        params = {'name': named.group(1).strip(' \"“”')[:100]} if named else {}
        url = reverse('groups:create')
        if params:
            url += '?' + urlencode(params)
        return Answer('Let’s create your group. Choose “Create a group”, review its name, shared interest and description, then confirm. Sign in first if needed.',
                      intent='groups', group_actions=({'label': 'Create a group', 'url': url},))
    mine = bool(re.search(r'\bmy\s+(?:interest\s+)?groups?\b', question, re.I))
    if mine and not (user is not None and user.is_authenticated):
        return Answer('Sign in to see the groups you have joined.', intent='groups',
                      group_actions=({'label': 'Sign in', 'url': reverse('accounts:login') + '?next=' + reverse('groups:index')},))
    records = InterestGroup.objects.filter(members=user) if mine else InterestGroup.objects.all()
    groups = list(records)
    query = set() if mine else set(terms(question)) - _GENERIC
    words = {g.pk: set(terms(g.name + ' ' + g.interest + ' ' + g.description)) for g in groups}
    vocabulary = set().union(*words.values()) if words else set()
    query = correct_typos(query, vocabulary)
    ranked = sorted(((len(query & words[g.pk]), g) for g in groups), key=lambda pair: (-pair[0], pair[1].pk))
    matches = [g for score, g in ranked if not query or score / len(query) >= 0.3][:4]
    citations, lines = [], []
    for number, group in enumerate(matches, 1):
        excerpt = f'Shared interest: {group.interest}. {group.description}'
        citations.append(Citation(number, None, group.name, '', f'group-{group.pk}', excerpt))
        lines.append(f'{group.name} [{number}]\n{excerpt}')
        member = user is not None and user.is_authenticated and group.members.filter(pk=user.pk).exists()
        label = ('Open' if member else 'Review and join') + ': ' + group.name
        actions.append({'label': label, 'url': reverse('groups:detail', args=[group.pk])})
    actions.append({'label': 'Create a group', 'url': reverse('groups:create')})
    text = ('Here are matching groups from our community records. Choose a group to review its details and confirm joining.\n\n' + '\n\n'.join(lines)
            if matches else 'I couldn’t find a matching group in our community records. You can create one for your interest.')
    return Answer(text, tuple(citations), intent='groups', group_actions=tuple(actions))
