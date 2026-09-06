"""Wordle word-bank and guess-validation tests."""

from utils.wordle_words import (
    WORDLE_ANSWERS,
    WORDLE_VALID_GUESSES,
    is_valid_guess,
)


def test_answers_are_unique_and_well_formed():
    assert len(WORDLE_ANSWERS) == len(set(WORDLE_ANSWERS))
    assert all(len(w) == 5 and w.isalpha() and w.isupper() for w in WORDLE_ANSWERS)


def test_every_answer_is_an_accepted_guess():
    # The daily word must always be a legal guess.
    assert all(a in WORDLE_VALID_GUESSES for a in WORDLE_ANSWERS)


def test_guess_list_is_much_larger_than_answers():
    # Real Wordle accepts far more words than it ever uses as answers.
    assert len(WORDLE_VALID_GUESSES) > len(WORDLE_ANSWERS) * 5


def test_real_words_accepted():
    for w in ("CRANE", "slate", "Adieu", "about", "pizza"):
        assert is_valid_guess(w), w


def test_junk_rejected():
    for w in ("XYZAB", "QWERT", "ZZZZZ", "ABCDE"):
        assert not is_valid_guess(w), w


def test_validation_normalizes_case_and_whitespace():
    assert is_valid_guess("  crane  ")
    assert is_valid_guess("CRANE")
