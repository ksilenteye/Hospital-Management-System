from __future__ import annotations

from pathlib import Path

import streamlit as st

from hms.config import load_settings
from hms.db import init_db, make_session_factory
from hms.errors import HMSError, PermissionDenied
from hms.models import Role
from hms.services.auth import bootstrap_admin
from hms.ui.admin import render_admin
from hms.ui.common import acknowledge_local_commit, current_user, login_register_view, sidebar_user
from hms.ui.doctor import render_doctor
from hms.ui.patient import render_patient
from hms.ui.nurse import render_nurse

st.set_page_config(page_title="HMS Prototype", layout="wide")


@st.cache_resource
def _runtime():
    settings = load_settings()
    settings.upload_dir.mkdir(parents=True, exist_ok=True)
    Path("data").mkdir(exist_ok=True)
    engine = init_db()
    factory = make_session_factory(engine)
    with factory() as session:
        if settings.bootstrap_admin_email and settings.bootstrap_admin_password:
            try:
                bootstrap_admin(session, settings.bootstrap_admin_email, settings.bootstrap_admin_password)
                session.commit()
            except HMSError:
                session.rollback()
    return settings, factory


def main() -> None:
    settings, factory = _runtime()
    session = factory()
    try:
        user = current_user(session)
        if user is None:
            login_register_view(session, settings)
            return
        sidebar_user(user, session)
        try:
            if user.role == Role.PATIENT:
                render_patient(session, user, settings)
            elif user.role == Role.DOCTOR:
                render_doctor(session, user, settings)
            elif user.role == Role.ADMIN:
                render_admin(session, user, settings)
            elif user.role == Role.NURSE:
                render_nurse(session, user)
            else:
                st.error("Unknown role.")
        except PermissionDenied as exc:
            st.error(str(exc))
    except BaseException as exc:
        # Streamlit uses a control-flow exception for a successful rerun. Commit
        # that user action, but roll back writes if rendering failed otherwise.
        if exc.__class__.__name__ == "RerunException":
            session.commit()
            acknowledge_local_commit()
        else:
            session.rollback()
        raise
    else:
        session.commit()
        acknowledge_local_commit()
    finally:
        session.close()


main()
