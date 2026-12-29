"""Use the existing async reader, then independently enforce research storage grants."""

import asyncio
from datetime import datetime, timezone
from itertools import islice

from browser.async_reader import AsyncBatchReader

from .models import Chunking, IngestionResult, KnowledgeError, Source


class KnowledgeIngestor:
    def __init__(self, store, *, reader=None, chunking=None):
        self.store = store
        self.reader = reader or AsyncBatchReader(store.policy.url_policy)
        self.chunking = chunking or Chunking()

    async def ingest(self, sources):
        sources = list(islice(sources, self.store.limits.max_batch_sources + 1))
        if len(sources) > self.store.limits.max_batch_sources:
            raise KnowledgeError("ingestion_batch_limit")
        if not all(isinstance(source, Source) for source in sources):
            raise TypeError("Sources must be structured Source models")
        approved = [source for source in sources if self.store.policy.permits(source)]
        # Browser objects stay on their async event loop; only SQLite writes use to_thread.
        results = iter(await self.reader.read_batch([source.url for source in approved])) if approved else iter(())
        outcomes = []
        for source in sources:
            if not self.store.policy.permits(source):
                outcomes.append(IngestionResult(source_id=source.source_id, status="rejected", error_code="storage_not_approved"))
                continue
            result = next(results)
            if result.url != source.url:
                raise KnowledgeError("reader_result_mismatch")
            if not result.success:
                outcomes.append(IngestionResult(source_id=source.source_id, status="read_failed",
                                                error_code=result.error.code if result.error else "read_failed"))
                continue
            try:
                outcome = await asyncio.to_thread(
                    self.store.put, source, result.title, result.content,
                    retrieved_at=getattr(result,"retrieved_at",None) or datetime.now(timezone.utc), chunking=self.chunking,
                )
            except KnowledgeError as error:
                outcome = IngestionResult(source_id=source.source_id, status="rejected", error_code=error.code)
            outcomes.append(outcome)
        return outcomes
