"""Text cleanup and batching for sentence plugins, independent of Qt."""

import re

from bs4 import Comment, NavigableString, Tag

_SPACE = re.compile(r"\s+")
_NUMBER = re.compile(r"^\s*(?:\(\d+\)\s*|\[\d+\]\s*|\d+[.)]\s*|\d+\s+)")
_WATERMARK = re.compile(
    r"\[(?:https?://)?(?:www\.)?sentencedict\.com/[^\]]*\]", re.IGNORECASE
)


def sentence_text(element):
    # Joining with a space would turn '<em>word</em>,' into 'word ,'. Keep
    # original inline spacing, while treating explicit line breaks as spaces.
    chunks = []
    for node in element.descendants:
        if (
            isinstance(node, NavigableString)
            and not isinstance(node, Comment)
            and node.parent.name not in ("script", "style")
        ):
            chunks.append(str(node))
        elif isinstance(node, Tag) and node.name == "br":
            chunks.append(" ")
    return _SPACE.sub(" ", "".join(chunks)).strip()


def numbered_sentence_text(element):
    return _NUMBER.sub("", _WATERMARK.sub("", sentence_text(element))).strip()


def clean_sentences(sentences):
    # Retain the previous shortest-first ordering, with stable ties.
    return sorted(
        dict.fromkeys(
            text
            for sentence in sentences
            if (text := _SPACE.sub(" ", sentence).strip())
        ),
        key=len,
    )


def sentence_batches(sentences):
    size = yield
    position = 0
    while position < len(sentences):
        if not isinstance(size, int) or size <= 0:
            raise ValueError("Sentence batch size must be a positive integer")
        batch = sentences[position : position + size]
        position += len(batch)
        if position == len(sentences):
            return batch, ""
        size = yield batch, ""
    return [], ""
