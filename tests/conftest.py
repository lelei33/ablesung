import datetime as dt

import pytest

from app import db as datenbank


def D(text):
    return dt.date.fromisoformat(text)


@pytest.fixture
def db(tmp_path):
    verbindung = datenbank.oeffne(tmp_path / "test.db")
    yield verbindung
    verbindung.close()
