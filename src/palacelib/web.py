"""The palace, read in a browser.

A room is written to be *true*, not to be browsed: it cites ``D-012`` and stops
there, because the decision's text lives in ``decisions.md`` and may live in
exactly one place. That is right for storage and expensive for reading — to
check whether a project is understood correctly you end up opening three files
and joining them in your head.

This module does that join at *read* time. It never writes, never caches, and
keeps no second copy of anything: every request re-reads the markdown from
disk, so the page cannot disagree with the files. The one rule it adds on top
of the palace's own is that the view may **show** a decision inside the room
that cites it — showing is not copying.

Read-only by construction: the handler implements ``do_GET`` and nothing else,
and a slug from a URL is only ever looked up in the dict of rooms that were
actually loaded — it is never joined onto a path.

Stdlib only.
"""
from __future__ import annotations

import datetime as dt
import html
import re
import traceback
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

from . import anchor, audit, decisions as dec, rooms, state, threads
from .anchor import Layout

# ---------------------------------------------------------------- markdown
#
# No markdown library in the stdlib, and vendoring one for twelve hand-written
# files would be a bigger dependency than the feature. What the rooms actually
# use is small and knowable: bold, code, links, wikilinks, lists, quotes,
# pipe tables. Everything else passes through as text.

_CODE = re.compile(r"`([^`]+)`")
_WIKI = re.compile(r"\[\[([^\]]+)\]\]")
_MDLINK = re.compile(r"\[([^\]\[]+)\]\(([^)\s]+)\)")
_BOLD = re.compile(r"\*\*(.+?)\*\*")
_ITALIC = re.compile(r"(?<![\w*])\*([^*\n]+)\*(?![\w*])")
_BULLET = re.compile(r"^\s*(?:[-*+]|\d+\.)\s+")
_RULE_ROW = re.compile(r"^\|[\s:|-]+\|?$")
_SAFE_HREF = re.compile(r"^(?:https?:|mailto:|file:|/|#|\.{0,2}/)")


def _unesc(cell: str) -> str:
    return cell.replace("\\|", "|").strip()


def inline(text: str) -> str:
    """One line of markdown → HTML. Escapes first, formats after."""
    codes: list[str] = []

    def stash(m):
        codes.append(m.group(1))
        return f"\x00{len(codes) - 1}\x00"

    t = _CODE.sub(stash, str(text))
    t = html.escape(t, quote=False)
    t = _WIKI.sub(lambda m: _room_href(m.group(1)), t)
    t = _MDLINK.sub(_md_link, t)
    t = _BOLD.sub(r"<strong>\1</strong>", t)
    t = _ITALIC.sub(r"<em>\1</em>", t)
    for i, c in enumerate(codes):
        t = t.replace(f"\x00{i}\x00", f"<code>{html.escape(c)}</code>")
    return t


def _md_link(m) -> str:
    label, href = m.group(1), m.group(2)
    if not _SAFE_HREF.match(href):          # a local tool, but no free javascript:
        return f"{label} ({html.escape(href)})"
    return f'<a href="{html.escape(href, quote=True)}">{label}</a>'


def _room_href(name: str) -> str:
    slug = anchor.slugify(name)
    return f'<a class="wiki" href="/room/{slug}">{html.escape(name)}</a>'


