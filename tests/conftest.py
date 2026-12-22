"""Fixtures every test module shares.

The suite used to build palaces out of one real project's vocabulary — rooms
named after actual projects, decisions quoting colleagues. That made the tests a
second copy of private content and tied them to one dialect at the same time.
They now run against the demo palace's invented words, through the profile,
like any other palace would.
"""
import pathlib

import pytest

from palacelib import profile as profile_mod


@pytest.fixture(autouse=True)
def sandboxed_home(tmp_path, monkeypatch):
    """Every test gets a home directory of its own.

    `palace install` defaults its skills destination to `~/.claude/skills`, and
    a test that called it without `--skills-to` was copying into the real one on
    every run — quietly editing the machine the suite is supposed to be
    describing. Autouse, because the next default path someone adds will have
    the same problem and nobody will think to opt in.

    `anchor.DEFAULT_CONFIG` is read at import time, so it is pinned separately;
    a test that wants the default config path asks for it explicitly.
    """
    fake = tmp_path / "home"
    fake.mkdir(parents=True, exist_ok=True)
    # deliberately empty: a target that asks "is this host on the machine?"
    # must be able to get "no" for an answer inside the sandbox too
    monkeypatch.setattr(pathlib.Path, "home", classmethod(lambda cls: fake))
    monkeypatch.setenv("HOME", str(fake))
    monkeypatch.setenv("USERPROFILE", str(fake))
    monkeypatch.setattr("palacelib.anchor.DEFAULT_CONFIG",
                        fake / ".claude" / "palace.json")
    return fake


@pytest.fixture
def prof():
    """The default (English) dialect — what a fresh palace speaks."""
    return profile_mod.builtin("en")


@pytest.fixture
def pt():
    """The pt-BR dialect, kept because it is the parity case: it reproduces the
    constants that used to be hardcoded in the engine."""
    return profile_mod.builtin("pt-BR")


@pytest.fixture
def plan(prof):
    return prof.floor_plan
