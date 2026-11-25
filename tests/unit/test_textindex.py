"""Unit tests for autoclipper.textindex module.

Catalogued in TESTS.md §2.3 (cases 31-39).
"""

import pytest

from autoclipper.models import Sentence, Word
from autoclipper.textindex import (
    WordIndex,
    build_sentences,
)


def test_build_sentences_punctuation():
    words = [
        Word(w="Hello.", s=0.0, e=0.5),
        Word(w="How", s=0.6, e=0.8),
        Word(w="are", s=0.9, e=1.1),
        Word(w="you?", s=1.2, e=1.5),
    ]
    sents = build_sentences(words)
    assert len(sents) == 2
    assert sents[0].text == "Hello."
    assert sents[0].idx == 0
    assert sents[0].s == 0.0
    assert sents[0].e == 0.5
    assert sents[1].text == "How are you?"
    assert sents[1].idx == 1


def test_build_sentences_pause():
    words = [
        Word(w="First", s=0.0, e=0.5),
        Word(w="part", s=0.6, e=1.0),
        # 1.5s pause here
        Word(w="Second", s=2.5, e=3.0),
        Word(w="part", s=3.1, e=3.5),
    ]
    sents = build_sentences(words)
    assert len(sents) == 2
    assert sents[0].text == "First part"
    assert sents[1].text == "Second part"


def test_build_sentences_max_words():
    # 40 words with no punctuation
    words = [Word(w=f"word{i}", s=i * 0.5, e=(i * 0.5) + 0.4) for i in range(40)]
    sents = build_sentences(words)
    assert len(sents) == 2
    assert len(sents[0].text.split()) == 35
    assert len(sents[1].text.split()) == 5


def test_build_sentences_abbreviations():
    words = [
        Word(w="Mr.", s=0.0, e=0.3),
        Word(w="Smith", s=0.4, e=0.8),
        Word(w="met", s=0.9, e=1.1),
        Word(w="Dr.", s=1.2, e=1.5),
        Word(w="Jones.", s=1.6, e=2.0),
    ]
    sents = build_sentences(words)
    # Only Jones. should end the sentence
    assert len(sents) == 1
    assert sents[0].text == "Mr. Smith met Dr. Jones."


def test_build_sentences_numbers():
    words = [
        Word(w="version", s=0.0, e=0.4),
        Word(w="3.5", s=0.5, e=0.9),
        Word(w="was", s=1.0, e=1.2),
        Word(w="released.", s=1.3, e=1.8),
    ]
    sents = build_sentences(words)
    assert len(sents) == 1
    assert sents[0].text == "version 3.5 was released."


def test_word_index_slice_exact():
    words = [
        Word(w="a", s=5.0, e=6.0),
        Word(w="b", s=10.0, e=11.0),
        Word(w="c", s=15.0, e=16.0),
        Word(w="d", s=20.0, e=21.0),
    ]
    sentences = [Sentence(idx=0, s=5.0, e=21.0, text="a b c d")]
    idx = WordIndex(words, sentences)

    # slice(10.0, 20.0): words with 10.0 <= start < 20.0 -> 'b' and 'c'
    sliced = idx.slice(10.0, 20.0)
    assert [w.w for w in sliced] == ["b", "c"]


def test_word_index_slice_empty():
    words = [Word(w="a", s=0.0, e=1.0)]
    sentences = [Sentence(idx=0, s=0.0, e=1.0, text="a")]
    idx = WordIndex(words, sentences)
    assert idx.slice(50.0, 60.0) == []


def test_word_index_sentence_at():
    words = [Word(w="a", s=0.0, e=10.0), Word(w="b", s=10.0, e=20.0)]
    sentences = [
        Sentence(idx=0, s=0.0, e=10.0, text="a"),
        Sentence(idx=1, s=10.0, e=20.0, text="b"),
    ]
    idx = WordIndex(words, sentences)
    assert idx.sentence_at(5.0) == 0
    assert idx.sentence_at(15.0) == 1
    # Clamping boundaries
    assert idx.sentence_at(-5.0) == 0
    assert idx.sentence_at(30.0) == 1


def test_word_index_empty_raises():
    idx = WordIndex([], [])
    with pytest.raises(ValueError):
        idx.sentence_at(10.0)
