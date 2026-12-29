"""An explicitly granted, isolated corpus: ephemeral unless persistence is authorized."""

from pathlib import Path
from tempfile import TemporaryDirectory

from knowledge.ingestion import KnowledgeIngestor
from knowledge.models import Chunking
from knowledge.policy import StoragePolicy
from knowledge.retrieval import TfidfRetriever
from knowledge.store import KnowledgeStore


class CapturedReader:
    def __init__(self,reader):
        self.reader,self.results=reader,[]

    async def read_batch(self,urls):
        self.results=await self.reader.read_batch(urls)
        return self.results


class PublicResearchSession:
    def __init__(self,reader,*,persist_path=None,authorize_persistence=False,chunking=None):
        if persist_path is not None and authorize_persistence is not True:
            raise ValueError('Persistent research storage requires explicit authorization')
        self.reader=reader
        self.persist_path=Path(persist_path) if persist_path is not None else None
        self.chunking=chunking or Chunking()
        self._temporary=None
        self.store=None
        self.retriever=None

    def __enter__(self):
        if self.store is not None: raise RuntimeError('Research session is already active')
        if self.persist_path is None:
            self._temporary=TemporaryDirectory(prefix='browsing-ai-public-')
            path=Path(self._temporary.name)/'knowledge.sqlite3'
        else:
            path=self.persist_path
            path.parent.mkdir(parents=True,exist_ok=True)
            # Exclusive creation protects all existing files, even with a race.
            try:
                with path.open('xb'): pass
            except FileExistsError:
                raise ValueError('Persistent corpus path already exists; refusing to overwrite') from None
        try:
            grants={s.source_id:s.url for s in self.reader.policy.sources}
            self.store=KnowledgeStore(path,policy=StoragePolicy(grants))
            self.retriever=TfidfRetriever(self.store)
            return self
        except BaseException:
            if self._temporary is not None: self._temporary.cleanup()
            raise

    async def ingest(self):
        if self.store is None: raise RuntimeError('Use a managed research session')
        collector=CapturedReader(self.reader)
        outcomes=await KnowledgeIngestor(self.store,reader=collector,chunking=self.chunking).ingest(self.reader.policy.sources)
        return collector.results,outcomes

    def workflow(self,*,experimental_selector=False):
        if self.retriever is None: raise RuntimeError('Use a managed research session')
        from research_workflow.graph import ResearchWorkflow
        return ResearchWorkflow(self.retriever,experimental_selector=experimental_selector)

    def __exit__(self,*args):
        self.retriever,self.store=None,None
        if self._temporary is not None: self._temporary.cleanup()
