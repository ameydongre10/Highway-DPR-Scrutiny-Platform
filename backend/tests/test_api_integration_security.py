"""Integration & Security Tests covering upload, pipeline, RBAC, audit chain, and exports."""

import io
from tests.conftest import auth_headers


def test_benchmark_projects_seeded_and_verified(client):
    headers = auth_headers(client, "lead_eng")
    resp = client.get("/api/v1/projects", headers=headers)
    assert resp.status_code == 200
    codes = {p["project_code"]: p for p in resp.json()}
    assert "NH44-SYNTH-01" in codes
    assert "NH753B-SANITIZED-02" in codes
    assert codes["NH44-SYNTH-01"]["is_synthetic_benchmark"] is True

    nh44_id = codes["NH44-SYNTH-01"]["id"]
    ov = client.get(f"/api/v1/projects/{nh44_id}/overview", headers=headers)
    assert ov.status_code == 200
    data = ov.json()
    revs = data["revisions"]
    assert len(revs) >= 2  # R1 and R2

    # Revision comparison R1 -> R2
    r1_id, r2_id = revs[0]["id"], revs[1]["id"]
    diff = client.get(
        f"/api/v1/projects/{nh44_id}/revisions/compare",
        params={"base_revision_id": r1_id, "target_revision_id": r2_id},
        headers=headers,
    )
    assert diff.status_code == 200
    assert diff.json()["summary"]["resolved_count"] >= 2

    # Check R1 findings include Schedule B gap, #DIV/0!, Arithmetic, Duplicate, MAD Outlier, Schedule D exemption
    f_r1 = client.get(f"/api/v1/findings/revision/{r1_id}", headers=headers).json()
    cats = {f["category"] for f in f_r1}
    assert "SCHEDULE_B_AUDIT" in cats
    assert "FORMULA_CORRUPTION" in cats
    assert "BOQ_ARITHMETIC" in cats
    assert "DUPLICATE_BILLING" in cats
    assert "STATISTICAL_OUTLIER" in cats
    assert "SCHEDULE_D_EXCEPTION" in cats
    assert "GEOMETRY_COMPLIANCE" in cats

    # Check GIS real coordinates
    gis = client.get(f"/api/v1/scrutiny/gis/{r1_id}", headers=headers).json()
    assert len(gis["tracks"]) >= 3  # MCW, SR_LHS, SR_RHS
    assert len(gis["structures"]) >= 3

    # Check BOQ dashboard
    boq = client.get(f"/api/v1/scrutiny/boq/{r1_id}", headers=headers).json()
    assert boq["summary"]["stated_boq_total_inr"] > 0
    assert boq["summary"]["arithmetic_variance_inr"] > 0

    # Check Exports (PDF, XLSX, CSV)
    for rtype in ("executive_summary_pdf", "observation_register_xlsx", "findings_csv"):
        exp = client.get(f"/api/v1/reports/export/{r1_id}/{rtype}", headers=headers)
        assert exp.status_code == 200
        assert len(exp.content) > 200

    # Verify Audit Trail hash chain integrity
    audit = client.get("/api/v1/audit/events", headers=headers).json()
    assert audit["chain_integrity"]["valid"] is True


