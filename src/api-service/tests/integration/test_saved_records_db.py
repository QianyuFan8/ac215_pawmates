"""Editing and retracting a confirmed record against a scratch Postgres database."""


def test_caregivers_can_edit_and_delete_a_saved_record(api):
    pet = api("u_rita", "POST", "/api/pets", json={"name": "Mimi"}).json()["pet_id"]
    path = f"/api/pets/{pet}"
    for user, role in (("u_dan", "editor"), ("u_sam", "viewer")):
        invite = api("u_rita", "POST", f"{path}/invites", json={"role": role}).json()
        assert api(user, "POST", "/api/invites/accept", json={"code": invite["code"]}).status_code == 200
    note = api("u_dan", "POST", f"{path}/observations/text", json={"text": "She vomited once this morning."}).json()
    pending_id = note["items"][0]["pending_id"]
    assert api("u_dan", "POST", f"{path}/pending/{pending_id}", json={"choice": "confirm"}).status_code == 200
    original, = api("u_sam", "GET", f"{path}/timeline").json()
    event = f"{path}/events/{original['event_id']}"
    version = original["current_version"]
    updated = {"version": version, "occurred_start": "2026-12-12T17:00:00-05:00", "attributes": {"count": 2}}
    assert api("u_sam", "PATCH", event, json=updated).status_code == 403
    assert api("u_sam", "DELETE", event, params={"version": version}).status_code == 403
    assert api("u_lee", "PATCH", event, json=updated).status_code == 404

    saved = api("u_dan", "PATCH", event, json=updated)
    assert saved.status_code == 200, saved.text
    assert saved.json()["attributes"]["count"] == 2
    assert saved.json()["time_certainty"] == "exact"
    assert saved.json()["current_version"] == version + 1
    record, = api("u_rita", "GET", f"{path}/timeline").json()
    assert record["evidence"] == original["evidence"]
    assert api("u_rita", "PATCH", event, json=updated).status_code == 409
    assert api("u_rita", "DELETE", event, params={"version": version}).status_code == 409
    assert api("u_rita", "DELETE", event, params={"version": version + 1}).status_code == 204
    assert api("u_rita", "GET", f"{path}/timeline").json() == []
    history = api("u_rita", "GET", f"{event}/versions").json()
    assert [row["change_type"] for row in history] == ["create", "correction", "retract"]
    assert [row["changed_by"] for row in history] == ["u_dan", "u_dan", "u_rita"]
    assert history[-1]["snapshot"]["status"] == "retracted"
    assert api("u_rita", "GET", f"{path}/messages/{note['message_id']}").status_code == 200
