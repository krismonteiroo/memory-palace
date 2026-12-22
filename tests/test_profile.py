"""The profile: the dialect a palace speaks.

The load-bearing test in this module is `test_pt_br_reproduces_the_constants_
the_engine_used_to_hold`. Those literals are not a translation someone liked
the look of — they are the exact values that were compiled into the engine
before the vocabulary was lifted out, copied here once and never again. If a
future edit "tidies" one of them, an existing palace silently stops parsing,
and this test is the only thing standing between that edit and twelve rooms.

Everything else here is about tolerance: a palace that declares less than we
expect, or more, must still open.
"""
import pytest

from palacelib import profile as pf


# --- what ships ---------------------------------------------------------

def test_both_dialects_ship_and_load():
    assert set(pf.shipped()) >= {"en", "pt-BR"}
    for name in pf.shipped():
        assert pf.builtin(name).language == name


def test_an_unknown_builtin_names_the_ones_that_exist():
    with pytest.raises(pf.ProfileError, match="shipped"):
        pf.builtin("klingon")


# --- the parity guarantee ----------------------------------------------

#: The engine's pre-refactor constants, verbatim. Do not "improve" these.
#: `self_names` is deliberately absent: who "you" is was never dialect, it was
#: one person, and a shipped profile naming them would travel to every clone.
LEGACY = {
    "floor_plan": ("Agora", "Porta", "Estante do estado", "Decisões",
                   "Pessoas", "Armadilhas", "Corredores"),
    "statuses": ("ativo", "dormente", "encerrado"),
    "room_lines": 150,
    "state_lines": 80,
    "now_lines": 8,
    "state_header": "| Sala | Estado | Próximo passo |",
    "state_rule": "|---|---|---|",
    "decisions_header": "| ID | Data | Projeto | Decisão | Porquê | Fonte |",
    "decisions_rule": "|---|---|---|---|---|---|",
    "decisions_title": "Decisões",
    "self_label": "você",
    "ball_pattern": (r"bola\s+(?:(travada)\s+)?c(?:om|/)\s*(?:o|a|os|as)?\s*"
                     r"\*{0,2}([A-ZÀ-Ý][\wÀ-ÿ.]*(?:\s+[A-ZÀ-Ý][\wÀ-ÿ.]*)?)"),
    "default_next": "definir o próximo passo",
}


def test_pt_br_reproduces_the_constants_the_engine_used_to_hold(pt):
    assert pt.floor_plan.sections == LEGACY["floor_plan"]
    assert pt.statuses.all == LEGACY["statuses"]
    assert pt.limits.room_lines == LEGACY["room_lines"]
    assert pt.limits.state_lines == LEGACY["state_lines"]
    assert pt.limits.now_lines == LEGACY["now_lines"]
    assert pt.atrium.table.header == LEGACY["state_header"]
    assert pt.atrium.table.rule == LEGACY["state_rule"]
    assert pt.decisions.table.header == LEGACY["decisions_header"]
    assert pt.decisions.table.rule == LEGACY["decisions_rule"]
    assert pt.decisions.title == LEGACY["decisions_title"]
    assert pt.ball.self_label == LEGACY["self_label"]
    assert pt.ball.pattern == LEGACY["ball_pattern"]
    assert pt.phrases.default_next == LEGACY["default_next"]


def test_the_pt_br_atrium_scaffold_is_the_one_the_engine_used_to_write(pt):
    """`state.new()` used to emit this exact preamble. A palace seeded by the
    old engine and one seeded by the new must be the same file."""
    from palacelib import state
    out = state.render(state.new(pt))
    assert out.startswith("# STATE\n\n## Agora\n(nada em curso)\n\n"
                          "## Projetos ativos\n\n")
    assert out.endswith("\n## Dormentes / encerrados\nver `palace/rooms/`\n")


# --- tables are derived, never stored twice -----------------------------

def test_header_and_rule_come_from_the_columns(prof):
    t = pf.Table(("A", "B", "C"))
    assert t.header == "| A | B | C |"
    assert t.rule == "|---|---|---|"


def test_the_rule_always_matches_the_column_count(prof):
    for table in (prof.atrium.table, prof.decisions.table):
        assert table.rule.count("---") == len(table.columns)


# --- validation ---------------------------------------------------------

def test_a_role_that_names_no_section_is_refused():
    with pytest.raises(pf.ProfileError, match="floor_plan.decisions"):
        pf.FloorPlan(sections=("Now", "Door"), now="Now",
                     decisions="Nowhere", corridors="Door")


