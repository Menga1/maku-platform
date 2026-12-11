"""Self-service sign-up (signup.py): anyone can try MAKU in their own private
demo organization, and can never reach anyone else's data or become admin."""
import pytest
import streamlit as st

import accounts
import analytics
import signup
import tenancy
from risk_engine import calculate_solar_albedo_heat_risk

ADMIN = tenancy.Principal("platform.admin", platform_admin=True)
PW = "Correct-Horse-Battery-9"


def sign_in(username, role="viewer"):
    st.session_state.clear()
    st.session_state.update({"authenticated": True, "_auth_username": username, "_auth_role": role})


def make(username, ip="10.0.0.1", email=None):
    return signup.create_account(username, email or f"{username}@example.com", PW, ip, True)


def test_new_account_gets_private_demo_workspace(fresh_db):
    created = make("new.user")
    user = accounts.get_user("new.user")
    assert user["role"] == "viewer"                      # never a platform admin
    assert user["email"] == "new.user@example.com"
    assert signup.is_demo_organization(created["organization"])
    assert "new.user" not in created["organization"]     # no personal data in the org name
    sign_in("new.user")
    orgs = tenancy.accessible_organizations(tenancy.principal_from_session(st))
    assert orgs == [{"id": created["organization_id"], "name": created["organization"], "role": "supervisor"}]
    ctx = analytics.set_org_context(st, organization_id=created["organization_id"],
                                    project=signup.DEMO_PROJECT, site=signup.DEMO_SITE)
    assert ctx["role"] == "supervisor" and ctx["site_id"] is not None


def test_demo_users_cannot_see_each_other_or_real_companies(fresh_db):
    acme = tenancy.create_organization(ADMIN, "ACME")
    tenancy.set_membership(ADMIN, "alice", acme, "supervisor")
    a = make("demo.a")
    b = make("demo.b", ip="10.0.0.2")
    assert a["organization_id"] != b["organization_id"]
    sign_in("demo.a")
    assert analytics.list_organizations(st) == [a["organization"]]
    with pytest.raises(tenancy.TenantAccessDenied):
        analytics.set_org_context(st, organization="ACME")
    with pytest.raises(tenancy.TenantAccessDenied):
        analytics.set_org_context(st, organization=b["organization"])


def test_demo_user_can_save_assessments_in_their_workspace(fresh_db):
    created = make("trial.user")
    sign_in("trial.user")
    analytics.set_org_context(st, organization_id=created["organization_id"])
    analytics.log_assessment(st, calculate_solar_albedo_heat_risk(950, 9, 42, "silicon_pv_panels"))
    df = analytics.get_all_time_log_dataframe(st)
    assert len(df) == 1


def test_duplicate_username_and_bad_input_are_refused(fresh_db):
    make("taken")
    with pytest.raises(signup.SignupError):
        make("taken", ip="10.0.0.3")
    with pytest.raises(signup.SignupError):
        signup.create_account("someone", "not-an-email", PW, "10.0.0.4", True)
    with pytest.raises(signup.SignupError):
        signup.create_account("someone", "s@example.com", "short", "10.0.0.4", True)
    with pytest.raises(signup.SignupError):
        signup.create_account("someone", "s@example.com", PW, "10.0.0.4", False)   # privacy policy not accepted
    assert accounts.get_user("someone") is None


def test_per_ip_daily_limit(fresh_db, monkeypatch):
    monkeypatch.setenv("MAKU_SIGNUPS_PER_IP_PER_DAY", "2")
    make("ip.one", ip="10.9.9.9")
    make("ip.two", ip="10.9.9.9")
    with pytest.raises(signup.SignupError):
        make("ip.three", ip="10.9.9.9")
    make("ip.four", ip="10.9.9.8")   # another network is not affected


def test_signup_can_be_turned_off(fresh_db, monkeypatch):
    monkeypatch.setenv("MAKU_SELF_SIGNUP", "0")
    with pytest.raises(signup.SignupError):
        make("closed.user")


def test_admin_can_move_a_demo_user_into_a_real_company(fresh_db):
    created = make("convert.me")
    acme = tenancy.create_organization(ADMIN, "ACME")
    tenancy.set_membership(ADMIN, "convert.me", acme, "supervisor")
    tenancy.remove_membership(ADMIN, "convert.me", created["organization_id"])
    sign_in("convert.me")
    assert analytics.list_organizations(st) == ["ACME"]


def test_failed_workspace_creation_leaves_no_account(fresh_db, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("database hiccup")
    monkeypatch.setattr(signup, "_create_demo_organization", boom)
    with pytest.raises(RuntimeError):
        make("half.made")
    assert accounts.get_user("half.made") is None


def test_admin_deletes_demo_account_and_its_workspace(fresh_db):
    import auth
    created = make("to.delete")
    sign_in("platform.admin", role="admin")
    result = auth.delete_account_as_admin("to.delete", actor="platform.admin")
    assert accounts.get_user("to.delete") is None
    assert result["demo_workspaces"] == [created["organization"]]
    assert tenancy.organization_id_by_name(created["organization"]) is None


def test_admin_delete_keeps_real_companies(fresh_db):
    import auth
    acme = tenancy.create_organization(ADMIN, "ACME")
    tenancy.set_membership(ADMIN, "worker", acme, "supervisor")
    accounts.create_user("worker", PW, role="supervisor")
    sign_in("platform.admin", role="admin")
    result = auth.delete_account_as_admin("worker", actor="platform.admin")
    assert accounts.get_user("worker") is None and result["demo_workspaces"] == []
    assert tenancy.organization_id_by_name("ACME") == acme


def test_username_sign_in_ignores_case_from_phone_keyboards(fresh_db):
    accounts.create_user("apple.reviewer", PW, role="supervisor")
    assert accounts.resolve_username("Apple.reviewer") == "apple.reviewer"
    assert accounts.resolve_username(" APPLE.REVIEWER ") == "apple.reviewer"
    assert accounts.resolve_username("nobody") is None
    with pytest.raises(accounts.AccountError):
        accounts.create_user("Apple.Reviewer", PW, role="viewer")   # no case-only duplicates


def test_admin_can_reset_a_password(fresh_db):
    accounts.create_user("apple.reviewer", PW, role="supervisor")
    accounts.admin_set_password("apple.reviewer", "Brand-New-Pass-2026", actor="admin")
    user = accounts.get_user("apple.reviewer")
    assert accounts.verify_password(user["password_hash"], "Brand-New-Pass-2026")
    assert not accounts.verify_password(user["password_hash"], PW)
    with pytest.raises(accounts.AccountError):
        accounts.admin_set_password("apple.reviewer", "short", actor="admin")
