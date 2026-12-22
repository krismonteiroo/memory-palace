"""Reading a room's snapshot as threads — declared, never guessed.

The one thing worth defending here is the refusal to infer. A parser that
sorted threads into tracks by looking for the words "Track 1" would file a
thread that never writes them under the wrong track and look certain about it.
So: no declaration, no classification — and whatever the format does not
understand comes back as prose instead of disappearing.

The sentence that names an owner is dialect. These tests therefore run the same
shape assertions through both shipped profiles, and pin that a profile with no
pattern reads no owner at all rather than falling back to someone else's words.
"""
import datetime as dt
from dataclasses import replace

import pytest

from palacelib import threads
from palacelib.profile import Ball

TODAY = dt.date(2026, 12, 3)


@pytest.fixture
def ball(prof):
    return prof.ball


def parse(text, ball, today=TODAY):
    return threads.parse_now(text, ball, today)


# --- shape -------------------------------------------------------------

def test_groups_come_from_the_headings_the_room_wrote(ball):
    gs = parse("### Track 1 · Samples\n\n**A**: one\n\n### Track 2 · R&D\n\n**B**: two",
               ball)
    assert [g.title for g in gs] == ["Track 1 · Samples", "Track 2 · R&D"]
    assert [t.title for g in gs for t in g.threads] == ["A", "B"]


def test_text_before_the_first_heading_keeps_its_own_group(ball):
    gs = parse("loose up here\n\n### Track 1\n\n**A**: one", ball)
    assert gs[0].title == "" and gs[0].prose == ("loose up here",)
    assert gs[1].title == "Track 1"


def test_a_room_with_no_headings_is_one_untitled_group(ball):
    gs = parse("Engine in its own repo, 105 tests.\n\nLedger with 0 NEW rows.", ball)
    assert len(gs) == 1 and gs[0].title == ""
    assert gs[0].threads == ()
    assert len(gs[0].prose) == 2


def test_a_paragraph_with_no_bold_lead_stays_prose(ball):
    gs = parse("### G\n\nthis is prose\n\n**Thread**: this is a card", ball)
    assert gs[0].prose == ("this is prose",)
    assert [t.title for t in gs[0].threads] == ["Thread"]


def test_bold_without_punctuation_is_not_a_lead(ball):
    """**Ten rows still held**, mid-sentence, must not open a thread just
    because it happens to start a line."""
    gs = parse("**Loose bold** and the sentence carries on normally here", ball)
    assert gs[0].threads == ()
    assert gs[0].prose


def test_leads_on_consecutive_lines_split_without_blank_lines(ball):
    """Rooms write one thread per line, no blank line between them."""
    gs = parse("**A**: one\n**B**: two\n**C**: three", ball)
    assert [t.title for t in gs[0].threads] == ["A", "B", "C"]
    assert gs[0].threads[0].body == "one"


def test_a_continuation_line_belongs_to_the_thread_above_it(ball):
    gs = parse("**A**: starts\ncarries on here\n\n**B**: another", ball)
    assert gs[0].threads[0].body == "starts\ncarries on here"


# --- the ball ----------------------------------------------------------

@pytest.mark.parametrize("text,expected", [
    ("… — ball with Me (`5D195E89 s:7`)", "you"),
    ("… ball with Dana (OK)", "Dana"),
    ("… ball with **Dana** (review and decide)", "Dana"),
    ("… waiting on Dana (`5D195E89 s:10`)", "Dana"),
    ("… ball with Dana Okoye tomorrow", "Dana Okoye"),
    ("… nobody said whose it is", ""),
])
def test_the_ball_is_read_from_the_sentence_that_names_it(ball, text, expected):
    assert parse("**A**: " + text, ball)[0].threads[0].ball == expected


def test_the_ball_is_read_in_the_other_dialect_too(pt):
    """The pt-BR pattern is the one the first palace actually wrote, so it is
    the regression case: these exact forms appear in real rooms."""
    cases = [("… — bola com o Eu (`5D195E89 s:7`)", "você"),
             ("… bola com o Ana (OK)", "Ana"),
             ("… bola com o **Ana** (revisar)", "Ana"),
             ("… bola c/ a Bruno", "Bruno"),
             ("… bola com o Ana Prado amanhã", "Ana Prado")]
    for text, expected in cases:
        assert parse("**A**: " + text, pt.ball)[0].threads[0].ball == expected


