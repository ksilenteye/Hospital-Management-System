from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

import streamlit as st
from sqlalchemy.orm import Session

from hms.errors import HMSError
from hms.config import Settings
from hms.models import Role, User
from hms.services.accounts import (accept_doctor_invitation, change_password,
                                   doctor_invitation_details, issue_password_reset, reset_password)
from hms.services.auth import authenticate, get_user, register_doctor, register_patient
from sqlalchemy.engine import make_url


def appointment_day_groups(rows):
    """Return (date, appointments) groups newest day first, each day's visits chronological."""
    grouped = {}
    for row in rows:
        grouped.setdefault(row.starts_at.date(), []).append(row)
    return [(day, sorted(items, key=lambda row: row.starts_at))
            for day, items in sorted(grouped.items(), reverse=True)]


def mutation_feedback(session, item_name: str, *, action: str = "added") -> bool:
    if session.info.pop("hms_duplicate_reused", False):
        st.info(f"{item_name} already exists. The existing entry was kept.")
        return True
    else:
        st.success(f"{item_name} {action}.")
        return False


@st.fragment(run_every="1s")
def _live_clock() -> None:
    """Refresh only the shared clock, once per second, across all signed-in portals."""
    now = datetime.now().astimezone()
    zone = now.tzname() or now.strftime("UTC%z")
    st.markdown("**Local time**")
    st.markdown(f"### {now:%H:%M:%S}")
    st.caption(f"{now:%A, %d %B %Y} · {zone}")


@st.fragment(run_every="2s")
def _cross_portal_update_watcher(database_url: str) -> None:
    """Poll SQLite's cross-connection commit version, refreshing changed portals."""
    url = make_url(database_url)
    if url.get_backend_name() != "sqlite" or not url.database or url.database == ":memory:":
        return
    key = "_hms_cross_portal_watch_connection"
    connection = st.session_state.get(key)
    if connection is None:
        db_path = Path(url.database)
        if not db_path.is_absolute():
            # SQLAlchemy's relative SQLite URL is resolved from the app process cwd.
            db_path = (Path.cwd() / db_path).resolve()
        connection = sqlite3.connect(str(db_path), check_same_thread=False, timeout=3)
        connection.execute("PRAGMA busy_timeout=3000")
        st.session_state[key] = connection
    try:
        version = int(connection.execute("PRAGMA data_version").fetchone()[0])
    except sqlite3.Error:
        return
    previous = st.session_state.get("_hms_cross_portal_data_version")
    st.session_state["_hms_cross_portal_data_version"] = version
    if previous is not None and version != previous:
        st.rerun()


def acknowledge_local_commit() -> None:
    """Keep a session's polling baseline current after its own app rerun commits."""
    connection = st.session_state.get("_hms_cross_portal_watch_connection")
    if connection is None:
        return
    try:
        st.session_state["_hms_cross_portal_data_version"] = int(
            connection.execute("PRAGMA data_version").fetchone()[0]
        )
    except sqlite3.Error:
        st.session_state.pop("_hms_cross_portal_watch_connection", None)


def clear_signed_in_session() -> None:
    connection = st.session_state.get("_hms_cross_portal_watch_connection")
    if connection is not None:
        try:
            connection.close()
        except sqlite3.Error:
            pass
    st.session_state.clear()


def current_user(session: Session) -> User | None:
    uid = st.session_state.get("user_id")
    if not uid:
        return None
    user = get_user(session, uid)
    if user is None or st.session_state.get("auth_version") != user.session_version:
        clear_signed_in_session()
        return None
    return user


