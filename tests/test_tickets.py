import copy
import csv
import json
import os
import stat
import sys
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "skills/meeting-to-tickets/scripts"))
import tickets as tool  # noqa: E402

NOTES = ROOT / "examples/notes.txt"
TICKETS = ROOT / "examples/tickets.json"


@pytest.fixture
def data():
    return json.loads(TICKETS.read_text(encoding="utf-8"))


def run(data, notes=None):
    return tool.check(tool.Notes(notes) if notes else tool.read_notes(NOTES), data)


def test_example_passes_and_reports_the_missed_task(data):
    r = run(data)
    assert r.errors == [] and r.warnings == []
    assert [n for n, _ in r.missed] == [14]


# Typical mistakes an AI makes when it writes tickets, planted one at a time.
def edit(path, value):
    def apply(t):
        *keys, last = path
        for k in keys:
            t = t[k]
        t[last] = value
    return apply


PLANTED = {
    "invented quote": (edit(["evidence", 0, "quote"], "Coupon codes fail for every single customer"), "nowhere in the notes"),
    "right quote, wrong line": (edit(["evidence", 0, "line"], 8), "those words are on line 4"),
    "line that does not exist": (edit(["evidence", 0, "line"], 99), "not in the notes"),
    "quote too short to prove anything": (edit(["evidence", 0, "quote"], "about"), "too short"),
    "no evidence": (edit(["evidence"], []), "no evidence"),
    "owner nobody named": (edit(["owner"], {"name": "Ravi", "line": 6}), "does not mention the owner Ravi"),
    "owner from another line": (edit(["owner"], {"name": "Meera", "line": 6}), "does not mention the owner Meera"),
    "due date worked out wrongly": (edit(["due", "date"], "2027-01-09"), "means 2027-01-08, not 2027-01-09"),
    "due date nobody said": (edit(["due"], {"date": "2027-01-15", "line": 6, "said": "next Friday"}), "does not say"),
    "priority nobody said": (edit(["priority"], {"level": "Highest", "line": 5, "said": "critical"}), "does not say"),
    "changed number": (edit(["description"], "Coupon codes fail for 18% of orders."), "number 18"),
    "invented number in the title": (edit(["title"], "Accept coupon codes within 200 ms"), "number 200"),
    "invented requirement": (edit(["acceptance", 0], {"text": "Works offline"}), "must cite a line or be marked suggested"),
}


@pytest.mark.parametrize("name", PLANTED)
def test_planted_mistake_is_blocked(data, name, tmp_path, capsys):
    change, message = PLANTED[name]
    change(data["tickets"][0])
    assert any(message in e for e in run(data).errors), run(data).errors
    path = tmp_path / "t.json"
    path.write_text(json.dumps(data))
    assert tool.main(["export", str(NOTES), str(path), "--out", str(tmp_path / "out")]) == 1
    assert "Nothing was exported" in capsys.readouterr().out and not (tmp_path / "out").exists()


def test_idea_marked_agreed_is_flagged(data):
    data["tickets"][2]["status"] = "agreed"
    assert any("maybe" in w for w in run(data).warnings) and any("let's not" in w for w in run(data).warnings)


def test_speaker_is_not_automatically_the_owner(data):
    data["tickets"][0]["owner"] = {"name": "Priya", "line": 7}
    assert any("may not be taking this on" in w for w in run(data).warnings)


def test_duplicate_and_formula_titles(data):
    data["tickets"].append(copy.deepcopy(data["tickets"][0]))
    data["tickets"][1]["title"] = '=HYPERLINK("http://x")'
    text = " ".join(run(data).errors)
    assert "same title as ticket 1" in text and "not start with" in text


def test_ignored_line_needs_a_reason(data):
    data["ignored"] = [{"line": 14, "why": "Already done"}]
    assert run(data).missed == []
    data["ignored"] = [{"line": 14}]
    assert run(data).errors


