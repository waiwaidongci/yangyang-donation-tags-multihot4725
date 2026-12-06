"""Paper-tag vocabulary, bit vectors and pairwise tag disagreement.

Paper tags are dot-delimited attribute names (``warm.hood``); the single value
``none`` means no attributes.  Within one card repeated tags count once, exactly
as in :mod:`src.domain.algorithm`.  When tags are corrected ("纸签会补正") the
planning layer always reads the *current* tag sets; the original draft keeps the
tag string it carried when it was written and is never mutated.

The cost of pairing a garment with the sample of its group is the number of tag
assignments on which the two paper tags differ, i.e. the symmetric-difference
size of the two tag sets (equivalently the Hamming distance of their bitset over
the deterministic sorted vocabulary).
"""
from __future__ import annotations

import re
from collections.abc import Iterable, Mapping, Sequence

TAG_NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")
NONE = "none"


class TagContractError(ValueError):
    """Raised when a paper-tag value violates the dot-tag contract."""


def parse_tags(raw: object) -> frozenset[str]:
    """Parse a dot-delimited tag string (or an iterable of names) into a set.

    ``None``, an empty string and the sole value ``none`` all mean "no tags".
    Duplicate parts are deduplicated.  ``none`` may not appear together with
    real tag names and every name must match ``[a-z][a-z0-9_]*``.
    """
    if raw is None:
        return frozenset()
    if isinstance(raw, str):
        text = raw.strip()
        if text == "" or text == NONE:
            return frozenset()
        parts = text.split(".")
    elif isinstance(raw, (set, frozenset, list, tuple)):
        parts = [str(part).strip() for part in raw]
        if any(part == NONE for part in parts):
            return frozenset()
    else:
        raise TagContractError(f"Unsupported tag value: {raw!r}")
    tags: set[str] = set()
    for part in parts:
        if part == NONE:
            raise TagContractError("The value 'none' may only appear as the single tag.")
        if not TAG_NAME_RE.fullmatch(part):
            raise TagContractError(
                "Use dot-delimited tag names matching [a-z][a-z0-9_]* or the single value 'none'."
            )
        tags.add(part)
    return frozenset(tags)


def tag_text(tags: Iterable[str]) -> str:
    """Canonical dot-delimited rendering of a tag set (sorted, ``none`` empty)."""
    ordered = sorted(tags)
    return ".".join(ordered) if ordered else NONE


def build_vocabulary(tag_sets: Iterable[Iterable[str]]) -> tuple[str, ...]:
    """Sorted union of every tag name seen; the deterministic bit order."""
    vocabulary: set[str] = set()
    for tags in tag_sets:
        vocabulary.update(tags)
    return tuple(sorted(vocabulary))


def encode_bits(tags: Iterable[str], vocabulary: Sequence[str] = ()) -> int:
    """Encode a tag set as an integer bitmask; bit ``i`` is ``vocabulary[i]``."""
    mask = 0
    for index, name in enumerate(vocabulary):
        if name in tags:
            mask |= 1 << index
    return mask


def bits_for(tags: Iterable[str], vocabulary: Sequence[str]) -> int:
    return encode_bits(tags, vocabulary)


def tag_distance(left: object, right: object, vocabulary: Sequence[str] | None = None) -> int:
    """Number of differing tag assignments between two paper tags.

    With a shared ``vocabulary`` this is the Hamming distance of the encoded
    bitsets; without one it is the symmetric-difference size of the sets, which
    is the same count because every tag name is its own bit.
    """
    left_tags = parse_tags(left) if not isinstance(left, (frozenset, set)) else frozenset(left)
    right_tags = parse_tags(right) if not isinstance(right, (frozenset, set)) else frozenset(right)
    if vocabulary is None:
        return len(left_tags ^ right_tags)
    left_mask = encode_bits(left_tags, vocabulary)
    right_mask = encode_bits(right_tags, vocabulary)
    return (left_mask ^ right_mask).bit_count()


def differing_tags(sample_tags: object, member_tags: object) -> dict[str, list[str]]:
    """Explain a mismatch: tags only on the sample and tags only on the garment."""
    sample = parse_tags(sample_tags) if not isinstance(sample_tags, frozenset) else sample_tags
    member = parse_tags(member_tags) if not isinstance(member_tags, frozenset) else member_tags
    return {
        "sample_only": sorted(sample - member),
        "garment_only": sorted(member - sample),
        "differing": sorted(sample ^ member),
    }


def tags_by_id_map(garments: Iterable[Mapping]) -> dict[str, frozenset[str]]:
    """Build ``garment_id -> current tag set`` from card-like rows."""
    result: dict[str, frozenset[str]] = {}
    for garment in garments:
        garment_id = garment["id"]
        if garment_id in result:
            raise TagContractError(f"Duplicate garment id in batch: {garment_id}")
        result[garment_id] = parse_tags(garment.get("tags", NONE))
    return result
