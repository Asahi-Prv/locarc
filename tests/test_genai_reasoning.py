"""Pure reasoning-splitter tests (no model, no RAM/VRAM).

The reasoning tags are never typed literally here: they are built from the
engine constants, so a marker change cannot silently break the tests.
"""
from app.genai_engine import _THINK_CLOSE, _THINK_OPEN, ReasoningSplitter

OPEN, CLOSE = _THINK_OPEN, _THINK_CLOSE
PARTIAL_CLOSE = CLOSE[:-2]  # closer missing its last two chars, split across chunks


def drain(parts):
    sp = ReasoningSplitter()
    r = c = ""
    for p in parts:
        dr, dc = sp.feed(p)
        r += dr
        c += dc
    fr, fc = sp.flush()
    return r + fr, c + fc


def test_plain_content_no_tags():
    r, c = drain(["Hello", " world"])
    assert (r, c) == ("", "Hello world")


def test_tagged_pair_in_one_chunk():
    r, c = drain([OPEN + "abc" + CLOSE + " def"])
    assert r == "abc"
    assert c == " def"


def test_tag_split_across_chunks():
    r, c = drain([OPEN + "ab", "c" + PARTIAL_CLOSE, "k> def"])
    assert r == "abc"
    assert c == " def"


def test_prompt_leaves_think_open():
    sp = ReasoningSplitter(start_in_reasoning=True)
    r = c = ""
    for p in ["Thinking...", " more", CLOSE + " ANSWER"]:
        dr, dc = sp.feed(p)
        r += dr
        c += dc
    assert r == "Thinking... more"
    assert c == " ANSWER"


def test_no_close_with_open_start():
    sp = ReasoningSplitter(start_in_reasoning=True)
    r, c = sp.feed("just thinking")
    assert (r, c) == ("just thinking", "")


def test_flush_holds_back_partial_close():
    sp = ReasoningSplitter(start_in_reasoning=True)
    r1, c1 = sp.feed("ab")
    assert (r1, c1) == ("ab", "")
    r2, c2 = sp.feed("c" + PARTIAL_CLOSE)
    assert (r2, c2) == ("c", "")
    r3, c3 = sp.flush()
    assert (r3, c3) == (PARTIAL_CLOSE, "")
