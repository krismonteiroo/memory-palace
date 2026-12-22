"""The atrium — where you are, in one screen.

Its whole value is being short enough to read every time. So the ceiling is
enforced, not suggested, and the file is a pointer board: one line per room,
detail lives in the room. The tests pin that a command can update one line
without disturbing anything a human wrote around it.

Nothing here spells a heading the engine is supposed to read from the profile:
the sample is built from the fixture's own words, so the same assertions run
unchanged against a palace in any dialect.
"""
import pytest

from palacelib import state


def sample(p) -> str:
    """An atrium written in whatever dialect ``p`` declares."""
    a = p.atrium
    return (f"# {a.title}\n\n"
            f"## {a.now_heading}\n"
            f"Repo reshuffle done; the palace is going up.\n\n"
            f"## {a.active_heading}\n\n"
            f"{a.table.header}\n{a.table.rule}\n"
            f"| [[orchard]] | pump quoted | unblock 3 quotes |\n"
            f"| [[greenhouse]] | engine extracted | smoke-test the sweep |\n\n"
            f"## {a.archive_heading}\n{a.archive_pointer}\n")


@pytest.fixture
def text(prof):
    return sample(prof)


# --- reading ------------------------------------------------------------

def test_parses_the_opening_block_and_the_rows(prof, text):
    st = state.parse(text, prof)
    assert "the palace is going up" in st.now
    assert [r.room for r in st.rows] == ["orchard", "greenhouse"]
    assert st.rows[0].next_step == "unblock 3 quotes"


def test_round_trip_is_byte_identical(prof, text):
    assert state.render(state.parse(text, prof)) == text


def test_round_trip_keeps_sections_the_format_does_not_know(prof, text):
    odd = text + "\n## A note of mine\nanything at all\n"
    assert state.render(state.parse(odd, prof)) == odd


def test_the_same_atrium_reads_the_same_in_another_dialect(pt):
    """The header, the opening heading and the archive pointer are all
    dialect. The rows are not."""
    st = state.parse(sample(pt), pt)
    assert [r.room for r in st.rows] == ["orchard", "greenhouse"]
    assert "the palace is going up" in st.now
    assert state.render(st) == sample(pt)


def test_an_atrium_read_with_the_wrong_dialect_finds_no_table(prof, pt):
    """Not a crash, and not a silent half-read either: a header it does not
    recognise means no rows, which `palace check` then reports loudly."""
    assert state.parse(sample(pt), prof).rows == ()


# --- writing ------------------------------------------------------------

def test_upsert_updates_an_existing_row_in_place(prof, text):
    st = state.upsert(state.parse(text, prof), "orchard", "new state", "new step")
    out = state.render(st)
    assert "| [[orchard]] | new state | new step |" in out
    assert "| [[greenhouse]] | engine extracted | smoke-test the sweep |" in out
    assert out.count("[[orchard]]") == 1          # updated, not duplicated


def test_upsert_appends_an_unknown_room(prof, text):
    st = state.upsert(state.parse(text, prof), "palace", "going up", "state.py")
    assert [r.room for r in st.rows] == ["orchard", "greenhouse", "palace"]


def test_upsert_leaves_the_opening_block_and_other_text_untouched(prof, text):
    out = state.render(state.upsert(state.parse(text, prof), "orchard", "a", "b"))
    assert f"## {prof.atrium.now_heading}\nRepo reshuffle done" in out
    assert f"## {prof.atrium.archive_heading}\n{prof.atrium.archive_pointer}" in out


def test_remove_drops_a_row_and_keeps_the_rest(prof, text):
    st = state.remove(state.parse(text, prof), "orchard")
    assert [r.room for r in st.rows] == ["greenhouse"]


def test_set_now_replaces_only_that_block(prof, text):
    out = state.render(state.set_now(state.parse(text, prof), "Something else now."))
    assert "Something else now." in out
    assert "the palace is going up" not in out
    assert "| [[orchard]] |" in out


def test_pipes_in_a_row_do_not_break_the_table(prof, text):
    st = state.upsert(state.parse(text, prof), "x", "A | B", "C | D")
    out = state.render(st)
    assert state.parse(out, prof).rows[-1].status == "A | B"


# --- the ceiling --------------------------------------------------------

