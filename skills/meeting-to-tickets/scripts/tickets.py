#!/usr/bin/env python3
"""Check tickets against the meeting notes they came from, then export them.

  python tickets.py lines  NOTES
  python tickets.py check  NOTES TICKETS.json
  python tickets.py export NOTES TICKETS.json --out DIR [--people FILE] [--include-proposed]
  python tickets.py github NOTES TICKETS.json --repo OWNER/NAME [--people FILE] [--create]

Nothing is exported until every check passes. Standard library only.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import subprocess
import sys
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

TYPES = ("Task", "Bug", "Story")
PRIORITIES = ("Highest", "High", "Medium", "Low", "Lowest")
DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
NUMBERS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve".split())}
COMMITMENT = re.compile(
    r"\b(i'?ll|i will|we'?ll|we will|will (?!be fine)\w+|need(?:s)? to|has to|have to|must|todo|to-do|action(?: item)?|"
    r"can you|could you|please|let'?s|going to|assigned to|by (?:eod|end of|tomorrow|" + "|".join(DAYS) + r"))\b", re.I)
DOUBT = re.compile(
    r"\b(let'?s not|not (?:now|yet|sure|do|doing|commit|going|agreed|decided)|don'?t (?:do|start|commit|bother)|(?:we|i) won'?t|"
    r"cancel(?:led)?|dropp(?:ed|ing)|park(?:ed)?|maybe|might|perhaps|someday|nice to have|no longer|hold off)\b", re.I)


class InputError(Exception):
    """The files cannot be read or do not have the expected shape."""


# ---------- notes ----------

def fold(text):
    """Ignore differences in case, spacing and quote style."""
    text = text.translate(str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"', "–": "-", "—": "-", "\u00a0": " "}))
    return " ".join(text.lower().split())


class Notes:
    def __init__(self, text):
        self.lines = text.splitlines()

    def line(self, number):
        return self.lines[number - 1] if isinstance(number, int) and 1 <= number <= len(self.lines) else None

    def speaker(self, number):
        """Who said a line: 'Priya: ...', '[00:12] Priya: ...' or WebVTT '<v Priya>'."""
        text = self.line(number) or ""
        m = re.match(r"\s*<v(?:\.[\w.]+)?\s+([^>]+)>", text) or re.match(
            r"\s*(?:[-*]\s+)?(?:[\[(]?\d{1,2}:\d{2}(?::\d{2})?(?:[.,]\d+)?[\])]?\s*[-–]?\s*)?([^\W\d][\w .'-]{0,40}?)\s*(?:\([^)]*\))?\s*:\s", text)
        return m.group(1).strip() if m else ""


def read_notes(path):
    try:
        return Notes(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError) as exc:
        raise InputError(f"cannot read {path}: {exc}") from exc


def read_json(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise InputError(f"cannot read {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise InputError(f"{path} must contain a JSON object")
    return data


# ---------- dates ----------

def due_dates(said, met):
    """Dates a phrase can mean, given the meeting date. None if not understood."""
    text = fold(said)
    m = re.search(r"\b(\d{4})-(\d{2})-(\d{2})\b", text)
    names = "|".join(MONTHS)
    try:
        if m:
            return {date(*map(int, m.groups()))}
        m = re.search(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?(?: of)? ({names})[a-z]*\.?(?:,? (\d{{4}}))?\b", text)
        day, month, year = m.groups() if m else (None, None, None)
        if not m:
            m = re.search(rf"\b({names})[a-z]*\.? (\d{{1,2}})(?:st|nd|rd|th)?\b(?:,? (\d{{4}}))?", text)
            if m:
                month, day, year = m.groups()
        if month:
            found = date(int(year or met.year), MONTHS.index(month) + 1, int(day))
            return {found if year or found >= met else found.replace(year=met.year + 1)}
    except ValueError:
        return set()
    if re.search(r"\b(today|tonight|eod|end of (?:the )?day)\b", text) and not re.search("|".join(DAYS) + "|tomorrow", text):
        return {met}
    if "day after tomorrow" in text:
        return {met + timedelta(2)}
    if "tomorrow" in text:
        return {met + timedelta(1)}
    m = re.search(r"\bin (?:a|an|(\w+)) (day|week)s?\b", text)
    if m:
        count = 1 if not m.group(1) else int(m.group(1)) if m.group(1).isdigit() else NUMBERS.get(m.group(1))
        return None if count is None else {met + timedelta(count * (7 if m.group(2) == "week" else 1))}
    if re.search(r"\bend of (?:the |this )?week\b|\beow\b", text):
        return {met + timedelta((4 - met.weekday()) % 7)}
    m = re.search(rf"\b(next |this )?({'|'.join(DAYS)})\b", text)
    if m:
        ahead = (DAYS.index(m.group(2)) - met.weekday()) % 7
        if m.group(1) == "next ":                   # people disagree about "next Friday"
            return {met + timedelta(ahead or 7), met + timedelta((ahead or 7) + 7)}
        return {met + timedelta(ahead)} if ahead else {met, met + timedelta(7)}
    return None


# ---------- checks ----------

@dataclass
class Result:
    errors: list = field(default_factory=list)
    warnings: list = field(default_factory=list)
    missed: list = field(default_factory=list)


def cited(items):
    return [i.get("line") for i in items if isinstance(i, dict)]


def check(notes, data):
    out = Result()
    meeting = data.get("meeting") if isinstance(data.get("meeting"), dict) else {}
    try:
        met = date.fromisoformat(str(meeting.get("date")))
    except ValueError:
        met = None
    tickets = data.get("tickets")
    if not isinstance(tickets, list):
        raise InputError("tickets must be a list")
    seen, used = {}, set()

    def quote_ok(where, item):
        """A quote must be on the line it cites."""
        if not isinstance(item, dict):
            out.errors.append(f"{where}: evidence must be an object with line and quote")
            return False
        text, quote = notes.line(item.get("line")), str(item.get("quote") or "")
        if text is None:
            out.errors.append(f"{where}: line {item.get('line')} is not in the notes")
        elif len(fold(quote)) < 8 and fold(quote) != fold(text):
            out.errors.append(f"{where}: the quote for line {item['line']} is too short to prove anything")
        elif fold(quote) not in fold(text):
            real = [n for n, other in enumerate(notes.lines, 1) if fold(quote) in fold(other)]
            hint = f"; those words are on line {real[0]}" if real else "; those words are nowhere in the notes"
            out.errors.append(f"{where}: the quote is not on line {item['line']}{hint}")
        else:
            used.add(item["line"])
            return True
        return False

    def said_ok(where, item):
        """A detail must cite a line that contains the words it came from."""
        text, said = notes.line(item.get("line")), fold(str(item.get("said") or ""))
        if text is None:
            out.errors.append(f"{where}: line {item.get('line')} is not in the notes")
        elif not said or said not in fold(text):
            out.errors.append(f"{where}: line {item['line']} does not say “{item.get('said') or ''}”")
        else:
            used.add(item["line"])
            return True
        return False

    for i, t in enumerate(tickets, 1):
        if not isinstance(t, dict):
            out.errors.append(f"Ticket {i}: must be an object")
            continue
        title = " ".join(str(t.get("title") or "").split())
        name = f"Ticket {i} “{title[:50]}”"
        if not title or len(title) > 120 or title[0] in "=+-@":
            out.errors.append(f"{name}: the title must be 1 to 120 characters and not start with = + - or @")
        if fold(title) in seen:
            out.errors.append(f"{name}: same title as ticket {seen[fold(title)]}")
        seen.setdefault(fold(title), i)
        if plain(t.get("description"))[:1] in tuple("=+-@"):      # spreadsheets run these as formulas
            out.errors.append(f"{name}: the description must not start with = + - or @")
        if t.get("type") not in TYPES:
            out.errors.append(f"{name}: type must be one of {', '.join(TYPES)}")
        if t.get("status") not in ("agreed", "proposed"):
            out.errors.append(f"{name}: status must be agreed or proposed")

        evidence = t.get("evidence") if isinstance(t.get("evidence"), list) else []
        if not evidence:
            out.errors.append(f"{name}: no evidence from the notes")
        good = [e["line"] for e in evidence if quote_ok(name, e)]
        if t.get("status") == "agreed":
            for n in good:
                doubt = DOUBT.search(fold(notes.line(n)))
                if doubt:
                    out.warnings.append(f"{name}: marked agreed, but line {n} says “{doubt.group()}”")

        owner = t.get("owner")
        if owner is not None:
            who = str(owner.get("name") or "").strip() if isinstance(owner, dict) else ""
            text = notes.line(owner.get("line")) if isinstance(owner, dict) else None
            if not who or text is None:
                out.errors.append(f"{name}: owner needs a name and a line in the notes, or null")
            elif not re.search(rf"(?<!\w){re.escape(fold(who))}(?!\w)", fold(text)):
                out.errors.append(f"{name}: line {owner['line']} does not mention the owner {who}")
            else:
                used.add(owner["line"])
                speaker = notes.speaker(owner["line"])
                elsewhere = fold(text).replace(fold(speaker), "", 1) if speaker else fold(text)
                if fold(speaker) == fold(who) and fold(who) not in elsewhere and not re.search(r"\b(i|i'll|i'm|me|my|mine|we|we'll|yes|yep|sure|ok|okay)\b", elsewhere):
                    out.warnings.append(f"{name}: {who} speaks on line {owner['line']} but may not be taking this on")

        due = t.get("due")
        if due is not None:
            due = due if isinstance(due, dict) else {}
            try:
                when = date.fromisoformat(str(due.get("date")))
            except ValueError:
                when = None
                out.errors.append(f"{name}: due date must look like 2027-01-31, or be null")
            if when and said_ok(f"{name}, due date", due):
                allowed = due_dates(due["said"], met or date.today())
                if met is None and not re.search(r"\d{4}", due["said"]):
                    out.errors.append(f"{name}: the meeting date is needed to work out “{due['said']}”")
                elif allowed is None:
                    out.warnings.append(f"{name}: check by hand that “{due['said']}” means {when}")
                elif when not in allowed:
                    want = " or ".join(str(d) for d in sorted(allowed)) or "no real date"
                    out.errors.append(f"{name}: “{due['said']}” means {want}, not {when}")
                elif len(allowed) > 1:
                    out.warnings.append(f"{name}: “{due['said']}” could mean {' or '.join(str(d) for d in sorted(allowed))}")

        priority = t.get("priority")
        if priority is not None:
            if not isinstance(priority, dict) or priority.get("level") not in PRIORITIES:
                out.errors.append(f"{name}: priority level must be one of {', '.join(PRIORITIES)}, or null")
            else:
                said_ok(f"{name}, priority", priority)

        criteria = t.get("acceptance") if isinstance(t.get("acceptance"), list) else []
        firm = []
        for c in criteria:
            if not isinstance(c, dict) or not str(c.get("text") or "").strip():
                out.errors.append(f"{name}: each acceptance criterion needs text")
            elif c.get("suggested") is True:
                continue
            elif notes.line(c.get("line")) is None:
                out.errors.append(f"{name}: criterion “{c['text']}” must cite a line or be marked suggested")
            else:
                used.add(c["line"])
                firm.append(c)

        support = " ".join(notes.line(n) or "" for n in good + cited(firm))
        known = set(re.findall(r"\d+(?:[.,]\d+)*", support)) | {str(v) for w, v in NUMBERS.items() if re.search(rf"\b{w}\b", support.lower())}
        claims = " ".join([title, str(t.get("description") or "")] + [str(c["text"]) for c in firm])
        for number in dict.fromkeys(re.findall(r"\d+(?:[.,]\d+)*", claims)):
            if number not in known:
                out.errors.append(f"{name}: the number {number} is not in the lines it cites")

    for kind in ("decisions", "questions"):
        for i, item in enumerate(data.get(kind) or [], 1):
            label = f"{kind[:-1].capitalize()} {i}"
            rows = item.get("evidence") if isinstance(item, dict) else None
            if not rows or not str(item.get("text") or "").strip():
                out.errors.append(f"{label}: needs text and evidence")
                continue
            for e in rows:
                quote_ok(label, e)
    skipped = set()
    for item in data.get("ignored") or []:
        if isinstance(item, dict) and notes.line(item.get("line")) is not None and str(item.get("why") or "").strip():
            skipped.add(item["line"])
        else:
            out.errors.append("Each ignored entry needs a real line and a reason")
    for n, text in enumerate(notes.lines, 1):
        if n not in used and n not in skipped and COMMITMENT.search(fold(text)):
            out.missed.append((n, text.strip()))
    return out


# ---------- output ----------

def plain(text):
    return " ".join(str(text or "").split())


def body(t, notes, source, style):
    """Ticket text. style is 'md' or 'jira'."""
    bold = (lambda s: f"**{s}**") if style == "md" else (lambda s: f"*{s}*")
    bullet = "- " if style == "md" else "* "
    if style == "md":                       # do not notify people or link issues by accident
        def safe(s):
            return re.sub(r"([@#])(?=\w)", "\\1\u200b", plain(s)).replace("<", "&lt;")
    else:
        def safe(s):
            return re.sub(r"([{}\[\]|])", r"\\\1", plain(s))
    out = []
    if t["status"] == "proposed":
        out += [bold("Proposed in the meeting, not agreed."), ""]
    if t.get("description"):
        out += [safe(t["description"]), ""]
    if t.get("acceptance"):
        out.append(bold("Acceptance criteria"))
        out.append("")
        for c in t["acceptance"]:
            out.append(bullet + safe(c["text"]) + (" (suggested, not from the meeting)" if c.get("suggested") else f" (line {c['line']})"))
        out.append("")
    out += [bold("Details"), ""]
    owner, due, priority = t.get("owner"), t.get("due"), t.get("priority")
    out.append(bullet + (f"Owner: {safe(owner['name'])} (line {owner['line']})" if owner else "Owner: not decided in the meeting"))
    out.append(bullet + (f"Due: {due['date']}, from “{safe(due['said'])}” (line {due['line']})" if due else "Due: not decided in the meeting"))
    if priority:
        out.append(bullet + f"Priority: {priority['level']}, from “{safe(priority['said'])}” (line {priority['line']})")
    out += ["", bold(f"From the notes ({safe(source)})"), ""]
    for e in t["evidence"]:
        out.append(bullet + f"line {e['line']}: “{safe(notes.line(e['line']))}”")
    return "\n".join(out)


def chosen(data, include_proposed):
    return [t for t in data["tickets"] if include_proposed or t["status"] == "agreed"]


def review(data, notes, result, source):
    meeting = data.get("meeting") or {}
    out = [f"# {plain(meeting.get('title')) or 'Meeting'}", "", f"Meeting date: {meeting.get('date') or 'not given'}. Source: {source}", ""]
    for status, heading in (("agreed", "Agreed"), ("proposed", "Proposed, not agreed")):
        group = [t for t in data["tickets"] if t["status"] == status]
        if group:
            out += [f"## {heading}", ""]
            for t in group:
                out += [f"### {t['type']}: {plain(t['title'])}", "", body(t, notes, source, "md"), ""]
    for key, heading in (("decisions", "Decisions"), ("questions", "Open questions")):
        if data.get(key):
            out += [f"## {heading}", ""]
            out += [f"- {plain(d['text'])} (line {', '.join(str(n) for n in cited(d['evidence']))})" for d in data[key]] + [""]
    notices = result.warnings + [f"Line {n} may hold a task that is not covered: “{text}”" for n, text in result.missed]
    if notices:
        out += ["## Check these", ""] + [f"- {n}" for n in notices] + [""]
    return "\n".join(out).rstrip() + "\n"


def write_jira(path, tickets, notes, source, people):
    with open(path, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["Summary", "Issue Type", "Description", "Assignee", "Due Date", "Priority", "Labels"])
        for t in tickets:
            w.writerow([plain(t["title"]), t["type"], body(t, notes, source, "jira"),
                        people.get(t["owner"]["name"], "") if t.get("owner") else "",
                        t["due"]["date"] if t.get("due") else "", t["priority"]["level"] if t.get("priority") else "", "from-meeting"])


def ticket_key(t):
    return hashlib.sha256(json.dumps([fold(t["title"]), cited(t["evidence"])]).encode()).hexdigest()[:12]


def github(args, data, notes, people):
    if not re.fullmatch(r"[\w.-]+/[\w.-]+", args.repo):
        raise InputError("--repo must look like OWNER/NAME")
    log = Path(args.tickets).with_suffix(".github.json")
    done = read_json(log) if log.exists() else {}
    source = Path(args.notes).name
    for t in chosen(data, args.include_proposed):
        key, title = f"{args.repo}:{ticket_key(t)}", plain(t["title"])
        if key in done:
            print(f"already created: {title}  {done[key]}")
            continue
        command = ["gh", "issue", "create", "--repo", args.repo, "--title", title, "--body-file", "-"]
        login = people.get(t["owner"]["name"]) if t.get("owner") else None
        if login:
            command += ["--assignee", login]
        if not args.create:
            print(f"would create in {args.repo}: {title}" + (f"  (assign {login})" if login else ""))
            continue
        try:
            made = subprocess.run(command, input=body(t, notes, source, "md"), text=True, encoding="utf-8", capture_output=True)
        except FileNotFoundError as exc:
            raise InputError("the GitHub CLI (gh) is not installed") from exc
        if made.returncode:
            raise InputError(f"GitHub refused “{title}”: {made.stderr.strip()}")
        done[key] = made.stdout.strip()
        log.write_text(json.dumps(done, indent=2) + "\n", encoding="utf-8")
        print(f"created: {title}  {done[key]}")
    if not args.create:
        print("Nothing was created. Add --create to create them.")


def show(result, tickets):
    for e in result.errors:
        print(f"ERROR    {e}")
    for w in result.warnings:
        print(f"CHECK    {w}")
    for n, text in result.missed:
        print(f"MISSED?  line {n}: {text}")
    print(f"{len(tickets)} tickets, {len(result.errors)} errors, {len(result.warnings)} to check, {len(result.missed)} lines possibly missed")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Check tickets against meeting notes, then export them.")
    sub = parser.add_subparsers(dest="command", required=True)
    for name, text in (("lines", "print the notes with line numbers"), ("check", "check tickets against the notes"),
                       ("export", "write TICKETS.md and jira.csv"), ("github", "create GitHub issues")):
        p = sub.add_parser(name, help=text)
        p.add_argument("notes")
        if name != "lines":
            p.add_argument("tickets")
        if name in ("export", "github"):
            p.add_argument("--people", help='JSON file such as {"Priya": "priya@example.com"}')
            p.add_argument("--include-proposed", action="store_true", help="also export tickets nobody agreed to")
        if name == "export":
            p.add_argument("--out", default="tickets-out")
        if name == "github":
            p.add_argument("--repo", required=True, metavar="OWNER/NAME")
            p.add_argument("--create", action="store_true", help="really create the issues (default: preview)")
    args = parser.parse_args(argv)
    try:
        notes = read_notes(args.notes)
        if args.command == "lines":
            for n, text in enumerate(notes.lines, 1):
                print(f"{n:4}  {text}")
            return 0
        data = read_json(args.tickets)
        result = check(notes, data)
        if args.command == "check" or result.errors:
            show(result, data["tickets"])
            if result.errors and args.command != "check":
                print("Nothing was exported.")
            return 1 if result.errors else 0
        people = read_json(args.people) if args.people else {}
        if args.command == "github":
            github(args, data, notes, people)
            return 0
        out, source = Path(args.out), Path(args.notes).name
        out.mkdir(parents=True, exist_ok=True)
        (out / "TICKETS.md").write_text(review(data, notes, result, source), encoding="utf-8")
        ready = chosen(data, args.include_proposed)
        write_jira(out / "jira.csv", ready, notes, source, people)
        print(f"{len(ready)} tickets in {out}/jira.csv, {len(data['tickets']) - len(ready)} proposed tickets left out")
        print(f"Review {out}/TICKETS.md first: {len(result.warnings) + len(result.missed)} things to check")
        return 0
    except InputError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    sys.exit(main())
