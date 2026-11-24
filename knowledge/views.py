import logging
from django.contrib import messages
from django.contrib.admin.views.decorators import staff_member_required
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods
from .ingestion import IngestionError
from .models import Source, Document, Chunk, WebCandidate
from .pipeline import clear_knowledge_base, reload_knowledge_base
from . import web_search

logger = logging.getLogger(__name__)


@staff_member_required
@require_http_methods(['GET', 'POST'])
def manage(request):
    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'clear':
            clear(request)
        elif action == 'reload':
            reload(request)
        elif action in ('approve', 'reject', 'reopen'):
            review(request, action)
        else:
            messages.error(request, 'Unknown action.')
        return redirect('knowledge:manage')
    sources = Source.objects.annotate(document_count=Count('documents')).order_by('method', 'location')
    return render(request, "knowledge/manage.html", {
        "title": "Knowledge base", "sources": sources,
        "document_count": Document.objects.count(), "chunk_count": Chunk.objects.count(),
        "web_search_enabled": web_search.enabled(),
        "pending": WebCandidate.objects.filter(status=WebCandidate.PENDING).order_by('-times_used', '-found_at'),
        "reviewed": WebCandidate.objects.exclude(status=WebCandidate.PENDING).order_by('-reviewed_at')[:20]})


def review(request, action):
    candidate = get_object_or_404(WebCandidate, pk=request.POST.get('candidate'))
    if action == 'approve':
        try:
            web_search.approve(candidate, request.user)
        except ValueError as exc:
            messages.error(request, f'Could not add "{candidate.title}": {exc}')
            return
        messages.success(request, f'Added "{candidate.title}" to the knowledge base.')
    elif action == 'reject':
        web_search.reject(candidate, request.user)
        messages.success(request, f'Rejected "{candidate.title}". The assistant will not use it again.')
    else:
        web_search.reopen(candidate)
        messages.success(request, f'Moved "{candidate.title}" back to waiting for review.')
    logger.info('Web page %s: %s by %s', candidate.url, action, request.user)


def clear(request):
    if request.POST.get('confirm') != 'yes':
        messages.error(request, 'Tick the confirmation box to clear the knowledge base.')
        return
    documents = Document.objects.count()
    if request.POST.get('forget_sources') == 'yes':
        Source.objects.all().delete()
        messages.success(request, f'Cleared {documents} documents and removed all sources.')
    else:
        clear_knowledge_base()
        messages.success(request, f'Cleared {documents} documents. Sources are kept, so you can reload them.')
    logger.info('Knowledge base cleared by %s', request.user)


def reload(request):
    if not Source.objects.exists():
        messages.error(request, 'There are no sources to reload. Add one with the ingest command first.')
        return
    try:
        count = reload_knowledge_base()
    except (IngestionError, OSError) as exc:
        logger.exception('Knowledge base reload failed')
        messages.error(request, f'Reload failed, so the existing documents were kept: {exc}')
        return
    messages.success(request, f'Reloaded {count} documents from {Source.objects.count()} sources.')
    logger.info('Knowledge base reloaded by %s', request.user)
