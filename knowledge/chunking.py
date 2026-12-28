"""Deterministic whitespace-word windows with original character offsets."""

import hashlib
import re
import unicodedata

from .models import Chunk, Chunking, KnowledgeError


def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def normalize(text):
    return unicodedata.normalize("NFC", text.replace("\r\n", "\n").replace("\r", "\n")).strip()


def make_chunks(content, document_id, version, config: Chunking, max_chunks=1000):
    words = list(re.finditer(r"\S+", content))
    if not words:
        raise KnowledgeError("empty_document")
    step = config.size_words - config.overlap_words
    count = 1 + max(0, (len(words) - config.size_words + step - 1) // step)
    if count > max_chunks:
        raise KnowledgeError("document_chunk_limit")
    chunks = []
    for start in range(0, len(words), step):
        end = min(start + config.size_words, len(words))
        char_start, char_end = words[start].start(), words[end - 1].end()
        text = content[char_start:char_end]
        position = len(chunks)
        content_hash = digest(text)
        chunks.append(Chunk(
            chunk_id=digest(f"{document_id}:{version}:{position}:{content_hash}"),
            document_id=document_id, version=version, position=position,
            word_start=start, word_end=end, char_start=char_start, char_end=char_end,
            content_hash=content_hash, text=text,
        ))
        if end == len(words):
            break
    return chunks
