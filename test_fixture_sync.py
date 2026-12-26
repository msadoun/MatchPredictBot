"""Upcoming ESPN fixtures are imported automatically and survive reseeding."""

import importlib
import os
import tempfile
from datetime import datetime, timedelta
from unittest.mock import patch


def _fresh():
    os.environ["DATABASE_PATH"] = tempfile.mktemp(suffix=".db")
    import config
    import database as db
    import fixture_sync as fs

    importlib.reload(config)
    importlib.reload(db)
    db.init_db()
    importlib.reload(fs)
    db.seed_league_season_matches()
    return db, fs


def _event(event_id, home, away, kickoff, status="STATUS_SCHEDULED"):
    return {
        "id": str(event_id),
        "date": kickoff.strftime("%Y-%m-%dT%H:%MZ"),
        "status": {"type": {"name": status}},
        "competitions": [
            {
                "date": kickoff.strftime("%Y-%m-%dT%H:%MZ"),
                "competitors": [
                    {"homeAway": "home", "team": {"displayName": home}},
                    {"homeAway": "away", "team": {"displayName": away}},
                ],
            }
        ],
    }


def _fetcher(data):
    def fetch(league, month):
        events = data.get(league, [])
        if events is None:
            return None
        return [
            event for event in events
            if event["date"][:7].replace("-", "") == month
        ]
    return fetch


def _find(db, home, away):
    return [
        m for m in db.list_matches(open_only=False, limit=None)
        if (m.home_team, m.away_team) == (home, away)
    ]


def test_imports_upcoming_fixtures_and_preserves_predictions():
    db, fs = _fresh()
    now = datetime.utcnow().replace(second=0, microsecond=0)
    data = {
        "eng.1": [
            _event(1, "Hull City", "Liverpool", now + timedelta(hours=8)),
            _event(2, "Fulham", "Everton", now + timedelta(hours=5)),
        ],
        "uefa.champions": [
            _event(3, "Lens", "Manchester City", now + timedelta(days=20)),
        ],
    }
    with patch.object(fs, "_fetch_month", side_effect=_fetcher(data)):
        assert fs.sync_upcoming_fixtures(force=True) == {"added": 2, "updated": 0}
        assert fs.sync_upcoming_fixtures(force=True) == {"added": 0, "updated": 0}

    match = _find(db, "هال", "ليفربول")[0]
    visible = {m.id for m in db.list_next_open_match_per_league_club()}
    assert match.id in visible
    assert not _find(db, "فولهام", "إيفرتون")
    ucl = _find(db, "لانس", "مانشستر سيتي")[0]
    assert ucl.id not in visible

    user = db.upsert_user(100, "fan", "Fan")
    db.save_prediction(user.id, match.id, 1, 2)

    # A rescheduled match keeps its id and predictions.
    moved = now + timedelta(hours=10)
    data["eng.1"][0] = _event(1, "Hull City", "Liverpool", moved)
    with patch.object(fs, "_fetch_month", side_effect=_fetcher(data)):
        assert fs.sync_upcoming_fixtures(force=True)["updated"] == 1
    updated = db.get_match(match.id)
    assert updated.kickoff_at.startswith(moved.strftime("%Y-%m-%dT%H:%M"))
    assert db.get_user_prediction(user.id, match.id).home_score == 1

    # ESPN outage and repeated seeding retain imported matches.
    with patch.object(fs, "_fetch_month", return_value=None):
        assert fs.sync_upcoming_fixtures(force=True) == {"added": 0, "updated": 0}
    db.seed_league_season_matches()
    db.backfill_match_kickoff_times()
    assert db.get_match(match.id).kickoff_at == updated.kickoff_at

    # Final scores are stored on the imported match.
    import results_sync as rs

    importlib.reload(rs)
    result = {
        "date": moved.strftime("%Y-%m-%d"),
        "home_ar": "هال",
        "away_ar": "ليفربول",
        "home_score": 1,
        "away_score": 2,
        "league": "eng.1",
    }
    with patch.object(rs, "_iter_scoreboard_results", return_value=[result]):
        assert rs.restore_match_result_from_espn(match.id)
    assert db.get_match(match.id).away_score == 2
    assert db.get_user_prediction(user.id, match.id).points == 3


