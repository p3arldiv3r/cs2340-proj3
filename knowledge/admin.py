from django.contrib import admin
from .models import Source, Document, Chunk, WebCandidate
admin.site.register(Source)
admin.site.register(Document)
admin.site.register(Chunk)
admin.site.register(WebCandidate)
