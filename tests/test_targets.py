"""Installing into a host — and, more importantly, getting back out.

These adapters are the only code in the project that writes to files it does
not own. A room belongs to the palace; `~/.claude/CLAUDE.md` belongs to the
person whose every session loads it, and a mistake there does not break the
palace, it breaks their whole machine.

So the contract is narrow and the tests are mostly about restraint:

* **uninstall restores byte for byte.** Not "near enough" — the same bytes,
  including the trailing newlines. `remove(install(x)) == x` is the property
  that makes trying this reversible, and reversible is what makes it safe to
  try at all.
* **a target owns a region, not a file.** Claude Code's CLAUDE.md gets one
  delimited block; the rest of the file is someone's own writing. The
  Antigravity plugin is a whole directory, so there uninstall is a delete.
* **registration merges.** An `mcpServers` map already holds other people's
  servers. Replacing it would silently unplug them.

Every test runs against a fake home. The autouse sandbox in conftest makes that
true even for a target that computes a default path.
"""
import json

import pytest

from palacelib import anchor, targets

from test_cli import build_home


@pytest.fixture
def home(tmp_path, prof):
    return build_home(tmp_path, prof)


@pytest.fixture
def lay(home, prof):
    return anchor.Layout(home, prof)


def tree(root):
    return {p.relative_to(root).as_posix(): p.read_bytes()
            for p in root.rglob("*") if p.is_file()}


ALL = ["claude", "antigravity"]


def target(name):
    return targets.get(name)


# --- the registry -------------------------------------------------------

def test_every_target_is_registered_under_its_own_name():
    assert sorted(targets.names()) == sorted(ALL)
    for name in ALL:
        assert target(name).name == name


def test_an_unknown_target_names_the_ones_that_exist():
    with pytest.raises(KeyError, match="claude"):
        target("emacs")


@pytest.mark.parametrize("name", ALL)
def test_a_target_says_whether_its_host_is_on_this_machine(name, sandboxed_home):
    t = target(name)
    assert t.detect() is False          # nothing in the sandbox yet
    t.host_dir().mkdir(parents=True, exist_ok=True)
    assert t.detect() is True


# --- installing ---------------------------------------------------------

@pytest.mark.parametrize("name", ALL)
def test_install_then_uninstall_restores_the_host_exactly(name, lay,
                                                          sandboxed_home):
    t = target(name)
    t.host_dir().mkdir(parents=True, exist_ok=True)
    before = tree(sandboxed_home)

    t.install(lay)
    assert tree(sandboxed_home) != before, "install wrote nothing"

    t.uninstall(lay)
    assert tree(sandboxed_home) == before, "uninstall did not restore the host"


@pytest.mark.parametrize("name", ALL)
def test_install_is_idempotent(name, lay, sandboxed_home):
    t = target(name)
    t.host_dir().mkdir(parents=True, exist_ok=True)
    t.install(lay)
    once = tree(sandboxed_home)
    t.install(lay)
    assert tree(sandboxed_home) == once, "installing twice is not installing once"


@pytest.mark.parametrize("name", ALL)
def test_install_writes_nothing_under_dry_run(name, lay, sandboxed_home):
    t = target(name)
    t.host_dir().mkdir(parents=True, exist_ok=True)
    before = tree(sandboxed_home)
    planned = t.install(lay, dry_run=True)
    assert planned, "a rehearsal must say what it would write"
    assert tree(sandboxed_home) == before


@pytest.mark.parametrize("name", ALL)
def test_status_tells_the_truth_before_and_after(name, lay, sandboxed_home):
    t = target(name)
    t.host_dir().mkdir(parents=True, exist_ok=True)
    assert t.status(lay).installed is False
    t.install(lay)
    assert t.status(lay).installed is True
    t.uninstall(lay)
    assert t.status(lay).installed is False