def test_postponed_fixture_closes_and_admin_closure_survives_reschedule():
    db, fs = _fresh()
    now = datetime.utcnow().replace(second=0, microsecond=0)
    data = {
        "eng.1": [
            _event(1, "Hull City", "Liverpool", now + timedelta(hours=8)),
            _event(2, "Newcastle United", "Manchester City", now + timedelta(hours=9)),
        ]
    }
    with patch.object(fs, "_fetch_month", side_effect=_fetcher(data)):
        fs.sync_upcoming_fixtures(force=True)
        liverpool = _find(db, "هال", "ليفربول")[0]
        city = _find(db, "نيوكاسل", "مانشستر سيتي")[0]
        db.close_match(city.id)

        data["eng.1"][0] = _event(
            1, "Hull City", "Liverpool", now + timedelta(hours=8), "STATUS_POSTPONED"
        )
        data["eng.1"][1] = _event(
            2, "Newcastle United", "Manchester City", now + timedelta(hours=11)
        )
        fs.sync_upcoming_fixtures(force=True)
        db.sync_match_open_flags()

        assert not db.get_match(liverpool.id).is_open
        assert not db.match_accepts_predictions(db.get_match(liverpool.id))
        assert not db.get_match(city.id).is_open

        data["eng.1"][0] = _event(
            1, "Hull City", "Liverpool", now + timedelta(hours=12)
        )
        fs.sync_upcoming_fixtures(force=True)
        assert db.match_accepts_predictions(db.get_match(liverpool.id))


def test_same_teams_in_another_competition_remain_separate():
    db, fs = _fresh()
    now = datetime.utcnow().replace(second=0, microsecond=0)
    old = _find(db, "تشيلسي", "ليفربول")[0]
    db.set_match_result(old.id, 3, 0)

    data = {
        "uefa.champions": [
            _event(10, "Chelsea", "Liverpool", now + timedelta(hours=24)),
        ]
    }
    with patch.object(fs, "_fetch_month", side_effect=_fetcher(data)):
        fs.sync_upcoming_fixtures(force=True)

    db.seed_league_season_matches()
    db.backfill_match_kickoff_times()
    matches = _find(db, "تشيلسي", "ليفربول")
    assert len(matches) == 2
    previous = db.get_match(old.id)
    assert (previous.home_score, previous.away_score) == (3, 0)
    assert previous.kickoff_at == old.kickoff_at
    new = next(m for m in matches if m.id != old.id)
    assert new.home_score is None
    assert "دوري أبطال أوروبا" in new.kickoff_at
    assert new.id in {m.id for m in db.list_next_open_match_per_league_club()}


def test_static_fixture_is_not_duplicated():
    db, fs = _fresh()
    kickoff = datetime(2026, 12, 26, 17, 30)
    from dataclasses import replace
    import league_season

    original = league_season.LEAGUE_SEASON_FIXTURES[0]
    fixture = replace(
        original,
        home="هال",
        away="ليفربول",
        date="2026-12-26",
        kickoff_utc="2026-12-26T17:30:00",
        group="الجولة 17 · الدوري الإنجليزي",
        club="ليفربول",
    )
    data = {"eng.1": [_event(1, "Hull City", "Liverpool", kickoff)]}
    with patch.object(
        league_season,
        "LEAGUE_SEASON_FIXTURES",
        [*league_season.LEAGUE_SEASON_FIXTURES, fixture],
    ), patch.object(fs, "_fetch_month", side_effect=_fetcher(data)):
        assert fs.sync_upcoming_fixtures(
            force=True, now=datetime(2026, 12, 26, 9, 0)
        ) == {"added": 0, "updated": 0}
