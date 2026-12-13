"""Read-only report on a BetterPaws database: row counts and a pre-flight for migration 003.

SELECT statements only - it writes nothing and takes no locks beyond a read snapshot. Run it before
applying a migration to a database whose contents you are not certain about.

    python -m app.scripts.db_inspect          # DATABASE_URL from the environment

Lives in app/scripts because it has to run where the database is: the api image ships app/ but not tools/,
so this is the only copy and it works both locally and as a Cloud Run job (DEPLOY.md ->
"Inspect before migrating").

Migration 003 is additive except for one statement, inside a block guarded by
`IF NOT EXISTS (group_members.user_id)`:

    DELETE FROM group_members WHERE user_id IS NULL;

A row gets a NULL user_id when it is marked is_self but no user shares its member_name. This script
counts exactly those rows, so you know before you run it whether anything would be deleted.
"""
import os
import sys

TABLES = ("users", "pets", "pet_caregivers", "messages", "events", "event_versions", "event_evidence",
          "pending_actions", "reports", "baseline_measurements", "audio_files", "groups", "group_members",
          "group_messages", "conversations", "chat_turns", "newsletter_cache", "schema_migrations")


def main() -> int:
    url = os.getenv("DATABASE_URL", "")
    if not url:
        print("set DATABASE_URL", file=sys.stderr)
        return 2
    import psycopg
    with psycopg.connect(url, autocommit=True) as c:
        def one(sql, *a):
            try:
                return c.execute(sql, a).fetchone()[0]
            except Exception as e:
                return f"ERR {type(e).__name__}"

        print(f"database {one('SELECT current_database()')} as {one('SELECT current_user')}\n")
        print("row counts")
        for t in TABLES:
            print(f"  {t:24} {one(f'SELECT count(*) FROM {t}')}")

        col = ("SELECT count(*) FROM information_schema.columns "
               "WHERE table_name=%s AND column_name=%s")
        has_persona = one(col, "users", "is_persona")
        has_gm_uid = one(col, "group_members", "user_id")
        print("\nmigration 003 pre-flight")
        print(f"  users.is_persona present        {has_persona}")
        print(f"  group_members.user_id present   {has_gm_uid}")
        has_pc = one("SELECT (to_regclass('public.pet_caregivers') IS NOT NULL)::int")
        print(f"  pet_caregivers table present    {has_pc}")

        if has_gm_uid:
            print("  -> the DELETE block is SKIPPED (group_members.user_id already exists): 0 rows deleted")
        else:
            doomed = one("""SELECT count(*) FROM group_members g WHERE g.is_self
                            AND NOT EXISTS (SELECT 1 FROM users u WHERE u.display_name = g.member_name)""")
            print(f"  -> the DELETE block WILL run. Rows it would delete: {doomed}")
            print(f"     is_self rows total             {one('SELECT count(*) FROM group_members WHERE is_self')}")
            print(f"     persona rows (never deleted)   {one('SELECT count(*) FROM group_members WHERE NOT is_self')}")
            if doomed:
                print("     affected rows:")
                for r in c.execute("""SELECT g.group_id, g.member_name FROM group_members g WHERE g.is_self
                                      AND NOT EXISTS (SELECT 1 FROM users u WHERE u.display_name = g.member_name)
                                      ORDER BY 1,2 LIMIT 50""").fetchall():
                    print(f"       {r[0]}  {r[1]}")

        dupes = one("""SELECT count(*) FROM (SELECT pet_id FROM pet_caregivers
                       WHERE role='owner' AND status='active' GROUP BY pet_id HAVING count(*)>1) x""") \
            if has_pc else "n/a (table absent)"
        print(f"\n  pets with >1 active owner (would break ux_one_owner_per_pet): {dupes}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