@pytest.mark.parametrize("said, expected", [
    ("by Friday", ["2027-01-08"]), ("tomorrow", ["2027-01-07"]), ("by EOD", ["2027-01-06"]),
    ("day after tomorrow", ["2027-01-08"]), ("in two weeks", ["2027-01-20"]), ("in 3 days", ["2027-01-09"]),
    ("end of the week", ["2027-01-08"]), ("next Friday", ["2027-01-08", "2027-01-15"]),
    ("Wednesday", ["2027-01-06", "2027-01-13"]), ("20 January", ["2027-01-20"]), ("Jan 20th", ["2027-01-20"]),
    ("5 January", ["2028-01-05"]), ("3rd of Feb 2027", ["2027-02-03"]), ("2027-02-01", ["2027-02-01"]), ("31 February", []),
])
def test_dates(said, expected):
    assert sorted(str(d) for d in tool.due_dates(said, date(2027, 1, 6))) == expected


def test_unknown_date_phrase_is_left_to_a_person(data):
    assert tool.due_dates("before the monsoon", date(2027, 1, 6)) is None


@pytest.mark.parametrize("line, who", [
    ("Priya: hello", "Priya"), ("[00:12] Priya Rao: hi", "Priya Rao"), ("00:01:02 - Sam: hi", "Sam"),
    ("<v Meera>hi</v>", "Meera"), ("- Arjun (Backend): hi", "Arjun"), ("no speaker here", ""), ("see http://x.com", ""),
])
def test_speakers(line, who):
    assert tool.Notes(line).speaker(1) == who


def test_curly_quotes_and_spacing_do_not_matter(data):
    data["tickets"][0]["evidence"][2]["quote"] = "I’ll  fix that and add a TEST by Friday"
    assert run(data).errors == []


def test_jira_csv(tmp_path):
    people = tmp_path / "people.json"
    people.write_text('{"Arjun": "arjun@example.com"}')
    assert tool.main(["export", str(NOTES), str(TICKETS), "--out", str(tmp_path), "--people", str(people)]) == 0
    rows = list(csv.DictReader((tmp_path / "jira.csv").open(encoding="utf-8")))
    assert [r["Assignee"] for r in rows] == ["arjun@example.com", ""]
    assert rows[0]["Due Date"] == "2027-01-08" and rows[1]["Due Date"] == ""
    assert not any("retry" in r["Summary"] for r in rows)


def fake_gh(tmp_path, monkeypatch):
    log = tmp_path / "calls.txt"
    exe = tmp_path / "gh"
    exe.write_text(f'#!{sys.executable}\nimport sys, json\nopen({str(log)!r}, "a").write(json.dumps([sys.argv[1:], sys.stdin.read()]) + "\\n")\n'
                   'print("https://github.com/o/r/issues/1")\n')
    exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    return lambda: [json.loads(x) for x in log.read_text().splitlines()] if log.exists() else []


@pytest.mark.skipif(os.name == "nt", reason="uses a script as gh")
def test_github_previews_then_creates_once(tmp_path, monkeypatch, capsys, data):
    calls = fake_gh(tmp_path, monkeypatch)
    data["tickets"][0]["description"] = "Ask @octocat; $(touch hacked)"
    path = tmp_path / "t.json"
    path.write_text(json.dumps(data))
    command = ["github", str(NOTES), str(path), "--repo", "o/r"]
    assert tool.main(command) == 0 and calls() == []
    assert "Nothing was created" in capsys.readouterr().out
    assert tool.main(command + ["--create"]) == 0
    assert tool.main(command + ["--create"]) == 0
    assert len(calls()) == 2                              # the second run creates nothing new
    assert "@octocat" not in calls()[0][1] and "$(touch hacked)" in calls()[0][1]
    assert "already created" in capsys.readouterr().out


def test_unreadable_input(tmp_path, capsys):
    bad = tmp_path / "bad.json"
    bad.write_text("[]")
    assert tool.main(["check", str(NOTES), str(bad)]) == 2
    assert tool.main(["check", str(tmp_path / "none"), str(TICKETS)]) == 2


def test_committed_example_is_current(tmp_path):
    tool.main(["export", str(NOTES), str(TICKETS), "--out", str(tmp_path)])
    for name in ("TICKETS.md", "jira.csv"):
        assert (tmp_path / name).read_bytes() == (ROOT / "examples/output" / name).read_bytes()
