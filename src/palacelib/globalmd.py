"""The anchor in ``~/.claude/CLAUDE.md`` — the file every session loads.

Nothing else in this project is as dangerous to edit: a mistake here does not
break the palace, it breaks every session on the machine. So the palace owns
exactly one delimited block and never touches a byte outside it, and removal
restores the file to what it was, exactly. ``remove(install(t)) == t`` is a
test, which is what makes the Phase B.3 rollback something to prove instead of
hope.

The block is deliberately small. It is loaded on every single session, so every
line is a tax on all of them. K1 (26/10) showed the conventions already travel
through the existing ``@import`` — so this block does not re-explain them. It
carries only what does *not* travel: where the state lives, and when a room is
born.
"""
from __future__ import annotations

import re
from pathlib import Path

START = "<!-- palace:start"
END = "<!-- palace:end -->"
MAX_BLOCK_LINES = 30

# The marker records how many newlines the file ended with BEFORE the block was
# added. Without it, removal cannot tell "file ended with one newline" from
# "file ended with none", and the rollback would be off by a byte — which is
# exactly the kind of drift this module exists to make impossible.
_START_RE = re.compile(re.escape(START) + r"(?: tail=(\d+))? -->")


def has_block(text: str) -> bool:
    return bool(_START_RE.search(text)) and END in text


def remove(text: str) -> str:
    """Take the palace block out, restoring the surrounding bytes exactly."""
    m = _START_RE.search(text)
    if not m or END not in text:
        return text
    tail = int(m.group(1) or 1)
    before = text[:m.start()]
    after = text[text.index(END) + len(END):]
    core = before[:-2] if before.endswith("\n\n") else before.rstrip("\n")
    if after.startswith("\n"):          # the newline install wrote after END
        after = after[1:]
    return core + "\n" * tail + after


def install(text: str, block: str) -> str:
    """Add or replace the palace block. Idempotent; never edits anything else."""
    base = remove(text)
    core = base.rstrip("\n")
    tail = len(base) - len(core)        # remembered, so removal is exact
    return (core + "\n\n" + f"{START} tail={tail} -->" + "\n"
            + block.strip("\n") + "\n" + END + "\n")


def render_block(home: str | Path) -> str:
    """What a session needs that the existing @import does not already give it."""
    h = str(home).replace("\\", "/")
    return f"""## Palácio da memória (estado, não regras)

As convenções já chegam pelo `@import` acima. O que não chega é **em que pé está
cada coisa** — isso mora no palácio, ancorado por caminho absoluto:

- Átrio, "onde eu estou": `{h}/STATE.md` — **leia antes de mexer em trabalho em curso**
- Sala do projeto: `{h}/palace/rooms/<slug>.md` — abra antes de agir nele
- Decisões (o porquê): `{h}/palace/decisions.md` — a sala cita só os `D-NNN`
- CLI: `python {h}/02__palace.py check | where | new | state | decide`

### Quando nasce uma sala

Nasce quando **qualquer** um for verdade: o trabalho voltou numa **segunda sessão** ·
tem **repo próprio** ou pasta própria · apareceu um **fato durável** (decisão com
porquê, pessoa com nuance, armadilha) · o Kris disse que é projeto. Até lá vive como
uma linha no bloco "Agora" do `STATE.md`, e some sozinha se não voltar.

Sessão aberta numa pasta **sem sala**: pergunte **uma vez** se é projeto. Se não for,
`palace ignore --path <pasta>` e nunca mais pergunte (fica em `palace/ignored.txt`).
"""