@pytest.mark.parametrize("name", ALL)
def test_uninstalling_what_was_never_installed_is_not_an_error(name, lay,
                                                               sandboxed_home):
    t = target(name)
    t.host_dir().mkdir(parents=True, exist_ok=True)
    before = tree(sandboxed_home)
    t.uninstall(lay)
    assert tree(sandboxed_home) == before


# --- Claude Code owns a region, not a file ------------------------------

def test_the_claude_block_leaves_the_rest_of_the_file_alone(lay, sandboxed_home):
    """CLAUDE.md is loaded by every session on the machine. Everything outside
    our delimited block is someone else's writing."""
    t = target("claude")
    t.host_dir().mkdir(parents=True, exist_ok=True)
    md = t.host_dir() / "CLAUDE.md"
    mine = "# My own rules\n\nAlways answer in English.\n\n@~/repos/other.md\n"
    md.write_text(mine, encoding="utf-8")

    t.install(lay)
    after = md.read_text(encoding="utf-8")
    assert mine.rstrip("\n") in after
    assert targets.home_str(lay) in after

    t.uninstall(lay)
    assert md.read_text(encoding="utf-8") == mine


def test_the_claude_block_survives_an_edit_above_it(lay, sandboxed_home):
    t = target("claude")
    t.host_dir().mkdir(parents=True, exist_ok=True)
    md = t.host_dir() / "CLAUDE.md"
    md.write_text("first\n", encoding="utf-8")
    t.install(lay)
    md.write_text(md.read_text(encoding="utf-8").replace("first", "edited"),
                  encoding="utf-8")
    t.install(lay)                      # re-install after someone edited above
    assert "edited" in md.read_text(encoding="utf-8")
    t.uninstall(lay)
    assert md.read_text(encoding="utf-8") == "edited\n"


def test_the_skill_is_installed_where_the_host_looks(lay, sandboxed_home):
    t = target("claude")
    t.host_dir().mkdir(parents=True, exist_ok=True)
    t.install(lay)
    skill = t.host_dir() / "skills" / "checkpoint" / "SKILL.md"
    assert skill.exists()
    assert skill.read_text(encoding="utf-8").startswith("---")


# --- registration merges, never replaces --------------------------------

def test_mcp_registration_keeps_other_peoples_servers(lay, sandboxed_home):
    """The map already holds servers someone depends on. Replacing it would
    unplug them without a word."""
    t = target("claude")
    t.host_dir().mkdir(parents=True, exist_ok=True)
    cfg = t.mcp_config_path()
    cfg.parent.mkdir(parents=True, exist_ok=True)
    cfg.write_text(json.dumps(
        {"mcpServers": {"github": {"command": "gh-mcp"}},
         "somethingElse": {"keep": True}}, indent=2), encoding="utf-8")

    t.install(lay)
    data = json.loads(cfg.read_text(encoding="utf-8"))
    assert data["mcpServers"]["github"] == {"command": "gh-mcp"}
    assert "memory-palace" in data["mcpServers"]
    assert data["somethingElse"] == {"keep": True}

    t.uninstall(lay)
    data = json.loads(cfg.read_text(encoding="utf-8"))
    assert "memory-palace" not in data["mcpServers"]
    assert data["mcpServers"]["github"] == {"command": "gh-mcp"}


def test_a_registration_file_that_is_not_json_is_left_alone(lay, sandboxed_home):
    """Better to refuse than to overwrite something we cannot read."""
    t = target("claude")
    t.host_dir().mkdir(parents=True, exist_ok=True)
    cfg = t.mcp_config_path()
    cfg.parent.mkdir(parents=True, exist_ok=True)
    cfg.write_text("{ this is not json", encoding="utf-8")
    with pytest.raises(targets.TargetError, match="JSON"):
        t.install(lay)
    assert cfg.read_text(encoding="utf-8") == "{ this is not json"