def login_register_view(session: Session, settings: Settings) -> None:
    st.title("Hospital Management System")
    st.caption("Academic prototype — not a clinical or emergency-care system.")
    accepted = st.session_state.get("doctor_invitation_accepted")
    if accepted:
        st.subheader("Doctor invitation accepted")
        st.success("Your password is set. An administrator must approve your account before clinical access is enabled.")
        st.write(f"Doctor: **{accepted['full_name']}**")
        st.write(f"Username: **{accepted['email']}**")
        st.write(f"Doctor ID: **{accepted['doctor_code']}**")
        if st.button("Continue to sign in"):
            st.session_state.pop("doctor_invitation_accepted", None)
            st.query_params.clear()
            st.rerun()
        return
    invitation_token = st.query_params.get("invite", "")
    if invitation_token:
        _doctor_invitation_page(session, invitation_token)
        return
    tab_login, tab_patient, tab_doctor, tab_invite, tab_reset = st.tabs(
        ["Sign in", "Register as patient", "Register as doctor", "Accept doctor invitation", "Password reset"]
    )
    with tab_login:
        with st.form("login"):
            email = st.text_input("Email")
            password = st.text_input("Password", type="password")
            submitted = st.form_submit_button("Sign in")
        if submitted:
            try:
                user = authenticate(session, email, password)
                st.session_state.user_id = user.id
                st.session_state.auth_version = user.session_version
                st.rerun()
            except HMSError as exc:
                st.error(str(exc))
    with tab_patient:
        with st.form("reg_patient"):
            full_name = st.text_input("Full name")
            email = st.text_input("Email", key="p_email")
            phone = st.text_input("Phone (optional)")
            password = st.text_input("Password", type="password", key="p_pw")
            submitted = st.form_submit_button("Create patient account")
        if submitted:
            try:
                patient = register_patient(session, email=email, password=password, full_name=full_name, phone=phone or None)
                st.session_state.user_id = patient.user_id
                st.session_state.auth_version = session.get(User, patient.user_id).session_version
                st.success(f"Account created. Your patient code is {patient.patient_code}.")
                st.rerun()
            except HMSError as exc:
                st.error(str(exc))
    with tab_doctor:
        st.info("Doctor accounts stay pending until an administrator approves them.")
        with st.form("reg_doctor"):
            full_name = st.text_input("Full name", key="d_name")
            email = st.text_input("Email", key="d_email")
            license_number = st.text_input("License number")
            qualification = st.text_input("Qualification")
            phone = st.text_input("Phone", key="d_phone")
            password = st.text_input("Password", type="password", key="d_pw")
            submitted = st.form_submit_button("Submit doctor registration")
        if submitted:
            try:
                doctor = register_doctor(
                    session,
                    email=email,
                    password=password,
                    full_name=full_name,
                    license_number=license_number,
                    qualification=qualification or None,
                    phone=phone or None,
                )
                st.session_state.user_id = doctor.user_id
                st.session_state.auth_version = session.get(User, doctor.user_id).session_version
                st.rerun()
            except HMSError as exc:
                st.error(str(exc))
    with tab_invite:
        st.info("Open the doctor invitation link supplied by your administrator to set your password.")
    with tab_reset:
        reset_token = st.query_params.get("reset", "")
        if reset_token:
            with st.form("complete_password_reset"):
                password = st.text_input("New password", type="password")
                confirm = st.text_input("Confirm new password", type="password")
                submitted = st.form_submit_button("Reset password")
            if submitted:
                if password != confirm:
                    st.error("Passwords do not match.")
                else:
                    try:
                        reset_password(session, reset_token, password)
                        st.success("Password reset. Sign in with your new password.")
                        st.query_params.clear()
                    except HMSError as exc:
                        st.error(str(exc))
        else:
            with st.form("request_password_reset"):
                email = st.text_input("Account email")
                submitted = st.form_submit_button("Request password reset")
            if submitted:
                raw = issue_password_reset(session, email)
                st.info("If an eligible account matches, reset instructions have been prepared.")
                if raw and settings.local_token_display:
                    st.warning("LOCAL DEVELOPMENT SIMULATION — do not enable token display on a shared or production system.")
                    st.code(f"?reset={raw}")


def _doctor_invitation_page(session: Session, token: str) -> None:
    st.subheader("Set up your doctor account")
    try:
        details = doctor_invitation_details(session, token)
    except HMSError as exc:
        st.error(str(exc))
        st.caption("Ask the administrator who invited you for a new link if this invitation has expired or was already used.")
        if st.button("Return to sign in"):
            st.query_params.clear()
            st.rerun()
        return
    st.write(f"Doctor: **{details['full_name']}**")
    st.write(f"Username: **{details['email']}**")
    st.caption("Set a password for this invited account. Your doctor account will remain pending until an administrator approves it.")
    with st.form("accept_doctor_invitation_standalone"):
        password = st.text_input("Set password", type="password")
        confirm = st.text_input("Confirm password", type="password")
        submitted = st.form_submit_button("Set password and accept invitation")
    if submitted:
        if password != confirm:
            st.error("Passwords do not match.")
        else:
            try:
                doctor = accept_doctor_invitation(session, token, password)
                st.session_state["doctor_invitation_accepted"] = {
                    "full_name": doctor.full_name,
                    "email": doctor.user.email,
                    "doctor_code": doctor.doctor_code,
                }
                st.query_params.clear()
                st.rerun()
            except HMSError as exc:
                st.error(str(exc))


def sidebar_user(user: User, session: Session) -> None:
    with st.sidebar:
        _live_clock()
        _cross_portal_update_watcher(
            session.get_bind().url.render_as_string(hide_password=True)
        )
        st.divider()
    st.sidebar.write(f"Signed in as **{user.email}**")
    st.sidebar.caption(user.role.value)
    with st.sidebar.expander("Change password"):
        with st.form("change_password"):
            current = st.text_input("Current password", type="password", key="cp_current")
            new = st.text_input("New password", type="password", key="cp_new")
            confirm = st.text_input("Confirm new password", type="password", key="cp_confirm")
            submitted = st.form_submit_button("Update password")
        if submitted:
            if new != confirm:
                st.error("Passwords do not match.")
            else:
                try:
                    change_password(session, user.id, current, new)
                    clear_signed_in_session()
                    st.success("Password updated. Sign in again.")
                    st.rerun()
                except HMSError as exc:
                    st.error(str(exc))
    if st.sidebar.button("Sign out"):
        clear_signed_in_session()
        st.rerun()


def role_label(role: Role) -> str:
    return role.value.title()
