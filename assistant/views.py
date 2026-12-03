import logging
from dataclasses import asdict
from django.http import JsonResponse
from django.shortcuts import render
from django.views.decorators.http import require_http_methods, require_POST
from monitoring.models import QueryLog
from monitoring.services import timed_answer
from . import program_list
from .forms import QuestionForm
from .rag import answer_question

logger = logging.getLogger(__name__)


def _respond(request, question, channel):
    """Answer a question, or show or clear the list of programs suggested so far."""
    from groups.chat import handles, answer_groups
    kind = program_list.request_type(question)
    if kind == 'clear':
        program_list.forget(request.session)
        return timed_answer(program_list.cleared_answer, question, channel)
    if kind == 'list':
        return timed_answer(program_list.list_answer, question, channel,
                            document_ids=program_list.saved(request.session))
    if handles(question):
        return timed_answer(answer_groups, question, channel, user=request.user)
    answer = timed_answer(answer_question, question, channel, user=request.user)
    program_list.remember(request.session, answer)
    return answer


@require_http_methods(['GET', 'POST'])
def chat(request):
    initial = {'question': request.GET.get('question', '')[:1000]}
    form = QuestionForm(request.POST if request.method == 'POST' else None, initial=initial)
    answer = None
    question = ''
    if request.method == 'POST' and form.is_valid():
        question = form.cleaned_data['question']
        try:
            answer = _respond(request, question, QueryLog.PAGE)
        except Exception:
            logger.exception('Question answering failed')
            form.add_error(None, 'We could not answer right now. Please try again shortly.')
    return render(request, 'assistant/chat.html', {
        'title': 'Your assistant', 'form': form, 'answer': answer, 'question': question})


@require_POST
def ask(request):
    """The popup and full-page chat share this stateless, CSRF-protected endpoint."""
    form = QuestionForm(request.POST)
    if not form.is_valid():
        return JsonResponse({'error': 'Enter a question between 1 and 1,000 characters.'}, status=400)
    try:
        answer = _respond(request, form.cleaned_data['question'], QueryLog.POPUP)
    except Exception:
        logger.exception('Question answering failed')
        return JsonResponse({'error': 'We could not answer right now. Please try again shortly.'}, status=503)
    return JsonResponse(asdict(answer))

