"""Regression coverage for WAL stale-snapshot upgrades and writer admission."""
from __future__ import annotations

import sqlite3

import pytest


def _database(path):
    owner = sqlite3.connect(path, timeout=0)
    owner.execute("PRAGMA journal_mode=WAL")
    owner.execute(
        "CREATE TABLE counter (id INTEGER PRIMARY KEY, value INTEGER NOT NULL)"
    )
    owner.execute("INSERT INTO counter VALUES (1, 0)")
    owner.commit()
    return owner, sqlite3.connect(path, timeout=0)


def test_stale_read_snapshot_cannot_be_upgraded_after_another_commit(tmp_path):
    owner, reader = _database(tmp_path / "stale.sqlite")
    try:
        reader.execute("BEGIN")
        assert reader.execute(
            "SELECT value FROM counter WHERE id = 1"
        ).fetchone()[0] == 0

        owner.execute("UPDATE counter SET value = value + 1 WHERE id = 1")
        owner.commit()

        with pytest.raises(sqlite3.OperationalError) as caught:
            reader.execute("UPDATE counter SET value = value + 1 WHERE id = 1")

        assert getattr(caught.value, "sqlite_errorname", None) == "SQLITE_BUSY_SNAPSHOT"
        assert getattr(caught.value, "sqlite_errorcode", None) == getattr(
            sqlite3, "SQLITE_BUSY_SNAPSHOT", 517
        )
        reader.rollback()

        reader.execute("BEGIN")
        assert reader.execute(
            "SELECT value FROM counter WHERE id = 1"
        ).fetchone()[0] == 1
        reader.execute("UPDATE counter SET value = value + 1 WHERE id = 1")
        reader.commit()
        assert owner.execute(
            "SELECT value FROM counter WHERE id = 1"
        ).fetchone()[0] == 2
    finally:
        reader.close()
        owner.close()


def test_begin_immediate_reserves_writer_slot_before_read_modify_write(tmp_path):
    owner, contender = _database(tmp_path / "immediate.sqlite")
    try:
        owner.execute("BEGIN IMMEDIATE")
        assert owner.execute(
            "SELECT value FROM counter WHERE id = 1"
        ).fetchone()[0] == 0

        with pytest.raises(sqlite3.OperationalError) as caught:
            contender.execute("BEGIN IMMEDIATE")
        assert getattr(caught.value, "sqlite_errorname", None) == "SQLITE_BUSY"

        owner.execute("UPDATE counter SET value = value + 1 WHERE id = 1")
        owner.commit()

        contender.execute("BEGIN IMMEDIATE")
        assert contender.execute(
            "SELECT value FROM counter WHERE id = 1"
        ).fetchone()[0] == 1
        contender.execute("UPDATE counter SET value = value + 1 WHERE id = 1")
        contender.commit()
        assert owner.execute(
            "SELECT value FROM counter WHERE id = 1"
        ).fetchone()[0] == 2
    finally:
        contender.close()
        owner.close()
