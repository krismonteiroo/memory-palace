"""Editing ~/.claude/CLAUDE.md — the file every session loads.

Get this wrong and nothing works anywhere, so the contract is narrow: the
palace owns one delimited block and never touches a byte outside it. Install
is idempotent, removal is exact, and `remove(install(t)) == t` is what makes
"you can uninstall this" a provable claim rather than a hopeful one.
"""
import pytest

from palacelib import globalmd

#: somebody's own file, with their own conventions and their own
#: import. None of it is ours, and all of it has to survive untouched.
ORIGINAL = """# My instructions

Always answer in English, and run the tests before saying something works.

@~/notes/conventions.md
"""

BLOCK = "## Memory palace\n\nRead `STATE.md` first.\n"


# --- install ------------------------------------------------------------

def test_install_appends_a_delimited_block():
    out = globalmd.install(ORIGINAL, BLOCK)
    assert globalmd.START in out and globalmd.END in out
    assert "Read `STATE.md` first." in out


def test_install_preserves_every_original_byte():
    out = globalmd.install(ORIGINAL, BLOCK)
    assert out.startswith(ORIGINAL.rstrip("\n"))
    assert "@~/notes/conventions.md" in out


def test_install_is_idempotent():
    once = globalmd.install(ORIGINAL, BLOCK)
    twice = globalmd.install(once, BLOCK)
    assert once == twice
    assert twice.count(globalmd.START) == 1


def test_installing_a_new_block_replaces_the_old_one():
    once = globalmd.install(ORIGINAL, BLOCK)
    updated = globalmd.install(once, "## Memory palace\n\nsomething else.\n")
    assert "something else." in updated
    assert "Read `STATE.md` first." not in updated
    assert updated.count(globalmd.START) == 1


# --- removal: the rollback has to be exact ------------------------------

def test_remove_restores_the_original_byte_for_byte():
    assert globalmd.remove(globalmd.install(ORIGINAL, BLOCK)) == ORIGINAL


def test_remove_is_a_no_op_when_there_is_no_block():
    assert globalmd.remove(ORIGINAL) == ORIGINAL


def test_round_trip_survives_a_file_that_ends_without_a_newline():
    src = ORIGINAL.rstrip("\n")
    assert globalmd.remove(globalmd.install(src, BLOCK)) == src


def test_round_trip_survives_content_after_the_block():
    """Someone may add their own text below ours; removal must not eat it."""
    out = globalmd.install(ORIGINAL, BLOCK) + "\n## Minha nota\nalgo meu\n"
    restored = globalmd.remove(out)
    assert "## Minha nota" in restored and "algo meu" in restored
    assert globalmd.START not in restored


def test_has_block_reports_presence():
    assert not globalmd.has_block(ORIGINAL)
    assert globalmd.has_block(globalmd.install(ORIGINAL, BLOCK))


# --- the rendered block -------------------------------------------------

def test_render_points_at_the_real_palace_paths(tmp_path):
    text = globalmd.render_block(home=tmp_path / "memory-palace")
    assert "STATE.md" in text
    assert "palace/rooms" in text
    assert "02__palace.py" in text


def test_render_carries_the_birth_threshold():
    """K2: without it, a session outside the repo has no rule for a project
    that is born from a folder or a conversation."""
    text = globalmd.render_block(home="/x")
    for clue in ("segunda sessão", "repo próprio", "fato durável", "ignored.txt"):
        assert clue in text, clue


def test_render_refuses_to_be_silently_huge():
    """It loads in EVERY session; an essay here is a tax on all of them."""
    text = globalmd.render_block(home="/x")
    assert len(text.splitlines()) <= globalmd.MAX_BLOCK_LINES


def test_installed_block_round_trips_with_the_real_renderer():
    out = globalmd.install(ORIGINAL, globalmd.render_block(home="/x"))
    assert globalmd.remove(out) == ORIGINAL