def test_the_registered_command_points_at_this_palace(lay, sandboxed_home):
    t = target("claude")
    t.host_dir().mkdir(parents=True, exist_ok=True)
    t.install(lay)
    entry = json.loads(t.mcp_config_path().read_text(encoding="utf-8")) \
        ["mcpServers"]["memory-palace"]
    assert "--mcp" in entry["args"]
    assert str(lay.home) in " ".join(entry["args"])      # a launcher, not prose


# --- Antigravity owns a directory ---------------------------------------

def test_the_antigravity_plugin_has_the_parts_the_host_discovers(lay,
                                                                 sandboxed_home):
    t = target("antigravity")
    t.host_dir().mkdir(parents=True, exist_ok=True)
    t.install(lay)
    root = t.plugin_dir()
    assert (root / "plugin.json").exists()
    assert (root / "rules" / "AGENTS.md").exists()
    assert (root / "skills" / "checkpoint" / "SKILL.md").exists()
    assert (root / "mcp_config.json").exists()
    manifest = json.loads((root / "plugin.json").read_text(encoding="utf-8"))
    assert manifest["name"] == "memory-palace"


def test_the_antigravity_hooks_sit_at_the_plugin_root(lay, sandboxed_home):
    """Runtime discovery reads hooks.json from the plugin root only — a
    hooks/ subdirectory is staged for imported extensions, not for ours."""
    t = target("antigravity")
    t.host_dir().mkdir(parents=True, exist_ok=True)
    t.install(lay)
    assert not (t.plugin_dir() / "hooks" / "hooks.json").exists()


# --- one anchor, rendered twice -----------------------------------------

def test_both_targets_say_the_same_things_about_the_palace(lay, sandboxed_home):
    """Two adapters, one text. Anything written twice drifts; the anchor is
    the thing a session reads before it knows anything, so it must not."""
    claude, anti = target("claude"), target("antigravity")
    for t in (claude, anti):
        t.host_dir().mkdir(parents=True, exist_ok=True)
        t.install(lay)

    a = (claude.host_dir() / "CLAUDE.md").read_text(encoding="utf-8")
    b = (anti.plugin_dir() / "rules" / "AGENTS.md").read_text(encoding="utf-8")
    for fact in (targets.home_str(lay), "palace brief", "palace_brief"):
        assert fact in a, f"{fact!r} missing from the Claude anchor"
        assert fact in b, f"{fact!r} missing from the Antigravity anchor"


def test_the_anchor_names_no_vendor(lay, sandboxed_home):
    """It is read by whoever is running. An anchor that said "Claude" would be
    wrong half the time and would quietly teach the other half that it is not
    being addressed."""
    anti = target("antigravity")
    anti.host_dir().mkdir(parents=True, exist_ok=True)
    anti.install(lay)
    text = (anti.plugin_dir() / "rules" / "AGENTS.md").read_text(encoding="utf-8")
    assert "Claude" not in text
    assert "Antigravity" not in text


def test_the_anchor_is_small_enough_to_load_every_session(lay, sandboxed_home):
    """It is a tax on every session on the machine, so it carries only what
    does not travel any other way."""
    anti = target("antigravity")
    anti.host_dir().mkdir(parents=True, exist_ok=True)
    anti.install(lay)
    text = (anti.plugin_dir() / "rules" / "AGENTS.md").read_text(encoding="utf-8")
    assert len(text.splitlines()) <= 40, "the anchor is growing into a manual"


# --- what ships is not about one person or one vendor -------------------

SHIPPED_TEXT = [(rel, text) for rel, text in targets._skill_files()]


@pytest.mark.parametrize("rel,text", SHIPPED_TEXT, ids=[r for r, _ in SHIPPED_TEXT])
def test_a_shipped_skill_names_no_vendor_and_no_person(rel, text):
    """The same file is installed into every host, and it is read by whoever
    is running. Naming one vendor makes it wrong for the others; naming the
    author makes it wrong for everyone who clones the repo."""
    import os
    vendors = ["Claude", "Antigravity", "Gemini", "Codex", "Cursor", "PT-BR"]
    personal = [w.strip() for w in
                os.environ.get("PALACE_FORBIDDEN", "").split(",") if w.strip()]
    found = [w for w in vendors + personal if w.lower() in text.lower()]
    assert not found, f"{rel} names {found}"