def _table(block: list[str]) -> str:
    rows: list[list[str]] = []
    for line in block:
        if _RULE_ROW.match(line):
            continue
        cells = re.split(r"(?<!\\)\|", line)
        cells = cells[1:-1] if line.endswith("|") else cells[1:]
        rows.append([_unesc(c) for c in cells])
    if not rows:
        return ""
    head, body = rows[0], rows[1:]
    out = ['<div class="scroll"><table><thead><tr>']
    out += [f"<th>{inline(c)}</th>" for c in head]
    out.append("</tr></thead><tbody>")
    for r in body:
        out.append("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in r) + "</tr>")
    out.append("</tbody></table></div>")
    return "".join(out)


def _list(block: list[str]) -> str:
    tag = "ol" if re.match(r"^\s*\d+\.\s+", block[0]) else "ul"
    out = [f"<{tag}>"]
    nested = False
    for raw in block:
        if not _BULLET.match(raw):          # a wrapped continuation line
            if out and out[-1].endswith("</li>"):
                out[-1] = out[-1][:-5] + " " + inline(raw.strip()) + "</li>"
            continue
        indent = len(raw) - len(raw.lstrip(" \t"))
        text = _BULLET.sub("", raw)
        if indent >= 2 and not nested:
            out.append("<ul>")
            nested = True
        elif indent < 2 and nested:
            out.append("</ul>")
            nested = False
        out.append(f"<li>{inline(text)}</li>")
    if nested:
        out.append("</ul>")
    out.append(f"</{tag}>")
    return "".join(out)


def md(text: str) -> str:
    """A block of markdown → HTML."""
    lines = str(text).splitlines()
    out: list[str] = []
    i = 0
    while i < len(lines):
        s = lines[i].strip()
        if not s:
            i += 1
            continue
        if s.startswith("|"):
            block = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                block.append(lines[i].strip())
                i += 1
            out.append(_table(block))
            continue
        if s.startswith(">"):
            block = []
            while i < len(lines) and lines[i].strip().startswith(">"):
                block.append(lines[i].strip().lstrip(">").strip())
                i += 1
            out.append("<blockquote>" + md("\n".join(block)) + "</blockquote>")
            continue
        h = re.match(r"^(#{1,6})\s+(.*)$", s)
        if h:
            lvl = min(len(h.group(1)) + 2, 6)
            out.append(f"<h{lvl}>{inline(h.group(2))}</h{lvl}>")
            i += 1
            continue
        if _BULLET.match(lines[i]):
            block = []
            while i < len(lines) and lines[i].strip() and (
                    _BULLET.match(lines[i]) or lines[i].startswith((" ", "\t"))):
                block.append(lines[i])
                i += 1
            out.append(_list(block))
            continue
        block = []
        while i < len(lines) and lines[i].strip() and \
                not lines[i].strip().startswith(("|", ">", "#")) and \
                not _BULLET.match(lines[i]):
            block.append(lines[i].strip())
            i += 1
        out.append("<p>" + inline(" ".join(block)) + "</p>")
    return "\n".join(out)


# ---------------------------------------------------------------- chrome

FAVICON = ("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' "
           "viewBox='0 0 100 100'%3E%3Ctext y='.92em' font-size='88'%3E"
           "%F0%9F%8F%9B%3C/text%3E%3C/svg%3E")

CSS = """
:root {
  --bg:#f7f6f3; --panel:#fffefb; --fg:#1d1b17; --muted:#6b6660; --line:#e2ddd4;
  --accent:#8a5a2b; --accent-soft:#f0e6d8; --ok:#3f7d4e; --warn:#9a6a10; --bad:#a33b2a;
}
@media (prefers-color-scheme: dark) {
  :root {
    --bg:#16151a; --panel:#1e1d23; --fg:#ece9e3; --muted:#9a948c; --line:#302e37;
    --accent:#d3a06a; --accent-soft:#2b2520; --ok:#6cb47e; --warn:#d6a73f; --bad:#e2715c;
  }
}
* { box-sizing:border-box; }
body { margin:0; background:var(--bg); color:var(--fg);
  font:16px/1.55 -apple-system, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; }
a { color:var(--accent); text-decoration:none; }
a:hover { text-decoration:underline; }
code { font-family:"Cascadia Mono", Consolas, monospace; font-size:.88em;
  background:var(--accent-soft); padding:.1em .35em; border-radius:4px; }
blockquote { margin:.6em 0; padding:.1em 0 .1em 1em; border-left:3px solid var(--accent);
  color:var(--muted); }
header.top { position:sticky; top:0; z-index:5; background:var(--panel);
  border-bottom:1px solid var(--line); }
header.top .inner { max-width:1080px; margin:0 auto; padding:.7rem 1.2rem;
  display:flex; align-items:baseline; gap:1.4rem; flex-wrap:wrap; }
header.top .brand { font-weight:600; letter-spacing:.02em; color:var(--fg); }
header.top nav a { color:var(--muted); margin-right:1.1rem; font-size:.93rem; }
header.top nav a.on { color:var(--fg); font-weight:600;
  box-shadow:inset 0 -2px 0 var(--accent); }
main { max-width:1080px; margin:0 auto; padding:1.6rem 1.2rem 5rem; }
h1 { font-size:1.6rem; margin:.2em 0 .1em; }
h2 { font-size:1.05rem; margin:2.2rem 0 .7rem; letter-spacing:.04em;
  text-transform:uppercase; color:var(--muted); font-weight:600; }
h3 { font-size:1.05rem; margin:0; }
h4 { font-size:.78rem; margin:0 0 .35rem; letter-spacing:.07em;
  text-transform:uppercase; color:var(--muted); font-weight:600; }
p { margin:.5em 0; }
ul, ol { margin:.4em 0; padding-left:1.25em; }
li { margin:.2em 0; }
.eyebrow { font-size:.78rem; letter-spacing:.09em; text-transform:uppercase;
  color:var(--muted); font-weight:600; margin-bottom:.3rem; }
.muted { color:var(--muted); }
.now { background:var(--panel); border:1px solid var(--line); border-left:4px solid var(--accent);
  border-radius:10px; padding:1rem 1.2rem; }
.now p:first-of-type { margin-top:0; }
.strip { display:flex; gap:.6rem; flex-wrap:wrap; align-items:center; margin:.9rem 0 0; }
.pill { font-size:.82rem; padding:.2rem .6rem; border-radius:999px;
  border:1px solid var(--line); background:var(--panel); color:var(--muted); }
.pill.ok { color:var(--ok); border-color:var(--ok); }
.pill.bad { color:var(--bad); border-color:var(--bad); }
.pill.warn { color:var(--warn); border-color:var(--warn); }
.card { background:var(--panel); border:1px solid var(--line); border-radius:10px;
  padding:1rem 1.2rem; margin-bottom:.9rem; }
.card.broken { border-color:var(--bad); }
.card > .head { display:flex; align-items:baseline; gap:.6rem; flex-wrap:wrap;
  margin-bottom:.8rem; }
.chip { font-size:.72rem; letter-spacing:.06em; text-transform:uppercase;
  padding:.12rem .5rem; border-radius:999px; background:var(--accent-soft);
  color:var(--accent); font-weight:600; }
.chip.dormente, .chip.encerrado { background:transparent; color:var(--muted);
  border:1px solid var(--line); }
.age { font-size:.82rem; color:var(--muted); margin-left:auto; }
.age.old { color:var(--warn); }
.two { display:grid; grid-template-columns:1fr 1fr; gap:1.2rem; }
.two > div { min-width:0; }
.two .atrium { border-right:1px solid var(--line); padding-right:1.2rem; }
@media (max-width:720px) {
  .two { grid-template-columns:1fr; }
  .two .atrium { border-right:0; border-bottom:1px solid var(--line);
    padding-right:0; padding-bottom:.8rem; }
}
.kv { margin:.3em 0; }
.kv b { font-weight:600; color:var(--muted); font-size:.82rem;
  letter-spacing:.04em; text-transform:uppercase; margin-right:.4rem; }
section.room h2 { margin-top:2rem; }
.dec { border:1px solid var(--line); border-radius:8px; padding:.7rem .9rem;
  margin-bottom:.6rem; background:var(--panel); }
.dec.dim { opacity:.62; }
.dec .id { font-family:"Cascadia Mono", Consolas, monospace; font-weight:600;
  color:var(--accent); }
.dec .what { font-weight:600; }
.dec .why { color:var(--muted); }
.dec .foot { font-size:.8rem; color:var(--muted); margin-top:.35rem; }
.dec.missing { border-color:var(--bad); }
.flag { color:var(--bad); font-weight:600; }
.group { display:flex; align-items:baseline; gap:.8rem; margin:1.8rem 0 .7rem;
  font-size:.82rem; letter-spacing:.09em; text-transform:uppercase;
  font-weight:600; color:var(--accent); }
.group::after { content:""; flex:1; height:1px; background:var(--line); }
.group + .thread { margin-top:0; }
.thread { background:var(--panel); border:1px solid var(--line); border-radius:10px;
  padding:.85rem 1.1rem; margin-bottom:.7rem; }
.thread.blocked { border-left:3px solid var(--bad); }
.thread > .head { display:flex; align-items:baseline; gap:.6rem; flex-wrap:wrap;
  margin-bottom:.35rem; }
.thread > .head h3 { font-size:1rem; }
.thread p:last-child { margin-bottom:0; }
.ball { font-size:.72rem; letter-spacing:.05em; text-transform:uppercase;
  font-weight:600; padding:.12rem .55rem; border-radius:999px;
  border:1px solid transparent; white-space:nowrap; }
.ball.mine { background:var(--accent); color:var(--panel); }
.ball.other { background:var(--accent-soft); color:var(--accent); }
.ball.none { color:var(--muted); border-color:var(--line); }
.ball.bad { background:var(--bad); color:#fff; }
.move { margin-left:auto; font-size:.78rem; color:var(--muted); white-space:nowrap; }
ul.summary { list-style:none; padding-left:0; margin:.2em 0 .5em; }
ul.summary li { margin:.15em 0; font-size:.94rem; }
.scroll { overflow-x:auto; }
table { border-collapse:collapse; width:100%; font-size:.93rem; }
th, td { text-align:left; padding:.4rem .6rem; border-bottom:1px solid var(--line);
  vertical-align:top; }
th { font-size:.78rem; letter-spacing:.05em; text-transform:uppercase; color:var(--muted); }
.probs li { margin:.3em 0; }
.foot { margin-top:2.5rem; padding-top:.8rem; border-top:1px solid var(--line);
  font-size:.82rem; color:var(--muted); }
.bar { height:5px; background:var(--accent-soft); border-radius:3px; overflow:hidden;
  width:140px; display:inline-block; vertical-align:middle; }
.bar > i { display:block; height:100%; background:var(--accent); }
.bar > i.warn { background:var(--warn); }
.bar > i.bad { background:var(--bad); }
"""

NAV = (("/", "Atrium"), ("/decisions", "Decisions"), ("/check", "Health"))


def _layout(title: str, body: str, active: str = "",
            lang: str = "en") -> str:
    nav = "".join(
        '<a class="{on}" href="{href}">{label}</a>'.format(
            on="on" if href == active else "", href=href, label=label)
        for href, label in NAV)
    return (
        # the chrome is English; the content is the palace's, so the
        # document declares the language a screen reader will actually meet
        f'<!doctype html><html lang="{html.escape(lang, quote=True)}"><head>'
        "<meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
        f"<title>{html.escape(title)} · palace</title>"
        f"<link rel=\"icon\" href=\"{FAVICON}\">"
        f"<style>{CSS}</style></head><body>"
        f"<header class=\"top\"><div class=\"inner\">"
        f"<span class=\"brand\">memory palace</span><nav>{nav}</nav></div></header>"
        f"<main>{body}</main></body></html>"
    )


# ---------------------------------------------------------------- pieces

def _age(days: int) -> str:
    if days < 0:
        return "sem data"
    return {0: "hoje", 1: "ontem"}.get(days, f"{days} days ago")


def _age_html(updated: str, today: dt.date) -> str:
    d = audit.days_since(updated, today)
    cls = "age old" if d > 45 or d < 0 else "age"
    stamp = html.escape(updated or "?")
    return f'<span class="{cls}" title="updated: {stamp}">{_age(d)}</span>'


def _chip(status: str) -> str:
    s = html.escape(status or "?")
    return f'<span class="chip {s}">{s}</span>'


def _room_link(slug: str, known: dict) -> str:
    name = html.escape(slug)
    if slug in known:
        return f'<a href="/room/{name}">{name}</a>'
    return f'<span class="flag" title="no room by that name">{name} ⚠</span>'


def _bar(value: int, ceiling: int) -> str:
    pct = min(100, round(100 * value / ceiling)) if ceiling else 0
    cls = "bad" if pct >= 100 else ("warn" if pct >= 85 else "")
    return (f'<span class="bar"><i class="{cls}" style="width:{pct}%"></i></span> '
            f'<span class="muted">{value}/{ceiling}</span>')


def _decision(d, dim_superseded: bool = True) -> str:
    cls = "dec dim" if (dim_superseded and d.superseded_by) else "dec"
    chain = []
    if d.supersedes:
        chain.append(f'substitui <a href="/decisions#{d.supersedes}">{d.supersedes}</a>')
    if d.superseded_by:
        chain.append("superseded by "
                     f'<a href="/decisions#{d.superseded_by}">{d.superseded_by}</a>')
    proj = anchor.slugify(d.project)
    foot = [html.escape(d.date),
            f'<a href="/room/{proj}">{html.escape(d.project)}</a>',
            html.escape(d.source)]
    tail = (" · " + " · ".join(chain)) if chain else ""
    return (
        f'<div class="{cls}" id="{html.escape(d.id)}">'
        f'<div><span class="id">{html.escape(d.id)}</span> '
        f'<span class="what">{inline(d.what)}</span></div>'
        f'<div class="why">{inline(d.why)}</div>'
        f'<div class="foot">{" · ".join(x for x in foot if x)}{tail}</div>'
        "</div>")


def _ball(t) -> str:
    """The badge, which says only what the room said: whose move it is.

    No ball named means **no badge** — not "unowned". Most threads that name
    nobody are finished, not orphaned: nothing is pending, so there is nobody
    to name. Labelling them as unowned would make the page invent a problem
    the palace never had.
    """
    if t.blocked:
        label, cls = (f"stuck with {t.ball}" if t.ball else "blocked"), "bad"
    elif t.mine:
        label, cls = "your move", "mine"
    elif t.ball:
        label, cls = f"with {t.ball}", "other"
    else:
        return ""
    return f'<span class="ball {cls}">{html.escape(label)}</span>'


#: the declaration, which the badge above the card already renders
_DECL_SPAN = re.compile(r"\s*`ball:[^`]*`")


def _thread_card(t) -> str:
    move = (f'<span class="move">move: {html.escape(t.last_move)}</span>'
            if t.last_move else "")
    # the raw marker is dropped from the prose, not hidden: the badge is that
    # same fact rendered, and printing both says it twice
    body = _DECL_SPAN.sub("", t.body) if t.declared else t.body
    return (f'<article class="thread{" blocked" if t.blocked else ""}">'
            f'<div class="head"><h3>{inline(t.title)}</h3>{_ball(t)}{move}</div>'
            f"{md(body)}</article>")


def _group_block(g) -> str:
    out = []
    if g.title:
        n = f'<span class="muted">{g.count} thread{"s" if g.count != 1 else ""}</span>'
        out.append(f'<div class="group"><span>{inline(g.title)}</span>{n}</div>')
    for p in g.prose:
        out.append(md(p))
    out += [_thread_card(t) for t in g.threads]
    return "".join(out)


def _scoreboard(counts: dict) -> str:
    n = counts["threads"]
    pills = [f'<span class="pill">{n} thread{"s" if n != 1 else ""}</span>']
    if counts["blocked"]:
        pills.append(f'<span class="pill bad">{counts["blocked"]} blocked</span>')
    if counts["mine"]:
        pills.append(f'<span class="pill warn">{counts["mine"]} your move</span>')
    if counts["theirs"]:
        pills.append(f'<span class="pill">{counts["theirs"]} with others</span>')
    return '<div class="strip">' + "".join(pills) + "</div>"


def _room_summary(now_text: str, slug: str, today: dt.date,
                  lay: Layout) -> str:
    """What the atrium shows beside the STATE row.

    Dumping the whole snapshot here is what made the atrium a wall. When the room
    declares its shape, the card shows the scoreboard and the threads waiting
    on you — and the room page holds the rest."""
    if not now_text.strip():
        return '<p class="muted">(nothing in the snapshot)</p>'
    groups = threads.parse_now(now_text, lay.profile.ball, today)
    if not threads.is_structured(groups):
        return md(now_text)

    out = ['<ul class="summary">']
    for g in groups:
        if not g.title and not g.threads:
            continue
        name = inline(g.title) if g.title else '<span class="muted">no group</span>'
        out.append(f'<li>{name} <span class="muted">· {g.count} '
                   f'thread{"s" if g.count != 1 else ""}</span></li>')
    out.append("</ul>")

    mine = [t for g in groups for t in g.threads if t.mine or t.blocked]
    if mine:
        titles = " · ".join(inline(t.title) for t in mine[:4])
        more = f" <span class=\"muted\">+{len(mine) - 4}</span>" if len(mine) > 4 else ""
        out.append(f'<div class="kv"><b>Your move</b>{titles}{more}</div>')
    out.append(f'<p class="muted"><a href="/room/{slug}">read the threads ↓</a></p>')
    return "".join(out)


def _missing_decision(cid: str) -> str:
    return (f'<div class="dec missing"><span class="id">{html.escape(cid)}</span> '
            '<span class="flag">citada pela sala, absent from decisions.md</span></div>')


# ---------------------------------------------------------------- pages

def page_atrium(lay: Layout, today: dt.date | None = None) -> str:
    today = today or dt.date.today()
    st = audit.load_state(lay)
    room_map = audit.load_rooms(lay)
    probs = audit.problems(lay)
    h = audit.health(lay, today)

    out = ["<h1>Where am I</h1>"]
    out.append(f'<section class="now"><div class="eyebrow">'
               f'{html.escape(lay.profile.atrium.now_heading)}</div>')
    out.append(md(st.now) if st.now.strip() else '<p class="muted">(empty)</p>')
    out.append("</section>")

    pill = (f'<a class="pill bad" href="/check">{len(probs)} problem(s)</a>'
            if probs else '<a class="pill ok" href="/check">palace ok</a>')
    out.append('<div class="strip">' + pill +
               f'<span class="pill">{len(room_map)} rooms</span>'
               f'<span class="pill">{len(audit.load_decisions(lay))} decisions</span>'
               f'<span class="pill">Now {h.now_lines}/{lay.profile.limits.now_lines} lines</span>'
               "</div>")

    out.append("<h2>Active projects — the atrium beside the room</h2>")
    listed = set()
    for r in st.rows:
        slug = anchor.slugify(r.room)
        listed.add(slug)
        room = room_map.get(slug)
        if room is None:
            out.append('<article class="card broken"><div class="head">'
                       f"<h3>{html.escape(r.room)}</h3>"
                       '<span class="flag">no room file</span></div>'
                       f'<div class="kv"><b>Next</b>{inline(r.next_step)}</div>'
                       "</article>")
            continue
        now_text = room.now
        out.append(
            '<article class="card"><div class="head">'
            f'<h3><a href="/room/{slug}">{html.escape(slug)}</a></h3>'
            + _chip(room.status) + _age_html(room.updated, today) +
            '</div><div class="two">'
            '<div class="atrium"><h4>The atrium says</h4>'
            f'<div class="kv"><b>State</b>{inline(r.status)}</div>'
            f'<div class="kv"><b>Next</b>{inline(r.next_step)}</div></div>'
            '<div><h4>The room says</h4>'
            + _room_summary(now_text, slug, today, lay)
            + "</div></div></article>")

    loose = [s for s, r in room_map.items()
             if r.status == lay.profile.statuses.active and s not in listed]
    if loose:
        out.append("<h2>Active, but not in the atrium</h2>")
        out.append(f'<p class="muted">Room marked <code>{lay.profile.statuses.active}</code> with no atrium row '
                   "— either the atrium forgot it, or it is no longer active.</p>")
        out.append("<ul>" + "".join(
            f"<li>{_room_link(s, room_map)} — "
            f"{_age(audit.days_since(room_map[s].updated, today))}</li>"
            for s in sorted(loose)) + "</ul>")

    rest = [(s, r) for s, r in sorted(room_map.items())
            if s not in listed and s not in loose]
    if rest:
        out.append(f"<h2>{html.escape(lay.profile.atrium.archive_heading)}</h2>")
        rows = ""
        for s, r in rest:
            porta = r.section(lay.profile.floor_plan.door_or_second).splitlines()
            rows += (f"<tr><td>{_room_link(s, room_map)}</td><td>{_chip(r.status)}</td>"
                     f"<td>{html.escape(r.updated or '?')}</td>"
                     f'<td class="muted">{_age(audit.days_since(r.updated, today))}</td>'
                     f"<td>{inline(porta[0] if porta else '')}</td></tr>")
        out.append('<div class="scroll"><table><thead><tr><th>Room</th><th>State</th>'
                   "<th>Updated</th><th>Age</th><th>Door</th></tr></thead>"
                   f"<tbody>{rows}</tbody></table></div>")

    out.append(f'<div class="foot">read from <code>{html.escape(str(lay.home))}</code> '
               "just now · F5 re-reads the files</div>")
    return _layout("Atrium", "".join(out), "/", lay.profile.language)


def page_room(lay: Layout, slug: str, today: dt.date | None = None) -> str:
    today = today or dt.date.today()
    room_map = audit.load_rooms(lay)
    room = room_map[slug]
    all_dec = audit.load_decisions(lay)
    by_id = {d.id: d for d in all_dec}
    st = audit.load_state(lay)
    row = next((r for r in st.rows if anchor.slugify(r.room) == slug), None)

    out = ['<div class="head" style="margin-bottom:.4rem">'
           f"<h1>{html.escape(room.slug or slug)}</h1>"
           + _chip(room.status) + _age_html(room.updated, today) + "</div>"]

    if room.repo:
        p = Path(room.repo)
        if p.is_absolute() and p.exists():
            out.append(f'<p class="muted">repo: <a href="{p.as_uri()}">'
                       f"<code>{html.escape(room.repo)}</code></a></p>")
        else:
            out.append(f'<p class="muted">repo: <code>{html.escape(room.repo)}</code> '
                       '<span class="flag">⚠ path does not resolve on this machine</span></p>')

    if row:
        out.append('<div class="card"><h4>In the atrium</h4>'
                   f'<div class="kv"><b>State</b>{inline(row.status)}</div>'
                   f'<div class="kv"><b>Next</b>{inline(row.next_step)}</div></div>')
    else:
        out.append('<p class="muted">No atrium row.</p>')

    out.append('<section class="room">')
    extras = [s.heading for s in room.sections if s.heading not in lay.profile.floor_plan.sections]
    for heading in list(lay.profile.floor_plan.sections) + extras:
        body = room.section(heading)
        out.append(f"<h2>{html.escape(heading)}</h2>")

        if heading == lay.profile.floor_plan.decisions:
            cited = room.decision_ids
            if not cited:
                out.append('<p class="muted">(none)</p>')
            for cid in cited:
                out.append(_decision(by_id[cid]) if cid in by_id
                           else _missing_decision(cid))
            orphans = [d for d in all_dec
                       if anchor.slugify(d.project) == slug and d.id not in cited]
            if orphans:
                out.append('<h4 style="margin-top:1rem">Decisions of this project that '
                           "the room does not cite</h4>")
                out.append('<p class="muted">They are in the log under this project, but the room '
                           "— either they are missing here, or the decision's project is "
                           "wrong.</p>")
                for d in orphans:
                    out.append(_decision(d))
            continue

        if heading == lay.profile.floor_plan.corridors:
            links = room.corridors
            if not links:
                out.append('<p class="muted">(nenhum)</p>')
            else:
                out.append("<ul>" + "".join(
                    f"<li>{_room_link(anchor.slugify(c), room_map)}</li>"
                    for c in links) + "</ul>")
            continue

        if heading == lay.profile.floor_plan.now:
            groups = threads.parse_now(body, lay.profile.ball, today)
            if threads.is_structured(groups):
                out.append(_scoreboard(threads.tally(groups)))
                out += [_group_block(g) for g in groups]
            else:
                # a room that declared no shape reads exactly as it always did
                out.append(md(body) if body.strip()
                           else '<p class="muted">(empty)</p>')
            continue

        out.append(md(body) if body.strip() else '<p class="muted">(empty)</p>')
    out.append("</section>")

    n = len(rooms.render(room).splitlines())
    out.append(f'<div class="foot">{_bar(n, lay.profile.limits.room_lines)} lines · file '
               f"<code>{html.escape(str(lay.room(slug)))}</code></div>")
    return _layout(room.slug or slug, "".join(out), "",
                   lay.profile.language)


def page_decisions(lay: Layout, project: str = "") -> str:
    all_dec = audit.load_decisions(lay)
    room_map = audit.load_rooms(lay)
    projects = sorted({d.project for d in all_dec})
    want = anchor.slugify(project) if project else ""

    chips = ['<a class="pill{}" href="/decisions">todas ({})</a>'.format(
        "" if want else " ok", len(all_dec))]
    for p in projects:
        n = len([d for d in all_dec if d.project == p])
        on = " ok" if want and anchor.slugify(p) == want else ""
        chips.append(f'<a class="pill{on}" href="/decisions?project={anchor.slugify(p)}">'
                     f"{html.escape(p)} ({n})</a>")

    shown = [d for d in all_dec if not want or anchor.slugify(d.project) == want]
    out = ["<h1>Decisions</h1>",
           '<p class="muted">A decision is never erased: when it changes, the new one points '
           "at the old one and both stay. The dimmed ones were superseded.</p>",
           '<div class="strip">' + "".join(chips) + "</div>"]

    groups: dict[str, list] = {}
    for d in shown:
        groups.setdefault(d.project, []).append(d)
    for proj in sorted(groups):
        link = _room_link(anchor.slugify(proj), room_map)
        out.append(f'<h2>{link} <span class="muted">({len(groups[proj])})</span></h2>')
        for d in sorted(groups[proj], key=lambda x: x.id, reverse=True):
            out.append(_decision(d))
    if not shown:
        out.append('<p class="muted">No decision para esse filtro.</p>')
    return _layout("Decisions", "".join(out), "/decisions",
                   lay.profile.language)


def page_check(lay: Layout, today: dt.date | None = None) -> str:
    today = today or dt.date.today()
    probs = audit.problems(lay)
    h = audit.health(lay, today)
    room_map = audit.load_rooms(lay)

    out = ["<h1>Palace health</h1>"]
    if probs:
        groups: dict[str, list[str]] = {}
        for p in probs:
            where, sep, what = p.partition(": ")
            groups.setdefault(where if sep else "palace", []).append(what or where)
        out.append(f'<div class="strip"><span class="pill bad">{len(probs)} '
                   "problem(s)</span></div>")
        for where in sorted(groups):
            out.append(f"<h2>{html.escape(where)}</h2>")
            # plain text, not markdown: a problem saying [[fantasma]] leads
            # nowhere must not render a link to the room that is missing
            out.append('<ul class="probs">' + "".join(
                f"<li>{html.escape(x, quote=False)}</li>" for x in groups[where])
                + "</ul>")
    else:
        out.append('<div class="strip"><span class="pill ok">palace ok — no '
                   "problem</span></div>")
        out.append('<p class="muted">The same check <code>palace check</code> '
                   "runs in the terminal.</p>")

    # Rooms that declared threads: who holds the ball, totalled. A room that
    # declared nothing does not appear — and a thread with no owner is not a
    # defect, it is a thread with no next move.
    rows_ball = []
    for s, room in sorted(room_map.items()):
        gs = threads.parse_now(room.now, lay.profile.ball, today)
        if not threads.is_structured(gs):
            continue
        c = threads.tally(gs)
        rows_ball.append(
            f"<tr><td>{_room_link(s, room_map)}</td><td>{c['threads']}</td>"
            f"<td>{c['mine']}</td><td>{c['theirs']}</td>"
            f"<td>{c['blocked'] or ''}</td></tr>")
    if rows_ball:
        out.append("<h2>Declared threads</h2>")
        out.append('<div class="scroll"><table><thead><tr><th>Room</th>'
                   "<th>Threads</th><th>Your move</th><th>With others</th>"
                   "<th>Blocked</th></tr></thead>"
                   f"<tbody>{''.join(rows_ball)}</tbody></table></div>")

    out.append("<h2>Ceilings</h2>")
    out.append('<div class="card">'
               f'<div class="kv"><b>STATE.md</b>{_bar(h.state_lines, lay.profile.limits.state_lines)}</div>'
               f'<div class="kv"><b>{html.escape(lay.profile.atrium.now_heading)}</b>'
               f'{_bar(h.now_lines, lay.profile.limits.now_lines)}</div>'
               "</div>")

    out.append("<h2>Rooms — size and age</h2>")
    rows = "".join(
        f"<tr><td>{_room_link(s, room_map)}</td>"
        f"<td>{_bar(h.room_lines.get(s, 0), lay.profile.limits.room_lines)}</td>"
        f"<td>{html.escape(room_map[s].updated or '?')}</td>"
        f'<td class="muted">{_age(d)}</td></tr>'
        for s, d in h.oldest if s in room_map)
    out.append('<div class="scroll"><table><thead><tr><th>Room</th><th>Lines</th>'
               "<th>Updated</th><th>Age</th></tr></thead>"
               f"<tbody>{rows}</tbody></table></div>")
    return _layout("Health", "".join(out), "/check", lay.profile.language)


def page_not_found(path: str) -> str:
    return _layout("404", "<h1>No such room</h1>"
                   f'<p class="muted"><code>{html.escape(path)}</code> is not in this '
                   'palace.</p><p><a href="/">back to the atrium</a></p>', "")


def page_error(tb: str) -> str:
    return _layout("error", "<h1>Something in the palace will not read</h1>"
                   '<p class="muted">Almost always malformed markdown. The '
                   "traceback diz qual:</p>"
                   f'<pre class="scroll"><code>{html.escape(tb)}</code></pre>'
                   '<p><a href="/">back to the atrium</a></p>', "")


# ---------------------------------------------------------------- server

class PalaceHandler(BaseHTTPRequestHandler):
    """GET only. There is no write path in this class, by design."""

    palace: Layout = None
    server_version = "palace-view"

    def do_GET(self) -> None:
        url = urlparse(self.path)
        try:
            body, code = self._route(unquote(url.path), parse_qs(url.query))
        except Exception:
            body, code = page_error(traceback.format_exc()), 500
        data = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")   # the files change under us
        self.end_headers()
        self.wfile.write(data)

    def _route(self, path: str, query: dict) -> tuple[str, int]:
        lay = self.palace
        if path == "/":
            return page_atrium(lay), 200
        if path == "/decisions":
            return page_decisions(lay, (query.get("project") or [""])[0]), 200
        if path == "/check":
            return page_check(lay), 200
        if path.startswith("/room/"):
            slug = path[len("/room/"):].strip("/")
            # the slug is looked up, never joined onto a path: a name that is
            # not a loaded room is a 404, and nothing is read from disk for it
            if slug in audit.load_rooms(lay):
                return page_room(lay, slug), 200
        return page_not_found(path), 404

    def log_message(self, fmt, *args) -> None:
        pass            # a reading tool has no business narrating every GET


def make_handler(lay: Layout):
    return type("BoundPalaceHandler", (PalaceHandler,), {"palace": lay})


class PalaceServer(ThreadingHTTPServer):
    """``allow_reuse_address`` is off on purpose.

    ``HTTPServer`` turns it on, and on Windows SO_REUSEADDR lets a second
    process bind a port that is *already listening*: the bind succeeds, no
    error is raised, and requests land on whichever process the OS picks. You
    then read another app's page believing it is the palace. A busy port must
    say so.
    """
    allow_reuse_address = False
    daemon_threads = True


DEFAULT_PORT = 8787


def serve(home, host: str = "127.0.0.1", port: int = DEFAULT_PORT) -> PalaceServer:
    """Build the server. The caller owns ``serve_forever``."""
    return PalaceServer((host, port), make_handler(Layout(Path(home))))


def run(lay: Layout, host: str = "127.0.0.1", port: int = DEFAULT_PORT,
        open_browser: bool = True, out=None) -> int:
    """Serve the palace to a browser until interrupted.

    Lives here rather than in a launcher script so that `palace serve` and the
    old `09__serve.py` cannot drift into two slightly different servers.
    """
    import socket
    import sys
    import webbrowser

    out = out or sys.stderr
    loopback = ("127.0.0.1", "localhost", "::1")
    try:
        httpd = serve(lay.home, host, port)
    except OSError as e:
        print(f"cannot open {host}:{port} — {e}\n"
              f"something else is listening; try --port {port + 1}", file=out)
        return 1

    local = f"http://127.0.0.1:{port}/" if host in ("0.0.0.0", *loopback) \
        else f"http://{host}:{port}/"
    print(f"palace: {lay.home}", file=out)
    print(f"reading at {local}", file=out)
    if host not in loopback:
        try:
            ips = sorted(set(socket.gethostbyname_ex(socket.gethostname())[2]))
        except OSError:
            ips = []
        for ip in ips:
            print(f"  on the network: http://{ip}:{port}/", file=out)
        print("  warning: anyone on this network reads the whole palace", file=out)
    print("read-only · Ctrl+C to stop", file=out)

    if open_browser:
        webbrowser.open(local)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nclosed", file=out)
    finally:
        httpd.server_close()
    return 0
