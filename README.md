# memory-palace

Curated memory for AI coding sessions. One file per project, one line per
decision, and an atrium that says where everything stands — in plain Markdown,
readable by any agent, on any machine.

```bash
git clone https://github.com/krismonteiroo/memory-palace
cd memory-palace
python -m palacelib --demo sweep
```

```
# What has stopped moving

## With someone else, past 14 days

- **Dana** — Spec sheet (orchard) — 82 days
- **Dana** — Winter enclosure (orchard) — 82 days · blocked

## Rooms past their date

- greenhouse — last said 2026-10-14 (69 days)
```

That last report is the point of the whole thing, and the rest of this README
explains why.

![The atrium: one screen that answers "where am I?"](docs/screenshots/atrium.png)

---

## The problem

Agents forget between sessions, and the usual answer is to record more: capture
the transcript, summarise it, search it later. That works for "what did the
code do". It does not work for the other half of real project work — the
supplier who has not answered in three weeks, the decision whose *reason* you
will need in April, the person who leaves and takes the context with them. None
of that happens inside an AI session, so no amount of transcript capture sees
it.

This takes the other approach. Memory is **written on purpose**, kept small
enough to read in full, and the machine's job is to make sure you never have to
remember to write it.

## What it is

A palace is a directory of Markdown. Nothing else.

```
STATE.md                 the atrium — one screen: where am I?
palace/
  index.md               generated; what a reader opens first
  profile.toml           the vocabulary this palace speaks
  rooms/<slug>.md        one project: what is true now, and the traps
  decisions.md           one decision per row, with its reason
  inbox/                 proposals, not yet true
  journal/               what the hooks observed; facts only
```

A room has a fixed floor plan, a line ceiling, and one hard rule: **it holds
what the repository cannot tell you itself.** Not what the code does — what the
supplier said, who is waiting on what, which approach already failed and why.

A decision is one row, written once, with its *why* beside it. Rooms cite only
the `D-NNN`. Changing your mind never erases the old row; it supersedes it, and
both stay, linked.

`palace serve` joins all of that back together at read time — the room beside
the decisions it cites, the threads grouped the way the room declared them, and
who is holding each one:

![A room: threads, owners, and the decisions it cites](docs/screenshots/room.png)

## What it does

| Command | |
|---|---|
| `palace brief <room>` | the context pack a new session needs: the atrium, the room, and the full text of every decision it cites |
| `palace sweep` | what has stopped moving, and with whom |
| `palace check` | validate everything; exit 1 if broken |
| `palace decide` | record a choice *and its reason* |
| `palace serve --mcp` | the whole palace as MCP tools |
| `palace serve` | read it in a browser |
| `palace doctor` | where the palace is, what is wired |

## Working with more than one agent

Three layers, so that moving between tools costs nothing:

**MCP** is the main door. One registration per agent, and `palace_brief`,
`palace_room`, `palace_search` and `palace_decide` work in every host that
speaks the protocol. The server is dual-era: it answers the stateless
`2026-07-28` revision and the older `initialize` handshake, because real hosts
today are a mix.

**Rules and skills** reach the session before anyone asks for anything.
`palace install` writes one small anchor into each host it finds — a delimited
block for Claude Code, a plugin for Antigravity — plus the `checkpoint` skill,
from one source. The anchor names no vendor: it is read by whoever is running.

**`palace brief`** is the floor. Any agent that can run a command, or any chat
you can paste into, gets the full context pack from one line of output. Nothing
to install.

Uninstall puts every host file back byte for byte. That is a test, not a hope.

## Memory that keeps itself

**You should not have to type anything to resume a project.** Open a session in
a folder a room owns and the agent is handed this, before you say a word:

```
You are in the project `orchard` (last written 58 days ago, status active).
The atrium says: pump quoted — next: chase Dana on the spec sheet
Waiting on someone else: Dana on "Spec sheet" (82 days).
It has not been updated in a while, so check what it says is still true
before acting on it.
`palace_brief orchard` gives the room in full with the text of every
decision it cites.
```

Short on purpose: it is injected into every session opened in that folder, so
it carries the state, the next move, who is holding what — and the name of the
tool that brings the rest. A real room's brief runs to 25,000 characters; that
belongs behind a tool call, not in every session.

The rest is graded by how much judgement it needs:

