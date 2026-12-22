"""The vocabulary a palace speaks — everything the engine must not decide.

The engine used to know Portuguese. ``FLOOR_PLAN`` was ``("Agora", "Porta",
…)``, a status was ``"ativo"``, and the one name it rewrote to "you" was
``"kris"``. None of that is machinery: it is one palace's dialect, and baking it
into the code meant a second palace could only ever be a translation of the
first.

So the dialect moves into ``palace/profile.toml``, beside the rooms it
describes, and the engine arrives knowing nothing. Two profiles ship with it —
``en`` and ``pt-BR`` — and ``pt-BR`` is not a courtesy: it reproduces the old
hardcoded constants byte for byte, which is what lets an existing palace cross
this change without a single file being rewritten. That equivalence is a test.

Unknown keys are carried, not rejected. A profile written for a later version
has to survive an older engine reading it, for the same reason a room keeps
sections the format does not understand.

Stdlib only.
"""
from __future__ import annotations

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

#: shipped alongside the code, so a bare clone can still open a palace
BUILTIN_DIR = Path(__file__).resolve().parent / "profiles"
DEFAULT_PROFILE = "en"

#: the file that declares a palace's dialect, inside the bundle it describes
PROFILE_FILE = "profile.toml"


class ProfileError(Exception):
    """A profile that cannot be honoured. Carries how to fix it."""


@dataclass(frozen=True)
class FloorPlan:
    """The sections every room has, in the order they appear.

    ``now``/``decisions``/``corridors`` name the three the engine has to be able
    to find: the first is the snapshot, the second holds only ``D-NNN`` ids, the
    third holds the ``[[links]]``. The rest are the palace's business, not ours.
    """
    sections: tuple[str, ...]
    now: str
    decisions: str
    corridors: str
    #: "what this project is", shown beside a dormant room. Optional: a palace
    #: that does not name one falls back to the section after ``now``.
    door: str = ""

    @property
    def door_or_second(self) -> str:
        if self.door:
            return self.door
        rest = [s for s in self.sections if s != self.now]
        return rest[0] if rest else ""

    def __post_init__(self):
        for role, name in (("now", self.now), ("decisions", self.decisions),
                           ("corridors", self.corridors), ("door", self.door)):
            if name and name not in self.sections:
                raise ProfileError(
                    f"floor_plan.{role} is {name!r}, which is not one of "
                    f"floor_plan.sections {list(self.sections)}")


@dataclass(frozen=True)
class Statuses:
    active: str
    dormant: str
    closed: str

    @property
    def all(self) -> tuple[str, ...]:
        return (self.active, self.dormant, self.closed)

    @property
    def archived(self) -> tuple[str, ...]:
        """What ``palace archive`` may set — never back to active."""
        return (self.dormant, self.closed)


@dataclass(frozen=True)
class Limits:
    state_lines: int = 80
    now_lines: int = 8
    room_lines: int = 150
    stale_days: int = 30        # a room past this is flagged, not broken
    ball_stale_days: int = 14   # a ball left with someone else gets chased


@dataclass(frozen=True)
class Table:
    """A markdown table the palace both writes and reads back.

    Header and rule are derived from the column names and never stored
    separately: two spellings of the same header is how a parser stops
    recognising the file it just wrote.
    """
    columns: tuple[str, ...]

    @property
    def header(self) -> str:
        return "| " + " | ".join(self.columns) + " |"

    @property
    def rule(self) -> str:
        return "|" + "---|" * len(self.columns)


@dataclass(frozen=True)
class Atrium:
    title: str
    now_heading: str
    active_heading: str
    archive_heading: str
    archive_pointer: str
    empty_now: str
    table: Table


@dataclass(frozen=True)
class Bundle:
    """What the OKF index says this collection *is*.

    Separate from the atrium's own title: the atrium is a document inside the
    bundle, the bundle is the thing a stranger's reader opens. Calling both
    "STATE" was the first thing that read wrong.
    """
    title: str = "Memory palace"
    description: str = ("Curated memory for AI sessions: one file per project, "
                        "one line per decision, and an atrium that says where "
                        "things stand.")
    license: str = ""


@dataclass(frozen=True)
class DecisionLog:
    title: str
    table: Table


@dataclass(frozen=True)
class Ball:
    """How this dialect says who owes the next move.

    ``pattern`` is the prose fallback for rooms that have not declared an owner
    in structured form. Empty means this palace writes no such sentence, and the
    reader stays silent rather than guessing — which is the whole rule.
    """
    pattern: str = ""
    self_names: tuple[str, ...] = ()
    self_label: str = "you"


