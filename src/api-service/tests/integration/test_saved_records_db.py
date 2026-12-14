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


def test_editing_the_note_updates_this_record_and_keeps_shared_source_evidence(api):
    pet = api("u_rita", "POST", "/api/pets", json={"name": "Note edit"}).json()["pet_id"]
    path = f"/api/pets/{pet}"
    text = "She vomited once this morning. She drank less water this morning."
    sent = api("u_rita", "POST", f"{path}/observations/text", json={"text": text}).json()
    for item in sent["items"]:
        assert api("u_rita", "POST", f"{path}/pending/{item['pending_id']}", json={"choice": "confirm"}).status_code == 200

    records = {row["event_type"]: row for row in api("u_rita", "GET", f"{path}/timeline").json()}
    vomiting, water = records["vomiting"], records["water_intake"]
    endpoint = f"{path}/events/{vomiting['event_id']}"
    version = vomiting["current_version"]
    assert api("u_rita", "GET", f"{endpoint}/note").json() == {"version": version, "transcript": text}

    revised = text.replace("once", "twice")
    patch = {"version": version, "transcript": revised}
    result = api("u_rita", "PATCH", f"{endpoint}/note", json=patch)
    assert result.status_code == 200, result.text
    assert result.json() == {"version": version + 1, "transcript": revised}
    assert api("u_rita", "GET", f"{endpoint}/note").json() == result.json()
    assert api("u_rita", "PATCH", f"{endpoint}/note", json=patch).status_code == 409

    records = {row["event_type"]: row for row in api("u_rita", "GET", f"{path}/timeline").json()}
    current = records["vomiting"]
    assert current["attributes"]["count"] == 2
    assert current["occurred_start"] == vomiting["occurred_start"]
    assert current["evidence"][0]["relation"] == "correction"
    correction_id = current["evidence"][0]["message_id"]
    assert api("u_rita", "GET", f"{path}/messages/{correction_id}").json()["transcript"] == revised
    assert api("u_rita", "GET", f"{path}/messages/{sent['message_id']}").json()["transcript"] == text
    assert records["water_intake"] == water
    history = api("u_rita", "GET", f"{endpoint}/versions").json()
    assert history[-1]["source_message_id"] == correction_id
    assert "transcript" in history[-1]["changed_fields"]

    manual = api("u_rita", "PATCH", endpoint, json={"version": version + 1, "attributes": {"count": 3}})
    assert manual.status_code == 200
    wording = revised.replace("She vomited", "Mimi vomited")
    edited = api("u_rita", "PATCH", f"{endpoint}/note", json={"version": version + 2, "transcript": wording})
    assert edited.status_code == 200, edited.text
    vomiting = next(row for row in api("u_rita", "GET", f"{path}/timeline").json() if row["event_type"] == "vomiting")
    assert vomiting["attributes"]["count"] == 3