def test_rbac_and_security_controls(client):
    # 1. Unauthenticated access rejected
    assert client.get("/api/v1/projects").status_code == 401

    # 2. VIEWER cannot create project, upload files, or approve findings
    viewer_h = auth_headers(client, "viewer_hq")
    resp = client.post(
        "/api/v1/projects",
        json={"project_code": "UNAUTH-1", "name": "Test", "nh_number": "NH-99", "state": "UP"},
        headers=viewer_h,
    )
    assert resp.status_code == 403

    # 3. CONSULTANT cannot create admin users or perform Gate-2 sign-off
    cons_h = auth_headers(client, "consultant_dpr")
    resp_user = client.post(
        "/api/v1/admin/users",
        json={"username": "evil", "email": "evil@x.com", "full_name": "Evil", "role": "ADMIN", "password": "Password123!"},
        headers=cons_h,
    )
    assert resp_user.status_code == 403

    # 4. Path traversal & disallowed file upload blocked
    lead_h = auth_headers(client, "lead_eng")
    proj = client.post(
        "/api/v1/projects",
        json={"project_code": "SEC-TEST-01", "name": "Security Test Highway", "nh_number": "NH-19", "state": "Bihar"},
        headers=lead_h,
    ).json()
    revs = client.get(f"/api/v1/projects/{proj['id']}/revisions", headers=lead_h).json()
    rev_id = revs[0]["id"]

    malicious_upload = client.post(
        f"/api/v1/documents/upload/{proj['id']}/{rev_id}",
        data={"category": "BOQ"},
        files={"files": ("../../evil.exe", io.BytesIO(b"MZ_FAKE_PAYLOAD"), "application/octet-stream")},
        headers=lead_h,
    )
    assert malicious_upload.status_code == 400

    # 5. Refresh token rotation & reuse detection
    login_resp = client.post("/api/v1/auth/login", json={"username": "reviewer_1", "password": "Sentinel@2026!"}).json()
    rt1 = login_resp["refresh_token"]
    ref1 = client.post("/api/v1/auth/refresh", json={"refresh_token": rt1})
    assert ref1.status_code == 200
    # Reusing rt1 must fail with 401
    reuse = client.post("/api/v1/auth/refresh", json={"refresh_token": rt1})
    assert reuse.status_code == 401

    # 6. Audit trail has no edit/delete endpoints
    assert client.delete("/api/v1/audit/events").status_code in (404, 405)
    assert client.put("/api/v1/audit/events").status_code in (404, 405)

    # 7. Gate-2 blocked while Gate-1 has CONFIRMED blockers; PDF content requires auth
    nh44 = [p for p in client.get("/api/v1/projects", headers=lead_h).json() if p["project_code"] == "NH44-SYNTH-01"][0]
    revs = client.get(f"/api/v1/projects/{nh44['id']}/revisions", headers=lead_h).json()
    r1_id = revs[0]["id"]
    gate2_blocked = client.post(
        f"/api/v1/findings/gate2-signoff/{r1_id}",
        json={"decision": "SIGNED_OFF", "remarks": "Attempting signoff with open blockers"},
        headers=lead_h,
    )
    assert gate2_blocked.status_code == 409

    # PDF document streaming requires auth and returns PDF bytes with SHA-256 header
    manifest = client.get(f"/api/v1/documents/manifest/{nh44['id']}/{r1_id}", headers=lead_h).json()
    pdf_doc = [d for d in manifest["documents"] if d["file_ext"] == ".pdf"][0]
    assert client.get(f"/api/v1/documents/{pdf_doc['id']}/content").status_code == 401
    pdf_stream = client.get(f"/api/v1/documents/{pdf_doc['id']}/content", headers=lead_h)
    assert pdf_stream.status_code == 200
    assert pdf_stream.content.startswith(b"%PDF")
    assert pdf_stream.headers.get("x-document-sha256") == pdf_doc["sha256"]

    # SQL injection payload in findings search safely returns empty list without DB error
    sqli = client.get(
        f"/api/v1/findings/revision/{r1_id}",
        params={"search": "' OR '1'='1'; DROP TABLE findings; --"},
        headers=lead_h,
    )
    assert sqli.status_code == 200
    assert isinstance(sqli.json(), list)

    # 8. Read-only VIEWER sandbox endpoint issues VIEWER token and enforces read-only RBAC
    sb_resp = client.post("/api/v1/auth/viewer-sandbox")
    assert sb_resp.status_code == 200
    sb_data = sb_resp.json()
    assert sb_data["user"]["role"] == "VIEWER"
    sb_headers = {"Authorization": f"Bearer {sb_data['access_token']}"}
    assert client.get("/api/v1/projects", headers=sb_headers).status_code == 200
    assert (
        client.post(
            "/api/v1/projects",
            json={"project_code": "SB-BLOCK", "name": "Blocked", "nh_number": "NH-1", "state": "UP"},
            headers=sb_headers,
        ).status_code
        == 403
    )

    # 9. Login by email works as well as username
    email_login = client.post(
        "/api/v1/auth/login",
        json={"username": "reviewer@nhai-sentinel.local", "password": "Sentinel@2026!"},
    )
    assert email_login.status_code == 200
    assert email_login.json()["user"]["role"] == "REVIEWER"

    # 10. Public registration strictly enforces VIEWER role (prevents privilege escalation) & ADMIN can promote later
    reg_resp = client.post(
        "/api/v1/auth/register",
        json={
            "username": "public_user_1",
            "email": "public1@example.com",
            "full_name": "Public Observer",
            "password": "StrongPassword99!",
            "role": "ADMIN",  # Must be ignored by PublicRegisterRequest
        },
    )
    assert reg_resp.status_code == 201
    reg_data = reg_resp.json()
    assert reg_data["user"]["role"] == "VIEWER"
    pub_h = {"Authorization": f"Bearer {reg_data['access_token']}"}
    assert (
        client.post(
            "/api/v1/projects",
            json={"project_code": "PUB-BLOCK", "name": "Blocked", "nh_number": "NH-1", "state": "UP"},
            headers=pub_h,
        ).status_code
        == 403
    )
    # ADMIN promotes registered user to REVIEWER
    admin_h = auth_headers(client, "admin_nhai")
    prom = client.patch(
        f"/api/v1/admin/users/{reg_data['user']['id']}",
        json={"role": "REVIEWER"},
        headers=admin_h,
    )
    assert prom.status_code == 200
    assert prom.json()["role"] == "REVIEWER"

    # 8. Production bootstrap admin helper creates ADMIN idempotently from env
    from app.core.database import SessionLocal
    from app.main import bootstrap_admin_if_configured, settings as app_settings

    orig_u, orig_p = app_settings.BOOTSTRAP_ADMIN_USERNAME, app_settings.BOOTSTRAP_ADMIN_PASSWORD
    try:
        app_settings.BOOTSTRAP_ADMIN_USERNAME = "prod_boot_admin"
        app_settings.BOOTSTRAP_ADMIN_PASSWORD = "ProdStrongPassword#2026"
        db = SessionLocal()
        try:
            assert bootstrap_admin_if_configured(db) is True
            assert bootstrap_admin_if_configured(db) is False  # idempotent
        finally:
            db.close()
        boot_login = client.post(
            "/api/v1/auth/login",
            json={"username": "prod_boot_admin", "password": "ProdStrongPassword#2026"},
        )
        assert boot_login.status_code == 200
        assert boot_login.json()["user"]["role"] == "ADMIN"
    finally:
        app_settings.BOOTSTRAP_ADMIN_USERNAME = orig_u
        app_settings.BOOTSTRAP_ADMIN_PASSWORD = orig_p