def test_the_optional_door_role_may_be_absent():
    plan = pf.FloorPlan(sections=("Now", "About", "Links"), now="Now",
                        decisions="About", corridors="Links")
    assert plan.door == ""
    assert plan.door_or_second == "About"     # falls back, never guesses wrong


def test_a_missing_required_table_says_what_is_missing():
    with pytest.raises(pf.ProfileError, match="missing"):
        pf.from_dict({"floor_plan": {"sections": ["Now"], "now": "Now",
                                     "decisions": "Now", "corridors": "Now"}})


def test_a_section_header_that_is_not_a_table_is_refused():
    with pytest.raises(pf.ProfileError, match=r"\[limits\]"):
        pf.from_dict({"limits": "eighty"})


def test_broken_toml_names_the_file(tmp_path):
    bad = tmp_path / "profile.toml"
    bad.write_text("language = \n", encoding="utf-8")
    with pytest.raises(pf.ProfileError, match="profile.toml"):
        pf.load(bad)


# --- tolerance ----------------------------------------------------------

def test_keys_a_later_version_added_are_carried_not_dropped(tmp_path):
    """The same rule the room format follows: what we do not understand
    survives, because the thing we do not understand today is the feature
    someone adds tomorrow."""
    src = (pf.BUILTIN_DIR / "en.toml").read_text(encoding="utf-8")
    p = tmp_path / "profile.toml"
    # at the top: a bare key after the first [table] would belong to that table
    p.write_text("future_knob = 42\n" + src, encoding="utf-8")
    assert dict(pf.load(p).extra)["future_knob"] == 42


def test_an_unknown_key_inside_a_known_table_is_ignored_not_fatal(tmp_path):
    src = (pf.BUILTIN_DIR / "en.toml").read_text(encoding="utf-8")
    p = tmp_path / "profile.toml"
    p.write_text(src.replace("[limits]", "[limits]\nwidgets = 3"), encoding="utf-8")
    assert pf.load(p).limits.room_lines == 150


def test_a_palace_with_no_profile_gets_the_shipped_default(tmp_path):
    assert pf.for_palace(tmp_path).language == pf.DEFAULT_PROFILE


def test_a_palace_with_a_profile_gets_that_one(tmp_path):
    (tmp_path / "profile.toml").write_text(
        (pf.BUILTIN_DIR / "pt-BR.toml").read_text(encoding="utf-8"), encoding="utf-8")
    assert pf.for_palace(tmp_path).language == "pt-BR"


# --- the layout carries it ----------------------------------------------

def test_the_layout_loads_the_profile_from_the_palace_it_points_at(tmp_path):
    from palacelib.anchor import Layout
    (tmp_path / "palace").mkdir()
    (tmp_path / "palace" / "profile.toml").write_text(
        (pf.BUILTIN_DIR / "pt-BR.toml").read_text(encoding="utf-8"), encoding="utf-8")
    assert Layout(tmp_path).profile.language == "pt-BR"


def test_an_explicit_profile_wins_over_the_one_on_disk(tmp_path, prof):
    from palacelib.anchor import Layout
    (tmp_path / "palace").mkdir()
    (tmp_path / "palace" / "profile.toml").write_text(
        (pf.BUILTIN_DIR / "pt-BR.toml").read_text(encoding="utf-8"), encoding="utf-8")
    assert Layout(tmp_path, prof).profile.language == "en"


# --- the bundle's own identity ------------------------------------------

def test_the_bundle_has_a_title_of_its_own(prof, pt):
    """The atrium is a document inside the collection; the collection is not
    called after it. Both shipped dialects say so in their own words."""
    assert prof.bundle.title and prof.bundle.title != prof.atrium.title
    assert pt.bundle.title and pt.bundle.title != pt.atrium.title


def test_a_profile_with_no_bundle_table_still_loads(tmp_path):
    src = (pf.BUILTIN_DIR / "en.toml").read_text(encoding="utf-8")
    cut = src.split("[bundle]")[0]
    p = tmp_path / "profile.toml"
    p.write_text(cut, encoding="utf-8")
    assert pf.load(p).bundle.title == pf.Bundle().title


def test_a_shipped_profile_names_nobody(prof, pt):
    """`self_names` is the owner's, not the dialect's. A profile that shipped
    with a real name would carry it into every clone of this repository and
    quietly make that person "you" in a stranger's palace."""
    for p in (prof, pt):
        assert p.ball.self_names, "a profile with no self name cannot say 'you'"
        for name in p.ball.self_names:
            assert len(name) <= 3 or name in ("me", "eu"),                 f"{name!r} looks like somebody's actual name"
