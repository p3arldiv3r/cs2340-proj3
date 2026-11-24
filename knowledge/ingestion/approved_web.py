"""Ingestion method 3: web pages that staff approved from web search.

Reads the text staff reviewed (stored on the WebCandidate) instead of fetching
the page again, so reloading never changes what was approved and works on
hosts that block most outgoing requests.
"""

from .base import IngestionError, Ingestor, RawDocument


class ApprovedWebIngestor(Ingestor):
    method = "web_search"

    def fetch(self, location):
        from knowledge.models import WebCandidate
        try:
            candidate = WebCandidate.objects.get(url=location, status=WebCandidate.APPROVED)
        except WebCandidate.DoesNotExist:
            raise IngestionError(f"{location} is no longer an approved web page.")
        yield RawDocument(title=candidate.title, text=candidate.text, method=self.method,
                          location=location, external_id=location, metadata={"url": location})
