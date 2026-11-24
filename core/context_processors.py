from knowledge.web_search import enabled


def web_search(request):
    """Lets every page say when questions may be sent to web search."""
    return {'web_search_enabled': enabled()}
