"""The saved-report list and report date validation against a REAL Postgres.
Skipped unless TEST_DATABASE_URL is set; the database is WIPED (see conftest.py)."""


def _report(pid, rid, start, end, created, pdf=True):
    from app.db import q
    q("""INSERT INTO reports(report_id, pet_id, period_start, period_end, summary_md, evidence_map, pdf_bucket, pdf_key, created_at)
         VALUES (%s,%s,%s,%s,'# r','{}'::jsonb,%s,%s,%s)""",
      (rid, pid, start, end, "bucket" if pdf else None, f"reports/{rid}.pdf" if pdf else None, created))


def test_saved_reports_list_their_period_and_when_they_were_generated(api):
    pid = api("u_rita", "POST", "/api/pets", json={"name": "Tom"}).json()["pet_id"]
    assert api("u_rita", "GET", f"/api/pets/{pid}/reports").json() == []           # the empty state
    _report(pid, "rp_old", "2026-08-01", "2026-08-31", "2026-09-01T10:00:00+00:00")
    _report(pid, "rp_new", "2026-09-21", "2026-10-01", "2026-10-02T15:30:00+00:00")
    _report(pid, "rp_nopdf", "2026-10-05", "2026-10-06", "2026-10-07T09:00:00+00:00", pdf=False)
    rows = api("u_rita", "GET", f"/api/pets/{pid}/reports").json()
    assert [r["report_id"] for r in rows] == ["rp_new", "rp_old"]                   # newest period first, PDFs only
    assert rows[0]["period_start"] == "2026-09-21" and rows[0]["period_end"] == "2026-10-01"
    assert rows[0]["created_at"].startswith("2026-10-02T15:30:00")
    assert api("u_lee", "GET", f"/api/pets/{pid}/reports").status_code == 404        # not a caregiver


def test_a_backwards_range_stores_nothing(api):
    pid = api("u_rita", "POST", "/api/pets", json={"name": "Tom"}).json()["pet_id"]
    r = api("u_rita", "POST", f"/api/pets/{pid}/reports", json={"start": "2026-10-02", "end": "2026-10-01"})
    assert r.status_code == 422
    from app.db import q
    assert q("SELECT count(*) AS n FROM reports WHERE pet_id=%s", (pid,), one=True)["n"] == 0
