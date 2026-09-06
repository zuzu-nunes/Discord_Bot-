"""Validation tests for the Hangman word banks."""

from utils.words import EASY_WORDS, MEDIUM_WORDS, HARD_WORDS


def _assert_word_bank(words: list[str], *, min_count: int, min_length: int, max_length: int | None = None):
    assert len(words) >= min_count
    assert len(words) == len(set(words))
    assert all(word.isalpha() for word in words)
    assert all(word == word.upper() for word in words)
    assert all(len(word) >= min_length for word in words)
    if max_length is not None:
        assert all(len(word) <= max_length for word in words)


def test_easy_words_are_curated_for_short_common_words():
    _assert_word_bank(EASY_WORDS, min_count=400, min_length=7, max_length=8)


def test_medium_words_are_curated_for_mid_length_words():
    _assert_word_bank(MEDIUM_WORDS, min_count=400, min_length=9, max_length=11)


def test_hard_words_are_curated_for_long_words():
    _assert_word_bank(HARD_WORDS, min_count=400, min_length=12)


def test_word_banks_exclude_offensive_terms():
    for bank in (EASY_WORDS, MEDIUM_WORDS, HARD_WORDS):
        for word in bank:
            assert "FUCK" not in word
            assert "SHIT" not in word
            assert "BITCH" not in word


def test_word_banks_include_common_examples():
    assert "BECAUSE" in EASY_WORDS
    assert "SOMETHING" in MEDIUM_WORDS
    assert "RELATIONSHIP" in HARD_WORDS

