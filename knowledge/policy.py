"""Separate explicit storage approval; browser authorization alone is insufficient."""

from browser.async_reader import URLPolicy

from .models import Source


class StoragePolicy:
    def __init__(self, approved_sources=None):
        sources = [Source(source_id=key, url=value) for key, value in (approved_sources or {}).items()]
        self._approved = {source.source_id: source.url for source in sources}
        self.url_policy = URLPolicy(self._approved.values())

    def permits(self, source: Source):
        return self._approved.get(source.source_id) == source.url and self.url_policy.permits(source.url)
