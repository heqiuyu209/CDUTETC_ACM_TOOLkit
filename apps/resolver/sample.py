import json
from datetime import datetime, timedelta, timezone


def sample():
    events = []
    start = datetime(2025, 1, 1, 8, tzinfo=timezone.utc)

    def stamp(minutes):
        return (start + timedelta(minutes=minutes)).isoformat()

    def add(kind, **row):
        events.append(json.dumps({"type": kind, "data": row}))

    add("contest", id="practice", name="Practice Cup", duration="2:00:00",
        scoreboard_freeze_duration="0:45:00", start_time=stamp(0), penalty_time=20)
    add("groups", id="A1", name="Regular")
    add("groups", id="A3", name="Star")
    add("languages", id="cpp", name="C++")
    for code in ("AC", "WA"):
        add("judgement-types", id=code, name=code, solved=code == "AC", penalty=code == "WA")
    for i, letter in enumerate("ABC"):
        add("problems", id=letter, name=letter, ordinal=i, label=letter, test_data_count=10)
    for n in range(1, 10):
        add("teams", id=str(n), label=str(n), name=f"Team {n:02}", group_ids=["A3" if n == 9 else "A1"])
        for k, letter in enumerate("ABC"):
            minutes = 6 * n + 32 * k
            if n > 8 - 2 * k and n != 9:
                continue
            sid = str(n * 10 + k)
            when = f"{minutes // 60}:{minutes % 60:02}:00"
            add("submissions", id=sid, team_id=str(n), problem_id=letter, language_id="cpp",
                contest_time=when, time=stamp(minutes))
            add("judgements", id=sid, submission_id=sid, start_time=stamp(minutes), end_time=stamp(minutes),
                start_contest_time=when, end_contest_time=when, judgement_type_id="WA" if n == 2 and k == 2 else "AC")
    add("state", started=stamp(0), frozen=stamp(75), ended=stamp(120), finalized=stamp(121))
    return ("\n".join(events) + "\n").encode()