def test_a_profile_with_no_pattern_reads_no_owner_at_all(prof):
    """The honest default: a palace that never told us how it writes
    ownership gets no owner read, not someone else's grammar applied to it."""
    silent = Ball(pattern="", self_names=(), self_label="you")
    t = parse("**A**: ball with Dana", silent)[0].threads[0]
    assert t.ball == "" and t.ownerless and not t.mine


def test_the_last_ball_wins_when_a_thread_changed_hands(ball):
    t = parse("**A**: ball with Me; answered — ball with Dana", ball)[0].threads[0]
    assert t.ball == "Dana" and not t.mine


def test_blocked_is_declared_not_deduced(ball):
    assert parse("**A**: ball stuck with Dana", ball)[0].threads[0].blocked
    assert not parse("**A**: ball with Dana", ball)[0].threads[0].blocked
    assert not parse("**A**: Dana vetoed it and everything has halted",
                     ball)[0].threads[0].blocked


def test_a_thread_with_no_ball_is_ownerless_not_mine(ball):
    t = parse("**A**: text with no owner", ball)[0].threads[0]
    assert t.ownerless and not t.mine


def test_mine_is_decided_by_the_profiles_own_label(pt):
    """`mine` used to compare against a module constant. With two dialects in
    play that comparison has to be against the label this palace declares."""
    t = parse("**A**: bola com o Eu", pt.ball)[0].threads[0]
    assert t.ball == pt.ball.self_label and t.mine


# --- the last move -----------------------------------------------------

def test_the_most_recent_date_wins(ball):
    assert parse("**A**: started 22/11 and moved 02/12",
                 ball)[0].threads[0].last_move == "02/12"


def test_a_date_that_would_be_in_the_future_belongs_to_last_year(ball):
    assert parse("**A**: decided on 19/10", ball)[0].threads[0].last_move == "19/10"
    assert parse("**A**: happened on 28/12", ball)[0].threads[0].last_move == "28/12"


@pytest.mark.parametrize("text", [
    "delivery 18/03/2027",         # a full date is not a dd/mm
    "filed under `track 2/101`",   # a mail reference is not a date
    "PO Spec (30 µm / 40 mm)",     # a ratio is not a date
    "no date at all",
])
def test_what_is_not_a_date_is_not_read_as_one(ball, text):
    assert parse("**A**: " + text, ball)[0].threads[0].last_move == ""


def test_an_impossible_date_is_ignored(ball):
    assert parse("**A**: 45/99 does not exist", ball)[0].threads[0].last_move == ""


# --- the scoreboard ----------------------------------------------------

def test_the_tally_counts_what_the_cards_show(ball):
    gs = parse("### T1\n**A**: ball with Me\n**B**: ball with Dana\n"
               "**C**: no owner here\n**D**: ball stuck with Sam", ball)
    assert threads.tally(gs) == {"threads": 4, "mine": 1, "theirs": 2,
                                 "ownerless": 1, "blocked": 1}


def test_the_tally_keys_do_not_change_with_the_dialect(pt, ball):
    """Keys are the engine's; only the labels on the page are the palace's."""
    a = threads.tally(parse("**A**: ball with Dana", ball))
    b = threads.tally(parse("**A**: bola com o Ana", pt.ball))
    assert a.keys() == b.keys()
    assert a["theirs"] == b["theirs"] == 1


def test_structured_is_false_for_a_room_that_declared_nothing(ball):
    assert not threads.is_structured(parse("just running prose, no shape", ball))
    assert threads.is_structured(parse("**A**: a thread", ball))
    assert threads.is_structured(parse("### Track 1\n\njust prose", ball))


# --- nothing is lost ---------------------------------------------------

def test_every_line_survives_somewhere(ball):
    src = ("opening prose\n\n### Track 1\n\n**A**: one\ncarries on\n\n"
           "middle prose\n\n**B**: two")
    kept = []
    for g in parse(src, ball):
        kept += list(g.prose) + [t.title + t.body for t in g.threads]
    blob = " ".join(kept)
    for piece in ("opening prose", "one", "carries on", "middle prose", "two"):
        assert piece in blob