- **The journal.** A lifecycle hook records one line of observable fact per
  session that changed something: when, where, how much moved. No prose, no
  summary, nothing a model wrote.
- **The nudge.** When work has gone unrecorded, the orientation says so too.
  This is the line that replaces *you* remembering.
- **The close.** Optionally, at the end of a turn, the agent is asked to record
  the session itself before stopping.
- **The sweep.** On a schedule, with no session at all: what has stopped
  moving.

Four rules hold it down, and each is a test: it fires once per session, never
when the session changed nothing, it respects `autoclose = off`, and it **fails
open** — a hook that crashes exits 0 and lets the agent carry on.

**Nothing on the automatic path is written by a model.** Anything needing
judgement becomes a proposal in the inbox, and a proposal changes nothing until
you accept it.

## Interoperable on purpose

The content is [OKF v0.3](https://okf.md/spec/) — markdown plus YAML
frontmatter, one concept per file, a reserved `index.md`. Adopted, not exported:
there is no second copy of anything, so there is nothing to drift. Any OKF
reader opens a palace with no adapter.

`palace check --okf` reports what a stranger's reader would trip over.

## It speaks your language, not the engine's

The engine arrives knowing no vocabulary. Section names, statuses, table
headers, the sentence that says who owes the next move — all of it lives in
`palace/profile.toml`, beside the rooms it describes. Two profiles ship (`en`,
`pt-BR`); copy one and change the words.

The one thing that is always the same is the marker that declares an owner,
because it is the engine's and has to be read by tools:

```markdown
**Spec sheet**: sent 01/10, no answer `ball:Dana since:2026-10-01 blocked`
```

## Testing

```bash
pytest                                        # the suite
python tests/acceptance.py                    # end to end, as a person drives it
PALACE_GOLDEN=~/memory python tests/acceptance.py   # ...reading a real palace too
```

The acceptance run is not a second copy of the suite. It makes a palace from
nothing, lives a project through it, wires and unwires a host, talks MCP over a
pipe, and feeds the lifecycle hooks the payloads their hosts really send — then
reads a real palace, if you point it at one, and asserts it changed nothing.

It exists because some defects are invisible to a unit test by construction. On
its first run it caught the nudge going silent for a whole day after a
checkpoint: the room's date and the journal row's date were both "today", each
correct on its own, and only the comparison between them was wrong.

## Before you publish anything

If you develop the engine from inside your own palace — which is how this one
started — your content sits beside it, ignored. Two guards exist so that
"ignored" does not quietly become "committed":

```bash
PALACE_FORBIDDEN="employer,client,a-colleague" pytest tests/test_example.py
```

It fails on any real name in a file **git would publish**, which is a different
and smaller set than the working tree. The list lives in your shell, never in
the repository: an enumeration of the names you are protecting is more
revealing than any single mention of one.

## Install

Python 3.11+, no dependencies. Standard library only, by design: a palace has
to open on a machine where nothing is installed yet.

```bash
pip install -e .
palace init --home ~/memory      # make one
palace install                   # wire the agents on this machine
palace doctor                    # check it took
```

Every ceiling the palace enforces is visible, so you can see one coming before
`palace check` starts failing:

![Health: ceilings, declared threads, room ages](docs/screenshots/health.png)

## Design rules

The ones worth knowing before reading the code:

- **Round-trip stability.** `render(parse(t)) == t`, byte for byte. A palace is
  edited by hand *and* by commands, interleaved; if opening a room rewrote it
  even slightly, hand edits would erode on every automated touch.
- **Declared, never guessed.** Anything not stated comes back empty. A parser
  that filed a thread under the wrong track confidently is worse than one that
  does not file it.
- **Never invent a fact to fill a field.** An empty section is honest.
- **Never delete a decision.** Supersede it.
- **One spelling of every path.** Only `anchor.Layout` knows where things are;
  a test enforces it.
- **Rehearsable.** Every mutating command takes `--dry-run`, asserted across
  all of them at once, so a command added later that forgets it fails the suite
  instead of your files.

## Prior art

[`ai-memory`](https://github.com/akitaonrails/ai-memory) solves the adjacent
problem well: it captures agent sessions automatically and makes them
searchable. This is the curated layer — fewer files, written on purpose, with
the *why* preserved and ownership tracked. They share a format, so a palace is
readable by it. If what you want is "what happened", start there.

## License

MIT.
