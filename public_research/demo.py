"""Explicit bounded live retrieval of three official pages; no LLM or browser calls."""

import argparse
import asyncio
import json
import re
import ssl
from pathlib import Path
from time import perf_counter

from knowledge.evidence import validate_quotes

from .policy import PublicPolicy
from .reader import PublicHTTPReader
from .session import PublicResearchSession


APPROVED_OFFICIAL_SOURCES={
    'httpx-environment':'https://www.python-httpx.org/environment_variables/',
    'httpx-timeouts':'https://www.python-httpx.org/advanced/timeouts/',
    'httpx-limits':'https://www.python-httpx.org/advanced/resource-limits/',
}
QUESTIONS=(
    ('r1','How can environment variables be ignored?'),
    ('r2','What is the default timeout?'),
    ('r3','What is the default max_connections limit?'),
    ('r4','What is the guaranteed HTTPX service-level uptime percentage?'),
)


def manual_review_excerpt(result):
    """Operator-selected source windows for review only; never passed to retrieval/ranking."""
    marker={'httpx-environment':'trust_env','httpx-timeouts':'network inactivity',
            'httpx-limits':'max_connections'}.get(result.source_id)
    if not result.success or marker is None: return None
    line=next((line for line in result.content.splitlines() if marker in line),'')
    if not line: return None
    words=list(re.finditer(r'\S+',line))
    anchor=next((i for i,w in enumerate(words) if marker.split()[0] in w.group()),0)
    if result.source_id=='httpx-environment': start,end=max(0,anchor-2),min(len(words),anchor+6)
    elif result.source_id=='httpx-timeouts': start,end=max(0,anchor-4),min(len(words),anchor+2)
    else: start,end=anchor,min(len(words),anchor+20)
    excerpt=line[words[start].start():words[end-1].end()]
    return {'source_id':result.source_id,'url':result.url,'content_hash':result.content_hash,
            'character_offset':result.content.index(line)+words[start].start(),'text':excerpt,
            'purpose':'manual source review, not an automatic answer'}


async def demonstrate(*,ssl_context=None,persist_path=None,authorize_persistence=False):
    # Trusted operator configuration; no user/model-derived destination discovery.
    policy=PublicPolicy(APPROVED_OFFICIAL_SOURCES,restrictions_reviewed=True)
    reader=PublicHTTPReader(policy,ssl_context=ssl_context)
    with PublicResearchSession(reader,persist_path=persist_path,authorize_persistence=authorize_persistence) as session:
        started=perf_counter()
        fetched,outcomes=await session.ingest()
        ingestion_seconds=perf_counter()-started
        provenance=[]
        for result,outcome in zip(fetched,outcomes):
            document=session.store.get_document(outcome.source_id)
            provenance.append({**result.model_dump(mode='json',exclude={'content'}),
                               'ingestion':outcome.model_dump(),
                               'document_version':document.version if document else None,
                               'stored_hash':document.content_hash if document else None})
        workflow=session.workflow()
        answers=[]
        excerpt_allowance={source_id:25 for source_id in APPROVED_OFFICIAL_SOURCES}
        review=[item for result in fetched if (item:=manual_review_excerpt(result)) is not None]
        for item in review: excerpt_allowance[item['source_id']]-=len(item['text'].split())
        for identifier,question in QUESTIONS:
            started=perf_counter()
            hits=session.retriever.search(question,top_k=20)
            retrieval_ms=(perf_counter()-started)*1000
            started=perf_counter()
            answer=workflow.run(question)
            workflow_ms=(perf_counter()-started)*1000
            from knowledge.evidence import prepare_context
            context=prepare_context(question,hits)
            evidence={item.citation_id:item for item in context.items}
            excerpts=[]
            for quote in answer.answer.quotes:
                item=evidence.get(quote.citation_ids[0])
                if item is None: continue
                remaining=excerpt_allowance.get(item.source_id,0)
                words=quote.text.split()
                if remaining:
                    excerpts.append({'citation_id':item.citation_id,'source_id':item.source_id,
                                     'text':' '.join(words[:remaining]),'truncated':len(words)>remaining})
                    excerpt_allowance[item.source_id]-=min(remaining,len(words))
            answers.append({'id':identifier,'question':question,'status':answer.status,'code':answer.code,
                'retrieval_ms':retrieval_ms,'workflow_ms':workflow_ms,'model_calls':answer.model_calls,
                'citation_support_valid':validate_quotes(answer.answer.quotes,context) if answer.answer.quotes else None,
                'citation_ids':[cid for quote in answer.answer.quotes for cid in quote.citation_ids],
                'sources':[ref.model_dump() for ref in answer.references],
                'candidate_sources':list(dict.fromkeys(hit.source_id for hit in hits)),
                'review_excerpts':excerpts,
                'trace':[event.model_dump() for event in answer.trace],
                'semantic_correctness':'requires manual source review; not inferred from citation validity'})
        return {'retrieval_mode':'live HTTPX (not mocked)','approved_sources':APPROVED_OFFICIAL_SOURCES,
                'ingestion_seconds':ingestion_seconds,'provenance':provenance,'questions':answers,
                'manual_review':review,
                'corpus':session.store.stats(),'persistent_corpus_authorized':persist_path is not None,
                'successful_pages':sum(result.success for result in fetched),
                'live_llm_calls':0,'model_downloads':0,'experimental_selector':False,
                'raw_documents_in_report':False}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live',action='store_true',help='Explicitly permit this fixed bounded HTTPS experiment')
    parser.add_argument('--output',type=Path,help='Explicit provenance/answer-metadata report, not raw documents')
    parser.add_argument('--ca-file',type=Path,help='Optional explicitly trusted CA bundle; TLS verification stays on')
    parser.add_argument('--persist',type=Path,help='Explicit new corpus file; existing paths are never overwritten')
    parser.add_argument('--approve-persistence',action='store_true')
    args=parser.parse_args()
    if not args.live: parser.error('Live retrieval requires --live; no network request was made')
    if bool(args.persist)!=args.approve_persistence:
        parser.error('--persist and --approve-persistence must be supplied together')
    context=ssl.create_default_context(cafile=str(args.ca_file)) if args.ca_file else None
    result=asyncio.run(demonstrate(ssl_context=context,persist_path=args.persist,
                                 authorize_persistence=args.approve_persistence))
    if args.output: args.output.write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps(result,indent=2))


if __name__=='__main__': main()
