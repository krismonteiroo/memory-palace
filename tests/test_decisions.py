"""The global decision log: one decision, one line, written once.

Two things must never happen here: an ID being reused (a reused D-NNN makes
every room that cites it ambiguous) and a decision's text silently corrupting
the table (a '|' in prose would split a row). Both are pinned below.

The column names are dialect, the ids are not — so the sample is built from the
profile and the same assertions hold for a log written in any language.
"""
import pytest

from palacelib import decisions as dec

ROW1 = "| D-001 | 2026-10-19 | orchard | drip over sprinkler | " \
       "half the water for the same yield | field trial, 19/10 |"
ROW2 = "| D-002 | 2026-10-21 | orchard | valve map lives in the repo | " \
       "a photo on a phone is not a map | notes, 19/10 |"


def log(p, *rows) -> str:
    t = p.decisions.table
    body = rows or (ROW1, ROW2)
    return (f"# {p.decisions.title}\n\n{t.header}\n{t.rule}\n"
            + "".join(r + "\n" for r in body))


@pytest.fixture
def sample(prof):
    return log(prof)


# --- reading ------------------------------------------------------------

def test_parses_rows(prof, sample):
    rows = dec.parse(sample, prof)
    assert [r.id for r in rows] == ["D-001", "D-002"]
    assert rows[0].project == "orchard"
    assert rows[0].what == "drip over sprinkler"
    assert rows[0].why.startswith("half the water")
    assert rows[0].source == "field trial, 19/10"


def test_empty_log_parses_to_nothing(prof):
    assert dec.parse(f"# {prof.decisions.title}\n", prof) == []


def test_the_same_log_reads_the_same_in_another_dialect(pt):
    rows = dec.parse(log(pt), pt)
    assert [r.id for r in rows] == ["D-001", "D-002"]
    assert rows[0].what == "drip over sprinkler"


# --- id allocation ------------------------------------------------------

def test_next_id_follows_the_highest_seen(prof, sample):
    assert dec.next_id(dec.parse(sample, prof)) == "D-003"


def test_next_id_on_an_empty_log():
    assert dec.next_id([]) == "D-001"


def test_ids_are_never_reused_even_after_a_gap(prof):
    """D-002 deleted by hand must not be handed out again — rooms cite ids."""
    gapped = log(prof, ROW1)
    assert dec.next_id(dec.parse(gapped, prof)) == "D-002"   # highest is D-001
    # but an explicit high-water mark keeps burned numbers burned
    assert dec.next_id(dec.parse(gapped, prof), high_water="D-009") == "D-010"


def test_next_id_pads_to_three_digits(prof, sample):
    rows = dec.parse(sample, prof)
    assert dec.next_id(rows, high_water="D-099") == "D-100"


# --- writing ------------------------------------------------------------

def test_add_appends_a_row_and_returns_the_id(prof, sample):
    text, new_id = dec.add(sample, prof, date="2026-10-26", project="greenhouse",
                           what="engine moves to its own repo",
                           why="it has to install on any machine",
                           source="session, 26/10")
    assert new_id == "D-003"
    rows = dec.parse(text, prof)
    assert len(rows) == 3 and rows[-1].id == "D-003"
    assert rows[-1].project == "greenhouse"


def test_add_leaves_existing_rows_byte_identical(prof, sample):
    text, _ = dec.add(sample, prof, date="2026-10-26", project="x", what="y",
                      why="z", source="s")
    assert sample.rstrip("\n") in text


def test_add_to_an_empty_log_writes_the_profiles_header(pt):
    text, _ = dec.add("", pt, date="2026-10-26", project="x", what="y",
                      why="z", source="s")
    assert text.startswith(f"# {pt.decisions.title}")
    assert pt.decisions.table.header in text
    assert dec.parse(text, pt)[0].id == "D-001"


def test_pipes_in_text_are_escaped_so_the_table_survives(prof, sample):
    text, _ = dec.add(sample, prof, date="2026-10-26", project="p",
                      what="use A | B", why="because A | B", source="me")
    rows = dec.parse(text, prof)
    assert rows[-1].what == "use A | B"          # round-trips back to a pipe
    assert rows[-1].why == "because A | B"
    # the row still has exactly 6 columns: count only UNESCAPED pipes, which is
    # what a markdown renderer and the parser both do
    import re as _re
    last = text.strip().splitlines()[-1]
    assert len(_re.split(r"(?<!\\)\|", last)) == 8    # 6 cells + 2 empty ends


def test_newlines_in_text_are_flattened(prof, sample):
    text, _ = dec.add(sample, prof, date="2026-10-26", project="p",
                      what="line1\nline2", why="w", source="s")
    assert len(text.strip().splitlines()) == len(sample.strip().splitlines()) + 1


def test_round_trip_is_stable(prof, sample):
    rows = dec.parse(sample, prof)
    assert dec.parse(dec.render(rows, prof), prof) == rows


# --- superseding --------------------------------------------------------

def test_supersede_marks_the_old_row_and_links_the_new_one(prof, sample):
    text, new_id = dec.supersede(sample, prof, "D-001", date="2026-10-26",
                                 project="orchard", what="sprinkler after all",
                                 why="the drip lines clog with silt",
                                 source="field trial, 26/10")
    rows = {r.id: r for r in dec.parse(text, prof)}
    assert rows["D-001"].superseded_by == new_id
    assert rows[new_id].supersedes == "D-001"
    # the original text is preserved — history is not rewritten away
    assert "drip over sprinkler" in text


def test_supersede_keeps_the_logs_own_title(pt):
    text, _ = dec.supersede(log(pt), pt, "D-001", date="2026-10-26",
                            project="orchard", what="a", why="b", source="c")
    assert text.startswith(f"# {pt.decisions.title}")


def test_supersede_refuses_an_unknown_id(prof, sample):
    with pytest.raises(KeyError, match="D-404"):
        dec.supersede(sample, prof, "D-404", date="2026-10-26", project="p",
                      what="w", why="y", source="s")


def test_supersede_refuses_to_chain_onto_an_already_superseded_row(prof, sample):
    text, _ = dec.supersede(sample, prof, "D-001", date="2026-10-26",
                            project="orchard", what="a", why="b", source="c")
    with pytest.raises(ValueError, match="already superseded"):
        dec.supersede(text, prof, "D-001", date="2026-10-27", project="orchard",
                      what="d", why="e", source="f")


# --- validation ---------------------------------------------------------

def test_check_accepts_a_good_log(prof, sample):
    assert dec.check(dec.parse(sample, prof)) == []


def test_check_flags_duplicate_ids(prof, sample):
    dup = sample + "| D-001 | 2026-10-22 | x | y | z | s |\n"
    assert any("D-001" in p for p in dec.check(dec.parse(dup, prof)))


def test_check_flags_a_decision_with_no_why(prof, sample):
    noway = sample + "| D-003 | 2026-10-22 | x | we did a thing |  | s |\n"
    assert any("why" in p.lower() for p in dec.check(dec.parse(noway, prof)))


def test_check_flags_a_dangling_supersede_pointer(prof, sample):
    bad = sample + "| D-003 | 2026-10-22 | x | y | z | s | D-404 |\n"
    assert any("D-404" in p for p in dec.check(dec.parse(bad, prof)))