def test_check_accepts_a_short_state(prof, text):
    assert state.check(state.parse(text, prof), prof) == []


def test_check_flags_a_state_that_outgrew_its_screen(prof, text):
    fat = state.parse(text, prof)
    for i in range(90):
        fat = state.upsert(fat, f"room{i}", "s", "n")
    problems = state.check(fat, prof)
    assert any(str(prof.limits.state_lines) in p for p in problems)


def test_the_ceiling_comes_from_the_profile(prof, text):
    from dataclasses import replace
    strict = replace(prof, limits=replace(prof.limits, state_lines=3))
    assert any("3-line" in p for p in state.check(state.parse(text, prof), strict))


def test_check_flags_an_opening_block_that_became_an_essay(prof, text):
    st = state.set_now(state.parse(text, prof),
                       "\n".join(f"line {i}" for i in range(20)))
    assert any(prof.atrium.now_heading in p for p in state.check(st, prof))


def test_check_flags_a_row_without_a_next_step(prof, text):
    st = state.upsert(state.parse(text, prof), "stray", "stalled", "")
    assert any("stray" in p for p in state.check(st, prof))


# --- creating -----------------------------------------------------------

def test_new_state_is_valid_and_round_trips(prof):
    out = state.render(state.new(prof))
    assert state.check(state.parse(out, prof), prof) == []
    assert state.render(state.parse(out, prof)) == out


def test_a_new_atrium_speaks_the_profiles_dialect(pt):
    out = state.render(state.new(pt))
    assert out.startswith(f"# {pt.atrium.title}")
    assert pt.atrium.table.header in out
    assert pt.atrium.empty_now in out


def test_the_table_stays_under_its_own_heading_even_when_empty(prof):
    """Found by running it for real: an empty table was dropped on render, so
    the next upsert appended it at the END of the file — under the archive
    heading instead of the active one. The atrium has to keep its layout."""
    out = state.render(state.new(prof))
    header = prof.atrium.table.header
    assert header in out
    assert out.index(f"## {prof.atrium.active_heading}") < out.index(header)
    assert out.index(header) < out.index(f"## {prof.atrium.archive_heading}")


def test_seed_then_fill_keeps_the_table_in_place(prof):
    st = state.parse(state.render(state.new(prof)), prof)
    st = state.upsert(st, "orchard", prof.statuses.active, "next")
    out = state.render(st)
    assert out.index(f"## {prof.atrium.active_heading}") < out.index("| [[orchard]] |")
    assert out.index("| [[orchard]] |") < out.index(f"## {prof.atrium.archive_heading}")


def test_set_now_does_not_move_the_table(prof):
    st = state.parse(state.render(state.new(prof)), prof)
    st = state.upsert(st, "orchard", prof.statuses.active, "next")
    out = state.render(state.set_now(st, "another state"))
    assert out.index(f"## {prof.atrium.active_heading}") < \
        out.index("| [[orchard]] |") < \
        out.index(f"## {prof.atrium.archive_heading}")


def test_set_now_keeps_the_blank_line_before_the_next_heading(prof, text):
    """Found by reading the real file: strip() removed the body's trailing
    newlines, gluing the opening block straight onto the next heading."""
    out = state.render(state.set_now(state.parse(text, prof), "short"))
    assert f"short\n\n## {prof.atrium.active_heading}" in out


def test_set_now_round_trips_and_stays_parseable(prof, text):
    st = state.set_now(state.parse(text, prof), "new")
    out = state.render(st)
    assert state.parse(out, prof).now == "new"
    assert state.render(state.parse(out, prof)) == out


# --- line endings -------------------------------------------------------

def test_a_crlf_atrium_parses_and_round_trips(prof, text):
    crlf = text.replace("\n", "\r\n")
    st = state.parse(crlf, prof)
    assert [r.room for r in st.rows] == ["orchard", "greenhouse"]
    assert "the palace is going up" in st.now
    assert state.render(st) == crlf


def test_upserting_into_a_crlf_atrium_keeps_it_crlf(prof, text):
    st = state.upsert(state.parse(text.replace("\n", "\r\n"), prof),
                      "orchard", "a", "b")
    out = state.render(st)
    assert "\r\n" in out and "\n" not in out.replace("\r\n", "")
