"""
MAKU - self-service sign-up
===========================
Anyone who installs MAKU from a store can create an account and try it
straight away. Each new account gets its OWN private demo organization (so
strangers never see each other's sites or assessments) with a demo project
and site ready to use. The platform administrator stays in control:

  * new accounts are created with the lowest platform role ("viewer"), so
    they can never administer MAKU;
  * inside their demo organization they are "supervisor" (run and save
    assessments) - never org_admin;
  * the administrator moves them to a real organization, changes roles or
    deletes the account from the Users page or manage_users.py.

Organizations can only be created by a platform administrator (tenancy.py and
the database's row-level security). Sign-up is the one server-side flow that
does it on a user's behalf, so it runs those few writes under a dedicated
"self-signup" identity - never anything the browser controls.

Abuse limits: MAKU_SIGNUPS_PER_IP_PER_DAY (default 5) per client IP.
Turn sign-up off with MAKU_SELF_SIGNUP=0.
"""

from __future__ import annotations

import logging
import os
import re
import secrets
import time

import accounts
import analytics

logger = logging.getLogger("maku.signup")

DEMO_ORG_PREFIX = "Démo "
DEMO_PROJECT = "Projet démo / Demo project"
DEMO_SITE = "Chantier démo / Demo site"
SIGNUP_ACTOR = "self-signup"
SIGNUP_ROLE = "viewer"            # platform role: never admin
DEMO_ORG_ROLE = "supervisor"      # inside their own demo organization
_ATTEMPT_KEY = "(self-signup)"    # login_attempts rows used for the per-IP limit
_EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,255}\.[A-Za-z]{2,}$")
AUDIT_EVENT_SELF_SIGNUP = "SELF_SIGNUP"


class SignupError(ValueError):
    """Shown to the person signing up (bilingual FR / EN)."""


def enabled() -> bool:
    return os.environ.get("MAKU_SELF_SIGNUP", "1").strip().lower() not in ("0", "false", "no", "off")


def _per_ip_limit() -> int:
    try:
        return max(0, int(os.environ.get("MAKU_SIGNUPS_PER_IP_PER_DAY", "5")))
    except ValueError:
        return 5


def _signup_principal():
    import tenancy
    return tenancy.Principal(SIGNUP_ACTOR, platform_admin=True)


def is_demo_organization(name: str | None) -> bool:
    return bool(name) and name.startswith(DEMO_ORG_PREFIX)


def _recent_signups_from(client_ip: str | None, now: float) -> int:
    if not client_ip:
        return 0
    with accounts._conn() as conn:
        row = conn.execute(
            "SELECT COUNT(*) FROM login_attempts WHERE username = ? AND client_ip = ? AND attempted_at > ?",
            (_ATTEMPT_KEY, client_ip, now - 24 * 3600)).fetchone()
    return int(row[0] or 0)


def _new_demo_org_name(conn) -> str:
    # Random, not the username: the organization name carries no personal data.
    for _ in range(20):
        name = f"{DEMO_ORG_PREFIX}{secrets.token_hex(3).upper()}"
        if conn.execute("SELECT 1 FROM organizations WHERE name = ?", (name,)).fetchone() is None:
            return name
    raise SignupError("Réessayez. / Please try again.")


def create_account(username: str, email: str, password: str, client_ip: str | None,
                   accepted_privacy_policy: bool) -> dict:
    """Creates the account, its private demo organization (with a demo project
    and site) and the membership. Returns {"username", "organization",
    "organization_id"}. Raises SignupError with a message for the user, or
    accounts.AccountStoreUnavailable."""
    if not enabled():
        raise SignupError("La création de compte est fermée. / Sign-up is closed.")
    if not accepted_privacy_policy:
        raise SignupError("Acceptez la politique de confidentialité. / Please accept the privacy policy.")
    username = (username or "").strip()
    email = (email or "").strip()
    if not _EMAIL_RE.match(email):
        raise SignupError("Adresse e-mail invalide. / Invalid email address.")
    try:
        username = accounts._validate_username(username)
        accounts.validate_password_strength(password)
    except accounts.AccountError as exc:
        raise SignupError(str(exc)) from exc

    now = time.time()
    principal = _signup_principal()
    with analytics.acting_as(principal):
        if _recent_signups_from(client_ip, now) >= _per_ip_limit():
            raise SignupError("Trop de comptes créés depuis ce réseau aujourd'hui. Réessayez demain. / "
                              "Too many accounts created from this network today. Please try again tomorrow.")
        if accounts.resolve_username(username) is not None:
            raise SignupError("Cet identifiant est déjà pris. / That username is already taken.")
        try:
            accounts.create_user(username, password, role=SIGNUP_ROLE, created_by=SIGNUP_ACTOR, email=email)
        except accounts.AccountError as exc:
            raise SignupError(str(exc)) from exc
        try:
            org = _create_demo_organization(principal, username)
        except Exception:
            # No half-made accounts: remove the user again.
            logger.exception("Sign-up of %s failed after the account was created - rolling back", username)
            with accounts._conn() as conn:
                conn.execute("DELETE FROM users WHERE username = ?", (username,))
            raise
        accounts.record_login_attempt(_ATTEMPT_KEY, client_ip, succeeded=True, now=now)
        analytics.log_audit_event(AUDIT_EVENT_SELF_SIGNUP, actor=username,
                                  detail=f"organization={org['organization']}",
                                  organization=org["organization"], organization_id=org["organization_id"])
    return {"username": username, **org}


def _create_demo_organization(principal, username: str) -> dict:
    import tenancy
    with analytics._get_connection() as conn:
        name = _new_demo_org_name(conn)
    org_id = tenancy.create_organization(principal, name)
    tenancy.set_membership(principal, username, org_id, DEMO_ORG_ROLE)
    with analytics._get_connection() as conn:
        project_id = analytics._get_or_create_id(conn, "projects", {"organization_id": org_id}, "name", DEMO_PROJECT)
        analytics._get_or_create_id(conn, "sites", {"project_id": project_id}, "name", DEMO_SITE)
    return {"organization": name, "organization_id": org_id}