@pytest.mark.parametrize("rel,text", SHIPPED_TEXT, ids=[r for r, _ in SHIPPED_TEXT])
def test_a_shipped_skill_declares_the_frontmatter_both_hosts_require(rel, text):
    if not rel.endswith("SKILL.md"):
        pytest.skip("not a skill entry point")
    assert text.startswith("---\n")
    head = text.split("---", 2)[1]
    assert "name:" in head and "description:" in head


@pytest.mark.parametrize("rel,text", SHIPPED_TEXT, ids=[r for r, _ in SHIPPED_TEXT])
def test_a_shipped_skill_points_at_commands_not_at_file_paths(rel, text):
    """A skill that hardcoded a path would be wrong in every palace but one.
    It reaches the palace the same way a person does: through the CLI."""
    assert "repos/" not in text


# --- lifecycle hooks ----------------------------------------------------

def test_claude_hooks_are_registered_for_both_events(lay, sandboxed_home):
    t = target("claude")
    t.host_dir().mkdir(parents=True, exist_ok=True)
    t.install(lay)
    data = json.loads(t.settings_path().read_text(encoding="utf-8"))
    assert set(data["hooks"]) >= {"SessionStart", "Stop"}
    cmd = data["hooks"]["Stop"][0]["hooks"][0]["command"]
    assert "hook" in cmd and "stop" in cmd
    assert str(lay.home) in cmd, "the hook must name the palace it serves"


def test_installing_hooks_keeps_the_ones_already_there(lay, sandboxed_home):
    """settings.json is where someone's own automation lives. Replacing the
    hooks map would silently switch all of it off."""
    t = target("claude")
    t.host_dir().mkdir(parents=True, exist_ok=True)
    s = t.settings_path()
    s.parent.mkdir(parents=True, exist_ok=True)
    s.write_text(json.dumps({
        "model": "opus",
        "hooks": {"Stop": [{"hooks": [{"type": "command",
                                       "command": "my-own-script"}]}]},
    }, indent=2), encoding="utf-8")

    t.install(lay)
    data = json.loads(s.read_text(encoding="utf-8"))
    commands = [h["command"] for g in data["hooks"]["Stop"] for h in g["hooks"]]
    assert "my-own-script" in commands
    assert any("palace" in c for c in commands)
    assert data["model"] == "opus"

    t.uninstall(lay)
    data = json.loads(s.read_text(encoding="utf-8"))
    commands = [h["command"] for g in data["hooks"]["Stop"] for h in g["hooks"]]
    assert commands == ["my-own-script"]
    assert data["model"] == "opus"


def test_installing_hooks_twice_does_not_register_them_twice(lay, sandboxed_home):
    t = target("claude")
    t.host_dir().mkdir(parents=True, exist_ok=True)
    t.install(lay)
    t.install(lay)
    data = json.loads(t.settings_path().read_text(encoding="utf-8"))
    commands = [h["command"] for g in data["hooks"]["Stop"] for h in g["hooks"]]
    assert len([c for c in commands if "palace" in c]) == 1


def test_antigravity_hooks_sit_at_the_plugin_root_and_name_both_events(
        lay, sandboxed_home):
    t = target("antigravity")
    t.host_dir().mkdir(parents=True, exist_ok=True)
    t.install(lay)
    data = json.loads((t.plugin_dir() / "hooks.json").read_text(encoding="utf-8"))
    entry = data["memory-palace"]
    assert set(entry) >= {"SessionStart", "Stop"}
    assert "--host" in entry["Stop"][0]["command"]
    assert "antigravity" in entry["Stop"][0]["command"]
