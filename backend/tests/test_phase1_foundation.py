import uuid

import httpx
import pyotp
import pytest

from tests.conftest import login_as


@pytest.mark.asyncio
async def test_health_endpoint(client: httpx.AsyncClient) -> None:
    resp = await client.get("/api/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "healthy"
    assert body["database"] is True
    assert body["redis"] is True


@pytest.mark.asyncio
async def test_login_sets_httponly_cookie_and_enforces_csrf(
    client: httpx.AsyncClient,
) -> None:
    data = await login_as(client, "rohan.kapoor@sagittariuz.com")
    csrf = data["csrf_token"]
    assert data["user"]["email"] == "rohan.kapoor@sagittariuz.com"
    assert "employee" in data["user"]["roles"]
    set_cookie_headers = client.cookies
    assert "sgz_session" in set_cookie_headers

    # Mutating request WITHOUT X-CSRF-Token must fail with 403
    bad_patch = await client.patch(
        "/api/users/me/profile",
        json={"status_text": "No CSRF"},
    )
    assert bad_patch.status_code == 403

    # Mutating request WITH valid X-CSRF-Token succeeds
    good_patch = await client.patch(
        "/api/users/me/profile",
        json={"status_text": "Verified CSRF update"},
        headers={"X-CSRF-Token": csrf},
    )
    assert good_patch.status_code == 200
    assert good_patch.json()["status_text"] == "Verified CSRF update"


@pytest.mark.asyncio
async def test_deactivated_employee_cannot_login_or_use_session(
    client: httpx.AsyncClient,
) -> None:
    # Scenario 13a: Pre-seeded deactivated employee cannot log in
    resp = await client.post(
        "/api/auth/login",
        json={"email": "kabir.das@sagittariuz.com", "password": "Sagittariuz@2026!"},
    )
    assert resp.status_code == 403
    assert "deactivated" in resp.json()["detail"].lower()

    # Scenario 13b: Active employee logs in, then Super Admin deactivates them -> immediate lockout
    suffix = uuid.uuid4().hex[:6]
    admin_ctx = await login_as(client, "arjun.mehta@sagittariuz.com")
    admin_csrf = admin_ctx["csrf_token"]

    inv_resp = await client.post(
        "/api/auth/invitations",
        json={
            "email": f"temp.{suffix}@sagittariuz.com",
            "employee_code": f"SGZ-T{suffix.upper()}",
            "full_name": "Temporary Engineer",
            "designation": "QA Engineer",
            "role_slug": "employee",
        },
        headers={"X-CSRF-Token": admin_csrf},
    )
    assert inv_resp.status_code == 201
    invite_token = inv_resp.json()["invite_token"]

    # Register in separate client session
    transport = client._transport
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as emp_client:
        reg = await emp_client.post(
            "/api/auth/register",
            json={
                "email": f"temp.{suffix}@sagittariuz.com",
                "password": "StrongPassword@2026!",
                "full_name": "Temporary Engineer",
                "employee_code": f"SGZ-T{suffix.upper()}",
                "designation": "QA Engineer",
                "invite_token": invite_token,
            },
        )
        assert reg.status_code == 201
        temp_user_id = reg.json()["user_id"]

        me_ok = await emp_client.get("/api/auth/me")
        assert me_ok.status_code == 200

        # Super Admin deactivates the employee
        deact = await client.patch(
            f"/api/employees/{temp_user_id}",
            json={"status": "deactivated"},
            headers={"X-CSRF-Token": admin_csrf},
        )
        assert deact.status_code == 200

        # Existing cookie session is immediately revoked/blocked!
        me_after = await emp_client.get("/api/auth/me")
        assert me_after.status_code in (401, 403)


@pytest.mark.asyncio
async def test_domain_restriction_pending_approval_and_rbac_boundaries(
    client: httpx.AsyncClient,
) -> None:
    # Non-company email rejected
    ext_reg = await client.post(
        "/api/auth/register",
        json={
            "email": "intruder@gmail.com",
            "password": "StrongPassword@2026!",
            "full_name": "External User",
            "employee_code": "EXT-999",
            "designation": "Visitor",
        },
    )
    assert ext_reg.status_code == 403

    # Uninvited @sagittariuz.com registration enters pending_approval
    suffix = uuid.uuid4().hex[:6]
    pending_email = f"newhire.{suffix}@sagittariuz.com"
    reg = await client.post(
        "/api/auth/register",
        json={
            "email": pending_email,
            "password": "StrongPassword@2026!",
            "full_name": "New Hire",
            "employee_code": f"SGZ-N{suffix.upper()}",
            "designation": "Associate Engineer",
        },
    )
    assert reg.status_code == 201
    assert reg.json()["requires_admin_approval"] is True
    new_uid = reg.json()["user_id"]

    # Cannot log in before admin approval
    early_login = await client.post(
        "/api/auth/login",
        json={"email": pending_email, "password": "StrongPassword@2026!"},
    )
    assert early_login.status_code == 403

    # Regular employee CANNOT approve accounts or create departments
    emp_data = await login_as(client, "rohan.kapoor@sagittariuz.com")
    emp_csrf = emp_data["csrf_token"]
    forbid_approve = await client.post(
        f"/api/employees/{new_uid}/approve?role_slug=employee",
        headers={"X-CSRF-Token": emp_csrf},
    )
    assert forbid_approve.status_code == 403

    forbid_dept = await client.post(
        "/api/departments",
        json={"name": "Unauthorized Dept", "code": "UNAUTH"},
        headers={"X-CSRF-Token": emp_csrf},
    )
    assert forbid_dept.status_code == 403

    # HR Admin CAN approve the employee
    hr_data = await login_as(client, "priya.nair@sagittariuz.com")
    hr_csrf = hr_data["csrf_token"]
    ok_approve = await client.post(
        f"/api/employees/{new_uid}/approve?role_slug=employee",
        headers={"X-CSRF-Token": hr_csrf},
    )
    assert ok_approve.status_code == 200

    # Now the newly approved employee can log in, test MFA, and inspect directory privacy
    nh_login = await login_as(client, pending_email, "StrongPassword@2026!")
    nh_csrf = nh_login["csrf_token"]

    # Privacy check: another employee's phone number is hidden by default
    dir_resp = await client.get("/api/employees?q=Rohan")
    assert dir_resp.status_code == 200
    rohan_item = dir_resp.json()["items"][0]
    assert rohan_item["contact_number"] is None

    # Enable TOTP MFA and verify login requires 6-digit TOTP code
    mfa_setup = await client.post(
        "/api/auth/mfa/setup", headers={"X-CSRF-Token": nh_csrf}
    )
    assert mfa_setup.status_code == 200
    secret = mfa_setup.json()["secret"]
    totp = pyotp.TOTP(secret)

    mfa_enable = await client.post(
        "/api/auth/mfa/enable",
        json={"code": totp.now()},
        headers={"X-CSRF-Token": nh_csrf},
    )
    assert mfa_enable.status_code == 200
    assert mfa_enable.json()["mfa_enabled"] is True

    # Logging in without mfa_code prompts mfa_required: True
    step1 = await client.post(
        "/api/auth/login",
        json={"email": pending_email, "password": "StrongPassword@2026!"},
    )
    assert step1.status_code == 200
    assert step1.json()["mfa_required"] is True

    # Logging in with valid TOTP succeeds
    step2 = await client.post(
        "/api/auth/login",
        json={
            "email": pending_email,
            "password": "StrongPassword@2026!",
            "mfa_code": totp.now(),
        },
    )
    assert step2.status_code == 200
    assert step2.json()["mfa_required"] is False
