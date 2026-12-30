"""Moving signup answers from the account to the organization that asked."""

import json

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect, text

from src.core.migrations import alembic_config

SHARED = {"team": "Nurses"}


@pytest.fixture
def migration():
    return ScriptDirectory.from_config(alembic_config()).get_revision("s1g4n7a2w5r8").module


def _config(*fields, version="2.0"):
    section = "customization" if version.startswith("2") else "general"
    return {"config_version": version, section: {"signup_fields": {"fields": list(fields)}}}


@pytest.fixture
def conn(tmp_path):
    """Org 1 asks ``team`` and ``size``, org 2 ``team`` and (switched off)
    ``badge``, org 3 nothing, org 4 ``diet`` in the older config shape."""
    engine = create_engine(f"sqlite:///{tmp_path / 'answers.db'}")
    with engine.begin() as c:
        c.execute(text('CREATE TABLE "user" (id INTEGER PRIMARY KEY, signup_method TEXT, extra_metadata JSON)'))
        c.execute(text("CREATE TABLE organization (id INTEGER PRIMARY KEY)"))
        c.execute(text("CREATE TABLE userorganization (user_id INTEGER, org_id INTEGER)"))
        c.execute(text("CREATE TABLE organizationconfig (org_id INTEGER, config JSON)"))
        for org_id, config in (
            (1, _config({"key": "team"}, {"key": "size"}, "junk", {"label": "no key"})),
            (2, _config({"key": "team"}, {"key": "badge", "enabled": False})),
            (3, None),
            (4, _config({"key": "diet"}, version="1.0")),
        ):
            c.execute(text("INSERT INTO organization VALUES (:o)"), {"o": org_id})
            c.execute(text("INSERT INTO organizationconfig VALUES (:o, :c)"), {"o": org_id, "c": json.dumps(config)})
    with engine.begin() as c, Operations.context(MigrationContext.configure(c)):
        yield c
    engine.dispose()


def add(conn, user_id, metadata, orgs, signup_method="email"):
    conn.execute(text('INSERT INTO "user" VALUES (:i, :s, :m)'),
                 {"i": user_id, "s": signup_method, "m": json.dumps(metadata)})
    for org_id in orgs:
        conn.execute(text("INSERT INTO userorganization VALUES (:u, :o)"), {"u": user_id, "o": org_id})


def stored(conn):
    return {(r.user_id, r.org_id): json.loads(r.answers)
            for r in conn.execute(text("SELECT user_id, org_id, answers FROM org_signup_answers"))}


def account(conn, user_id):
    return json.loads(conn.execute(text('SELECT extra_metadata FROM "user" WHERE id = :i'), {"i": user_id}).scalar())


def test_only_clear_answers_are_copied(conn, migration):
    add(conn, 1, {"team": "Nurses", "elsewhere": "x"}, [1])
    add(conn, 2, {"team": "Nurses", "size": "L", "badge": "7"}, [1, 2])  # both ask team
    add(conn, 3, {"team": "Nurses"}, [1, 3])  # only org 1 asks
    add(conn, 4, {"diet": "vegan"}, [4])
    add(conn, 5, {"signup_fields": {"team": "Ops"}}, [1])
    add(conn, 6, {"team": "Nurses"}, [])
    add(conn, 7, None, [1])
    add(conn, 8, {}, [1])
    add(conn, 9, {"impersonation_shadow": {"org_id": 1}, "team": "x"}, [1])
    add(conn, 10, {"team": "x"}, [1], signup_method="impersonation_shadow")
    before = {i: account(conn, i) for i in range(1, 11)}

    migration.upgrade()

    assert stored(conn) == {
        (1, 1): {"team": "Nurses"},
        (2, 1): {"size": "L"}, (2, 2): {"badge": "7"},
        (3, 1): {"team": "Nurses"}, (3, 3): {},
        (4, 4): {"diet": "vegan"},
        (5, 1): {"team": "Ops"},
    }
    assert {i: account(conn, i) for i in range(1, 11)} == before
    assert [i["name"] for i in inspect(conn).get_indexes("org_signup_answers")] == ["ix_org_signup_answers_user"]


def test_memberships_without_an_organization_are_skipped(conn, migration):
    add(conn, 1, SHARED, [1, None])
    add(conn, 2, SHARED, [None])
    migration.upgrade()
    assert stored(conn) == {(1, 1): SHARED}
    assert migration.copy_answers(conn) == {"people": 0, "copied": 0}


def test_running_the_copy_again_only_adds_new_people(conn, migration):
    add(conn, 1, SHARED, [1])
    add(conn, 2, SHARED, [1, 2])
    migration.upgrade()
    # Joined another org since, or changed an answer: neither is touched.
    conn.execute(text("INSERT INTO userorganization VALUES (1, 2)"))
    conn.execute(text("""UPDATE org_signup_answers SET answers = '{"team": "Edited"}' WHERE user_id = 1"""))
    add(conn, 3, SHARED, [2])  # signed up on the old version during the rollout
    assert migration.copy_answers(conn) == {"people": 1, "copied": 1}
    assert stored(conn) == {(1, 1): {"team": "Edited"}, (2, 1): {}, (2, 2): {}, (3, 2): SHARED}
    assert migration.copy_answers(conn) == {"people": 0, "copied": 0}


def test_table_already_there(conn, migration):
    add(conn, 1, SHARED, [1])
    migration.upgrade()
    migration.upgrade()
    assert stored(conn) == {(1, 1): SHARED}


def test_downgrade_merges_answers_back(conn, migration):
    add(conn, 1, {"team": "Old", "kept": 1}, [1, 2])
    add(conn, 2, {"team": "Nurses"}, [1])
    add(conn, 3, None, [1])
    migration.upgrade()
    for user_id, org_id, answers, when in (
        (1, 1, {"team": "Earlier", "size": "L"}, "2026-01-01 00:00:00.000000"),
        (1, 2, {"team": "Later"}, "2026-02-01 00:00:00.000000"),
        (3, 1, {"team": "New"}, "2026-01-01 00:00:00.000000"),
    ):
        conn.execute(text("INSERT OR REPLACE INTO org_signup_answers (org_id, user_id, answers, updated_at) "
                          "VALUES (:o, :u, :a, :w)"),
                     {"o": org_id, "u": user_id, "a": json.dumps(answers), "w": when})
    migration.downgrade()
    assert not inspect(conn).has_table("org_signup_answers")
    assert account(conn, 1) == {"team": "Later", "size": "L", "kept": 1}
    assert account(conn, 2) == {"team": "Nurses"}
    assert account(conn, 3) == {"team": "New"}
