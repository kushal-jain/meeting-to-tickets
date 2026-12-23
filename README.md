# Meeting to Tickets

Turn meeting notes into Jira or GitHub tickets, without the invented parts.

AI is good at writing tickets from notes. It is also good at adding an owner
nobody named or a date nobody agreed to. Here, Claude writes the tickets and a
separate script checks each one against the notes. If a quote, owner, date or
number isn't there, nothing is exported.

## What you get

From this in the [sample notes](examples/notes.txt):

```text
4  Priya: Coupon codes fail at checkout for about 8% of orders. This is urgent.
5  Arjun: I found it. The code is rejected when it has a trailing space.
6  Arjun: I'll fix that and add a test by Friday.
```

you get a ticket that shows where each detail came from:

> **Bug: Accept coupon codes with trailing spaces**
>
> - Owner: Arjun (line 6)
> - Due: 2027-01-08, from "by Friday" (line 6)
> - Priority: High, from "urgent" (line 4)
> - A code with a trailing space is accepted (line 5)
> - Leading spaces are ignored too (suggested, not from the meeting)

If the AI gets it wrong, the export stops:

```text
ERROR    Ticket 1: line 6 does not mention the owner Ravi
ERROR    Ticket 1: “by Friday” means 2027-01-08, not 2027-01-11
ERROR    Ticket 1: the number 18 is not in the lines it cites
Nothing was exported.
```

It also points out what may have been left out:

```text
MISSED?  line 14: Meera: Please update the help page for the new coupon rules.
```

See the [full output](examples/output/TICKETS.md) and the
[Jira file](examples/output/jira.csv).

## Use it with Claude Code

Install it once, from inside Claude Code:

```
/plugin marketplace add kushal-jain/meeting-to-tickets
/plugin install meeting-to-tickets@meeting-to-tickets
```

Start a new session in the folder that has your notes, then ask in plain words:

> Turn notes.txt into Jira tickets.

> What did we agree in this meeting, and what was only an idea?

> Create GitHub issues in my-name/my-repo from these notes.

Claude shows you the result first. It previews GitHub issues and creates them only
after you say yes.

## Use it from the command line

You need Python 3.10 or later. There is nothing else to install.

**1. Try the example**

```bash
git clone https://github.com/kushal-jain/meeting-to-tickets.git
cd meeting-to-tickets
python3 skills/meeting-to-tickets/scripts/tickets.py check examples/notes.txt examples/tickets.json
```

**2. Break it on purpose.** Open `examples/tickets.json`, change an owner, a date or
a number, and run the same command again.

**3. Export**

```bash
python3 skills/meeting-to-tickets/scripts/tickets.py export examples/notes.txt examples/tickets.json --out tickets-out
```

The script checks and exports `tickets.json`; it doesn't write it. Claude does that,
or you can write it by hand or with another AI. The format is described in
[SKILL.md](skills/meeting-to-tickets/SKILL.md).

### Import into Jira

1. Review `tickets-out/TICKETS.md`.
2. Import `tickets-out/jira.csv` with Jira's CSV importer.
3. When it asks for the date format, enter `yyyy-MM-dd`.

To fill in assignees, pass `--people people.json`, which maps names in the notes to
Jira users: `{"Arjun": "arjun@example.com"}`.

### Create GitHub issues

This needs the [GitHub CLI](https://cli.github.com), signed in.

```bash
# Preview
python3 skills/meeting-to-tickets/scripts/tickets.py github notes.txt tickets.json --repo OWNER/NAME
# Create
python3 skills/meeting-to-tickets/scripts/tickets.py github notes.txt tickets.json --repo OWNER/NAME --create
```

Running it again skips issues it already created. Names such as `@someone` in the
notes don't notify anyone.

## What is checked

| Blocked | Flagged for you to check |
|---|---|
| Quotes that aren't on the line they cite | "Agreed" tickets whose lines say "maybe" or "not now" |
| Owners the cited line doesn't mention | A speaker listed as owner who may not have taken the task |
| Due dates that don't match the words used | Phrases with two meanings, such as "next Friday" |
| Priorities with no words behind them | Lines that sound like a task but aren't covered |
| Numbers that aren't in the cited lines | |
| Requirements that are neither cited nor marked "suggested" | |

Ideas nobody agreed to are kept apart, and left out of the export unless you add
`--include-proposed`.

## How well does it work?

The tests plant 13 typical AI mistakes in a good ticket, one at a time, and all 13
are blocked. These are mistakes I chose, so this shows that the checks work, not
that they catch everything.

I haven't measured how often Claude's first draft is right, or tried the CSV in a
live Jira project yet.

## Limits

- It can't tell when a real quote is misread. Review the tickets before you import.
- Date words, doubt words and the "missed" check work in English only.
- "Missed" lines are found by common phrases, so it can miss tasks and flag lines
  that aren't tasks.
- Tickets contain lines from your notes. Check for private remarks before sharing.

## Development

```bash
pip install pytest
pytest
```

MIT licensed.
