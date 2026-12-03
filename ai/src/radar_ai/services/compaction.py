"""Lossless de-duplication and bounded truncation of evidence before a call.

The request itself is never modified: quotes are still verified against the
complete fragments supplied by the worker.
"""
import json

FLOOR = 600
MARKER = "\n[... {} characters omitted ...]"
BREAKS = ("\n\n", "\n", ". ", "! ", "? ", "; ", " ")


def dedupe(evidence, *, keep_every_record=False):
    """Drop fragments whose model-visible content repeats an earlier fragment.

    Text and document dates must be identical; only identifiers and fetch time
    may differ. With keep_every_record a record never loses its last fragment.
    """
    kept, seen, records = [], set(), set()
    for item in evidence:
        key = (item.text, item.published_at, item.updated_at)
        if key in seen and (not keep_every_record or item.source_record_id in records):
            continue
        seen.add(key)
        records.add(item.source_record_id)
        kept.append(item)
    return kept, len(evidence) - len(kept)


def encoded(text):
    return len(json.dumps(text, ensure_ascii=False).encode()) - 2


def shorten(text, cap):
    """Longest prefix within cap encoded bytes, cut at a paragraph boundary."""
    room = cap - encoded(MARKER.format(len(text)))
    low, high = 0, len(text)
    while low < high:
        middle = (low + high + 1) // 2
        if encoded(text[:middle]) <= room:
            low = middle
        else:
            high = middle - 1
    head = text[:low]
    for mark in BREAKS:
        index = head.rfind(mark)
        if index >= low // 2:
            head = head[: index + len(mark)]
            break
    head = head.rstrip()
    return head + MARKER.format(len(text) - len(head))


def fit(evidence, render, limit):
    """Shorten the longest fragments until render(evidence) fits limit bytes.

    Returns (evidence, shortened count) or None when the fragments cannot be
    kept meaningful within the limit.
    """
    sizes = [encoded(item.text) for item in evidence]
    budget = limit - (len(render(evidence).encode()) - sum(sizes))
    order = sorted(range(len(evidence)), key=lambda i: (sizes[i], i))
    cap = None
    for position, index in enumerate(order):
        share = budget // (len(order) - position)
        if sizes[index] > share:
            cap = share
            break
        budget -= sizes[index]
    if cap is None:
        return evidence, 0
    if cap < FLOOR:
        return None
    result = [
        item.model_copy(update={"text": shorten(item.text, cap)}) if size > cap else item
        for item, size in zip(evidence, sizes)
    ]
    if len(render(result).encode()) > limit:
        return None
    return result, sum(size > cap for size in sizes)
