"""ESPN finished detection must read event and competition status."""

import importlib
import os
import tempfile


def _fresh():
    path = tempfile.mktemp(suffix=".db")
    os.environ["DATABASE_PATH"] = path
    import config
    import database as db
    import results_sync as rs

    importlib.reload(config)
    importlib.reload(db)
    db.init_db()
    importlib.reload(rs)
    return rs


def test_event_status_full_time_is_finished():
    rs = _fresh()
    event = {
        "status": {
            "type": {
                "name": "STATUS_FULL_TIME",
                "state": "post",
                "completed": True,
                "description": "Full Time",
                "detail": "FT",
            }
        }
    }
    assert rs._event_is_finished(event)


def test_competition_only_status_is_finished():
    rs = _fresh()
    event = {
        "competitions": [
            {
                "status": {
                    "type": {
                        "name": "STATUS_FULL_TIME",
                        "state": "post",
                        "completed": True,
                        "shortDetail": "FT",
                    }
                }
            }
        ]
    }
    assert rs._event_is_finished(event)


def test_second_half_is_not_finished():
    rs = _fresh()
    event = {
        "status": {
            "type": {
                "name": "STATUS_SECOND_HALF",
                "state": "in",
                "completed": False,
                "description": "Second Half",
            }
        }
    }
    assert not rs._event_is_finished(event)
