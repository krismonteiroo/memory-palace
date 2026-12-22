---
name: checkpoint
description: Close a work session into the memory palace — update the project room, the atrium, the project's own log and any decisions, in one pass. Use when the user says "checkpoint", "close the session", "save the context", or at the natural end of a chunk of work worth remembering. Also use before a long pause, or when a durable fact appeared (a decision with a reason, a person with a nuance, a trap that cost time).
---

# checkpoint — close the session into the palace

One ritual, one pass: room → atrium → the project's own log → decisions. The
point is that the next session can re-enter from one brief instead of
re-reading everything.

Every path comes from the CLI, never typed by hand:

```
palace brief <room>          what is true now, before you change it
palace where --path <dir>    which room owns this folder
palace check                 must exit 0 when you are done
```

If `palace_*` MCP tools are available, use them instead — they do the same
without leaving the session.

## What goes where — the rule that keeps it small

| Fact | Home |
|---|---|
| What is true **now** | the room's snapshot section (3–5 lines) + one line in the atrium |
| **Why** something was decided | `palace decide` → a `D-NNN`; the room cites only the id |
| What **happened** (narrative, dated) | the project's own log file |
| Living detail (schedules, quotes, specs) | stays where it is maintained — the room **points**, never copies |
| A trap that cost time | the room's traps section |
| A person's nuance | the room's people section |

The golden rule: **the room holds what the repo cannot tell you itself.**

## Steps

1. **Find the room.** `palace where --path <folder>`. If it answers "no room",
   apply the birth threshold: the work came back in a second session · it has
   its own repo or folder · a durable fact appeared · the owner said it is a
   project. If none holds, do **not** open a room — put one line in the
   atrium's opening block and let it disappear on its own. If the folder is
   simply not a project, ask **once**, then `palace ignore --path <folder>`.

2. **Read before you write.** `palace brief <room>`. You are updating a
   snapshot, not appending to a journal.

3. **Update the room** (edit the file directly; sections you do not touch keep
   their bytes):
   - The snapshot section — rewrite it to what is true *now*. This is the
     detail behind the atrium line, not a copy of it. Plain prose, 3–5 lines. A
     project with several fronts writes **one subject per paragraph**, opening
     with a bold title and closing with who owes the next move. Fronts with a
     spine of their own declare it with `###` headings inside the section.
     **Keep the headings a room already has** — the web view groups by them and
     never guesses, so flattening them into one paragraph is what makes it
     blind.
   - Traps and people — add only what was **learned**, not what was done.
   - The shelf — fix pointers if files moved.
   - Corridors — add `[[links]]` if this work touched another room.
   - Never paste anything but `D-NNN` ids into the decisions section.

4. **Record decisions** — anything chosen *with a reason* that a future session
   would otherwise have to re-derive:
   ```
   palace decide --project <slug> --what "<the choice>" --why "<the reason>" --source "<who, when>"
   ```
   Changing an earlier decision: add `--supersedes D-NNN`. The old row is never
   erased. Then add the new id to the room's decisions section.

5. **Update the atrium:**
   ```
   palace state --room <slug> --status "<short>" --next "<the next step>"
   ```
   Keep both halves short — the table is read at a glance, not studied. If the
   whole session changed what the owner is doing, also `palace now "<one
   paragraph>"`.

6. **Append to the project's own log** — a dated section, what happened and
   what it cost, in that repo's own language. The narrative lives there; the
   room stays a snapshot. If the log has grown past ~40 KB, roll the older part
   into an archive file and leave a ten-line summary.

7. **Register files** — any file created this session goes into the repo's own
   index, if it keeps one.

8. **Validate, always:**
   ```
   palace check
   ```
   Exit 0, or fix what it names.

9. **Report** in two or three lines: what the room now says, which decisions
   were recorded, what the next step is.

## Hard restrictions

- **Never invent a fact to fill a section.** An empty people section is honest;
  a guessed one is a lie that outlives the session.
- **Never copy living state into a room.** Quotes, dates and specs change; the
  room points at where they are maintained. A copy is a second source that will
  drift.
- **Never delete a decision.** Supersede it.
- **Do not open a room that does not meet the threshold** — rooms rot the same
  way folders do.
- The ceilings are the palace's own, declared in its profile and enforced by
  `palace check`. If it complains that the atrium is too long, archive a
  finished room rather than shrinking the prose.
