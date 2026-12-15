"""Editing a pet's details against a REAL Postgres, and the agent reading the new care plan.
Skipped unless TEST_DATABASE_URL is set; the database is WIPED (see conftest.py)."""


def test_the_owner_adds_and_edits_a_pet_and_the_agent_sees_the_care_plan(api):
    r = api("u_rita", "POST", "/api/pets", json={"name": "Tom", "sex": "male (neutered)", "care_plan": ["Renal diet"]})
    assert r.status_code == 201, r.text
    pid = r.json()["pet_id"]
    pet = api("u_rita", "GET", f"/api/pets/{pid}").json()["pet"]
    assert pet["sex"] == "male (neutered)" and pet["care_plan"] == ["Renal diet"]

    r = api("u_rita", "PATCH", f"/api/pets/{pid}", json={"care_plan": ["Methimazole gel twice daily", "Weigh weekly"],
                                                        "breed": "Tuxedo", "condition_codes": ["FHT"]})
    assert r.status_code == 200, r.text
    assert [c["code"] for c in r.json()["conditions"]] == ["FHT"]
    assert r.json()["care_plan"] == ["Methimazole gel twice daily", "Weigh weekly"] and r.json()["breed"] == "Tuxedo"
    assert r.json()["name"] == "Tom" and r.json()["sex"] == "male (neutered)"            # untouched fields stay

    from app.agent.pg_store import PgStore
    assert PgStore().care_plan(pid) == ["Methimazole gel twice daily", "Weigh weekly"]

    r = api("u_rita", "PATCH", f"/api/pets/{pid}", json={"care_plan": [], "sex": None})
    assert r.json()["care_plan"] == [] and r.json()["sex"] is None


def test_a_caregiver_who_is_not_the_owner_cannot_edit(api):
    pid = api("u_rita", "POST", "/api/pets", json={"name": "Tom"}).json()["pet_id"]
    assert api("u_lee", "PATCH", f"/api/pets/{pid}", json={"name": "Mine"}).status_code == 404


def test_editing_conditions_keeps_the_vets_notes_on_the_ones_kept(api):
    pid = api("u_rita", "POST", "/api/pets", json={"name": "Tom", "condition_codes": ["FCKD"]}).json()["pet_id"]
    from app.db import J, q
    q("UPDATE pets SET conditions=%s WHERE pet_id=%s",
      (J([{"code": "FCKD", "name": "chronic kidney disease", "stage_note": "IRIS stage 2", "diagnosed_on": "2026-06-10"}]), pid))
    r = api("u_rita", "PATCH", f"/api/pets/{pid}", json={"condition_codes": ["FCKD", "FHTN"], "sex": "male (neutered)"})
    conds = {c["code"]: c for c in r.json()["conditions"]}
    assert conds["FCKD"]["stage_note"] == "IRIS stage 2" and conds["FCKD"]["diagnosed_on"] == "2026-06-10"
    assert "FHTN" in conds
    r = api("u_rita", "PATCH", f"/api/pets/{pid}", json={"condition_codes": ["FHTN"]})
    assert [c["code"] for c in r.json()["conditions"]] == ["FHTN"]


def test_a_new_pet_can_have_pack_and_custom_conditions_by_name(api):
    """The form sends pack conditions by code and the rest by name; duplicates in any case count once."""
    r = api("u_rita", "POST", "/api/pets", json={"name": "Juno", "sex": "female", "breed": "Domestic mediumhair",
                                                 "condition_names": ["FCKD", "Diabetes mellitus", "chronic kidney disease",
                                                                     "diabetes MELLITUS", "Feline asthma", " "]})
    assert r.status_code == 201, r.text
    conds = r.json()["conditions"]
    assert [c.get("code") for c in conds] == ["FCKD", None, None]
    assert [c["name"] for c in conds] == ["chronic kidney disease", "Diabetes mellitus", "Feline asthma"]
    pet = api("u_rita", "GET", f"/api/pets/{r.json()['pet_id']}").json()["pet"]
    assert pet["sex"] == "female" and pet["breed"] == "Domestic mediumhair"     # status unknown: stored without one


def test_editing_keeps_custom_conditions_and_the_vets_notes(api):
    pid = api("u_rita", "POST", "/api/pets", json={"name": "Moss", "condition_names": ["FHTN", "Seizures"]}).json()["pet_id"]
    from app.db import J, q
    q("UPDATE pets SET conditions=%s WHERE pet_id=%s", (J([{"code": "FHTN", "name": "systemic hypertension", "stage_note": "SBP 180"},
                                                         {"name": "Seizures"}]), pid))
    r = api("u_rita", "PATCH", f"/api/pets/{pid}", json={"condition_names": ["FHTN", "Seizures", "FOA"]})
    assert r.status_code == 200, r.text
    conds = r.json()["conditions"]
    assert conds[0] == {"code": "FHTN", "name": "systemic hypertension", "stage_note": "SBP 180"}
    assert conds[1] == {"name": "Seizures"} and conds[2]["code"] == "FOA"
    r = api("u_rita", "PATCH", f"/api/pets/{pid}", json={"condition_names": []})
    assert r.json()["conditions"] == []                                          # an empty list is allowed


def test_condition_names_are_bounded(api):
    assert api("u_rita", "POST", "/api/pets", json={"name": "Big", "condition_names": ["x" * 81]}).status_code == 422
    assert api("u_rita", "POST", "/api/pets", json={"name": "Big", "condition_names": [f"c{i}" for i in range(31)]}).status_code == 422


def test_only_the_owner_edits_details_and_conditions(api):
    pid = api("u_rita", "POST", "/api/pets", json={"name": "Pip"}).json()["pet_id"]
    from app.db import q
    for uid, role in (("u_dan", "editor"), ("u_sam", "viewer")):
        q("""INSERT INTO pet_caregivers(pet_id, user_id, role, relation) VALUES (%s,%s,%s,%s)
             ON CONFLICT (pet_id, user_id) DO UPDATE SET role=EXCLUDED.role, status='active'""", (pid, uid, role, role))
        r = api(uid, "PATCH", f"/api/pets/{pid}", json={"sex": "male", "condition_names": ["FCKD"]})
        assert r.status_code == 403, (role, r.text)
    pet = api("u_rita", "GET", f"/api/pets/{pid}").json()["pet"]
    assert pet["sex"] is None and pet["conditions"] == []
