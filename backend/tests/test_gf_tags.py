"""Tests for paper-tag parsing, vocabulary and disagreement distance."""
import pytest

from src.groupforward.tags import (
    TagContractError,
    build_vocabulary,
    differing_tags,
    parse_tags,
    tag_distance,
    tag_text,
    tags_by_id_map,
)


def test_parse_dot_tags_dedup_order_and_none():
    assert parse_tags("warm.hood.warm") == frozenset({"warm", "hood"})
    assert parse_tags("hood.warm") == parse_tags("warm.hood")
    assert parse_tags("none") == frozenset()
    assert parse_tags("") == frozenset()
    assert parse_tags(None) == frozenset()
    assert parse_tags(["warm", "warm", "hood"]) == frozenset({"warm", "hood"})
    assert tag_text(frozenset({"hood", "warm"})) == "hood.warm"
    assert tag_text(frozenset()) == "none"


@pytest.mark.parametrize("bad", ["Warm.hood", "warm-hood", "1warm", "warm..hood", "none.warm", "warm.none"])
def test_parse_rejects_bad_tag_values(bad):
    with pytest.raises(TagContractError):
        parse_tags(bad)


def test_distance_is_symmetric_difference_and_hamming():
    assert tag_distance("warm.hood", "warm.hood") == 0
    assert tag_distance("warm.hood", "warm") == 1
    assert tag_distance("warm.hood", "rain.light") == 4
    vocab = ("hood", "light", "rain", "warm")
    assert tag_distance("warm.hood", "warm", vocabulary=vocab) == 1
    assert tag_distance("warm.hood", "rain.light", vocabulary=vocab) == 4


def test_differing_tags_explains_both_sides():
    diff = differing_tags("warm.hood", "warm.fleece")
    assert diff["sample_only"] == ["hood"]
    assert diff["garment_only"] == ["fleece"]
    assert diff["differing"] == ["fleece", "hood"]


def test_vocabulary_sorted_union_and_unique_ids():
    vocab = build_vocabulary([{"a"}, {"b", "a"}])
    assert vocab == ("a", "b")
    with pytest.raises(TagContractError):
        tags_by_id_map([{"id": "x", "tags": "warm"}, {"id": "x", "tags": "hood"}])
    mapped = tags_by_id_map([{"id": "g1", "tags": "warm.hood"}])
    assert mapped["g1"] == frozenset({"warm", "hood"})