@dataclass(frozen=True)
class Phrases:
    """The few strings the CLI writes into content it creates."""
    default_next: str = "define the next step"
    birth_what: str = "room '{slug}' is born in the palace"
    birth_why: str = "origin: {origin}"
    birth_source: str = "palace new"
    origins: tuple[str, ...] = ("mail", "repo", "conversation", "declared")


@dataclass(frozen=True)
class Profile:
    language: str
    floor_plan: FloorPlan
    statuses: Statuses
    atrium: Atrium
    decisions: DecisionLog
    bundle: Bundle = field(default_factory=Bundle)
    limits: Limits = field(default_factory=Limits)
    ball: Ball = field(default_factory=Ball)
    phrases: Phrases = field(default_factory=Phrases)
    autoclose: str = "nudge"                      # off | nudge | block
    extra: tuple[tuple[str, object], ...] = ()    # keys a later version added

    @property
    def statuses_all(self) -> tuple[str, ...]:
        return self.statuses.all


def _sub(data: dict, key: str) -> dict:
    value = data.get(key, {})
    if not isinstance(value, dict):
        raise ProfileError(f"[{key}] must be a table, got {type(value).__name__}")
    return value


def _only_known(cls, data: dict) -> dict:
    return {k: v for k, v in data.items() if k in cls.__dataclass_fields__}


def from_dict(data: dict) -> Profile:
    """Build a profile from parsed TOML, keeping what we do not understand."""
    known = {"language", "autoclose", "floor_plan", "statuses", "atrium",
             "decisions", "bundle", "limits", "ball", "phrases"}
    fp, st = _sub(data, "floor_plan"), _sub(data, "statuses")
    at, dl = _sub(data, "atrium"), _sub(data, "decisions")
    li, ba, ph = _sub(data, "limits"), _sub(data, "ball"), _sub(data, "phrases")
    bu = _sub(data, "bundle")
    try:
        return Profile(
            language=data.get("language", DEFAULT_PROFILE),
            floor_plan=FloorPlan(sections=tuple(fp["sections"]), now=fp["now"],
                                 decisions=fp["decisions"],
                                 corridors=fp["corridors"],
                                 door=fp.get("door", "")),
            statuses=Statuses(active=st["active"], dormant=st["dormant"],
                              closed=st["closed"]),
            atrium=Atrium(title=at["title"], now_heading=at["now_heading"],
                          active_heading=at["active_heading"],
                          archive_heading=at["archive_heading"],
                          archive_pointer=at["archive_pointer"],
                          empty_now=at["empty_now"],
                          table=Table(tuple(at["columns"]))),
            decisions=DecisionLog(title=dl["title"],
                                  table=Table(tuple(dl["columns"]))),
            bundle=Bundle(**_only_known(Bundle, bu)),
            limits=Limits(**{k: int(v) for k, v in _only_known(Limits, li).items()}),
            ball=Ball(pattern=ba.get("pattern", ""),
                      self_names=tuple(str(n).lower()
                                       for n in ba.get("self_names", ())),
                      self_label=ba.get("self_label", "you")),
            phrases=Phrases(**{k: (tuple(v) if k == "origins" else v)
                               for k, v in _only_known(Phrases, ph).items()}),
            autoclose=data.get("autoclose", "nudge"),
            extra=tuple((k, v) for k, v in data.items() if k not in known),
        )
    except KeyError as missing:
        raise ProfileError(f"profile is missing {missing}") from None


def load(path: str | Path) -> Profile:
    p = Path(path)
    try:
        return from_dict(tomllib.loads(p.read_text(encoding="utf-8")))
    except tomllib.TOMLDecodeError as e:
        raise ProfileError(f"{p} is not readable TOML ({e})") from None
    except OSError as e:
        raise ProfileError(f"{p} cannot be read ({e})") from None


def builtin(name: str = DEFAULT_PROFILE) -> Profile:
    """One of the profiles shipped with the engine."""
    path = BUILTIN_DIR / f"{name}.toml"
    if not path.exists():
        shipped = sorted(p.stem for p in BUILTIN_DIR.glob("*.toml"))
        raise ProfileError(f"no built-in profile {name!r}; shipped: {shipped}")
    return load(path)


def shipped() -> list[str]:
    return sorted(p.stem for p in BUILTIN_DIR.glob("*.toml"))


def for_palace(palace_dir: str | Path, default: str = DEFAULT_PROFILE) -> Profile:
    """The dialect of the palace at ``palace_dir``, or the shipped default.

    A palace with no ``profile.toml`` is not an error — a fresh clone has to be
    able to read the example — but ``palace check`` says so the moment the rooms
    on disk disagree with the sections the profile names.
    """
    p = Path(palace_dir) / PROFILE_FILE
    return load(p) if p.exists() else builtin(default)
