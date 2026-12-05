"""Web search fallback (Tavily) for questions our own sources can't answer.

A page found here answers the question straight away, labeled as unreviewed,
and is queued as a WebCandidate. Staff approve it to add it to the knowledge
base, or reject it so it is never used again. Nothing found here joins the
knowledge base without that review.
"""
import json
import logging
import re
from urllib.error import URLError
from urllib.request import Request, urlopen
from urllib.parse import urlsplit
from django.conf import settings
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from .ingestion import RawDocument
from .models import Chunk, Document, Source, WebCandidate
from .pipeline import save_document
from .preprocessing import clean_text, preprocess
from .retrieval import Passage, terms

logger = logging.getLogger(__name__)

TAVILY_URL = 'https://api.tavily.com/search'
APPROVED_METHOD = 'web_search'


def enabled():
    return bool(getattr(settings, 'TAVILY_API_KEY', ''))


def _tavily(question):
    body = {'query': question, 'max_results': 5, 'search_depth': 'basic', 'include_raw_content': 'text'}
    if settings.TAVILY_DOMAINS:
        body['include_domains'] = list(settings.TAVILY_DOMAINS)
    request = Request(TAVILY_URL, data=json.dumps(body).encode(), method='POST', headers={
        'Authorization': f'Bearer {settings.TAVILY_API_KEY}', 'Content-Type': 'application/json'})
    with urlopen(request, timeout=settings.TAVILY_TIMEOUT_SECONDS) as response:
        return json.load(response).get('results') or []


def search_web(question, top_k=2):
    """Passages from the best matching web pages. They are not saved."""
    if not enabled():
        return []
    try:
        results = _tavily(question)
    except (URLError, OSError, ValueError):
        # A failed search must never break the chat; it just finds nothing.
        logger.warning('Web search failed', exc_info=True)
        return []
    known = set(Source.objects.filter(method__in=['web', APPROVED_METHOD]).values_list('location', flat=True))
    rejected = set(WebCandidate.objects.filter(status=WebCandidate.REJECTED).values_list('url', flat=True))
    query = set(terms(question))
    passages = []
    for result in results:
        url = str(result.get('url') or '')
        if not url.startswith(('https://', 'http://')) or url in known or url in rejected:
            continue
        chunks = preprocess(str(result.get('raw_content') or result.get('content') or ''))
        if not chunks:
            continue
        # Tavily's "content" holds the passages most related to the question,
        # separated by "[...]"; the page's full text often opens with menus.
        # Prefer those passages, and fall back to the full text.
        focused = '\n\n'.join(piece for piece in (clean_text(p) for p in str(result.get('content') or '').split('[...]')) if piece)
        best = max([focused] + chunks, key=lambda chunk: len(query & set(terms(chunk))))
        score = len(query & set(terms(best)))
        if not score:
            continue
        title = _readable_title(str(result.get('title') or ''), url)
        # Unsaved records, shaped like our own, so answers are built the same way.
        source = Source(method=APPROVED_METHOD, location=url)
        document = Document(source=source, external_id=url, title=title[:500],
                            text='\n\n'.join(chunks), metadata={'url': url})
        passages.append(Passage(Chunk(document=document, position=0, text=best), score))
    passages.sort(key=lambda passage: -passage.score)
    return passages[:top_k]


def _readable_title(title, url):
    """"Sleeping Well | Cancer Survivors | CDC" -> "Sleeping Well (cdc.gov)"."""
    title = clean_text(title)
    page = re.split(r'\s+[|–—]\s+|\s+-\s+', title)[0].strip()
    site = urlsplit(url).hostname or ''
    site = site[4:] if site.startswith('www.') else site
    if len(page) < 4:
        page = title or site
    return f'{page} ({site})' if site else page


def queue_for_review(passages, cited_urls):
    """Add each web page the answer cited to the staff review queue."""
    for passage in passages:
        document = passage.chunk.document
        if document.external_id not in cited_urls:
            continue
        candidate, created = WebCandidate.objects.get_or_create(
            url=document.external_id, defaults={'title': document.title, 'text': document.text})
        if not created and candidate.status == WebCandidate.PENDING:
            WebCandidate.objects.filter(pk=candidate.pk).update(times_used=F('times_used') + 1)


def approve(candidate, user):
    """Add the reviewed text to the knowledge base as its own source."""
    chunks = preprocess(candidate.text)
    if not chunks:
        raise ValueError('This page has no usable text left after cleaning.')
    with transaction.atomic():
        source, _ = Source.objects.get_or_create(method=APPROVED_METHOD, location=candidate.url)
        source.documents.all().delete()
        save_document(source, RawDocument(title=candidate.title, text=candidate.text, method=APPROVED_METHOD,
                                          location=candidate.url, external_id=candidate.url,
                                          metadata={'url': candidate.url}), chunks)
        _review(candidate, WebCandidate.APPROVED, user)


def reject(candidate, user):
    with transaction.atomic():
        Source.objects.filter(method=APPROVED_METHOD, location=candidate.url).delete()
        _review(candidate, WebCandidate.REJECTED, user)


def reopen(candidate):
    """Undo a review: take the page back out of the knowledge base and queue it again."""
    with transaction.atomic():
        Source.objects.filter(method=APPROVED_METHOD, location=candidate.url).delete()
        candidate.status, candidate.reviewed_at, candidate.reviewed_by = WebCandidate.PENDING, None, None
        candidate.save()


def _review(candidate, status, user):
    candidate.status, candidate.reviewed_at, candidate.reviewed_by = status, timezone.now(), user
    candidate.save()
