import streamlit as st
from database import (
    validate_login, init_auth_tables,
    hash_code, create_user
)
import os

# Admin password — change this to your own password
ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "McallAdmin2024!")

def init_session():
    """Initialize session state for auth"""
    if "authenticated" not in st.session_state:
        st.session_state.authenticated = False
    if "user" not in st.session_state:
        st.session_state.user = None
    if "is_admin" not in st.session_state:
        st.session_state.is_admin = False
    if "login_error" not in st.session_state:
        st.session_state.login_error = None
    if "admin_authenticated" not in st.session_state:
        st.session_state.admin_authenticated = False


def show_login_page():
    """Show the login page"""
    # Hide sidebar on login page
    st.markdown("""
        <style>
        [data-testid="stSidebar"] {display: none;}
        .main > div {padding-top: 2rem;}
        </style>
    """, unsafe_allow_html=True)

    # Center the login form
    col1, col2, col3 = st.columns([1, 2, 1])

    with col2:
        st.markdown("""
        <div style='text-align: center; padding: 2rem 0;'>
            <h1>📈 Mcall AI Trading Signal</h1>
            <p style='color: #888; font-size: 1.1rem;'>
                Powered by Ai-Syntech — by Devtradersam
            </p>
        </div>
        """, unsafe_allow_html=True)

        st.markdown("---")
        st.subheader("🔐 Login")
        st.caption("Enter your access code to continue")

        access_code = st.text_input(
            "Access Code",
            type="password",
            placeholder="XXXX-XXXX-XXXX",
            help="Enter the access code provided by the admin"
        )

        if st.session_state.login_error:
            st.error(st.session_state.login_error)

        col_login, col_admin = st.columns(2)

        if col_login.button("🚀 Login", use_container_width=True):
            if not access_code:
                st.session_state.login_error = "Please enter your access code"
                st.rerun()
            else:
                # Validate login
                success, user_data, message = validate_login(
                    access_code.strip().upper()
                )

                if success:
                    st.session_state.authenticated = True
                    st.session_state.user = user_data
                    st.session_state.is_admin = user_data.get("is_admin", False)
                    st.session_state.login_error = None
                    st.rerun()
                else:
                    st.session_state.login_error = message
                    st.rerun()

        if col_admin.button("⚙️ Admin", use_container_width=True):
            st.session_state.show_admin_login = True
            st.rerun()

        # Admin login popup
        if st.session_state.get("show_admin_login"):
            st.markdown("---")
            st.subheader("🔒 Admin Access")
            admin_pass = st.text_input(
                "Admin Password",
                type="password",
                key="admin_pass_input"
            )
            col_a1, col_a2 = st.columns(2)
            if col_a1.button("Enter Admin", use_container_width=True):
                if admin_pass == ADMIN_PASSWORD:
                    st.session_state.admin_authenticated = True
                    st.session_state.authenticated = True
                    st.session_state.user = {
                        "id": 0,
                        "username": "Admin",
                        "is_admin": True
                    }
                    st.session_state.is_admin = True
                    st.session_state.show_admin_login = False
                    st.rerun()
                else:
                    st.error("Wrong admin password!")
            if col_a2.button("Cancel", use_container_width=True):
                st.session_state.show_admin_login = False
                st.rerun()

        st.markdown("---")
        st.caption("🔒 Secured by Mcall AI — Unauthorized access is prohibited")


def show_admin_panel():
    """Full admin panel for managing users"""
    from database import (
        get_all_users, toggle_user_status,
        delete_user, get_login_stats,
        generate_access_code, create_user,
        clear_login_attempts
    )
    import pandas as pd

    st.title("⚙️ Mcall Admin Panel")
    st.caption("Manage users and access codes")

    # Stats
    stats = get_login_stats()
    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Active Users", stats["active_users"]) 
    col2.metric("Total Logins", stats["total_logins"])
    col3.metric("Failed Attempts", stats["failed_logins"])
    col4.metric("Today's Logins", stats["today_logins"])

    # Clear lockouts button
    if stats["failed_logins"] > 0:
        st.warning(f"⚠️ {stats['failed_logins']} failed login attempts recorded")
        if st.button("🔓 Clear All Lockouts", use_container_width=True):
            clear_login_attempts()
            st.success("✅ All lockouts cleared — users can login again!")
            st.rerun()

    st.markdown("---")

    # Generate new user
    st.subheader("➕ Generate New User")
    col_u1, col_u2, col_u3 = st.columns(3)
    new_username = col_u1.text_input(
        "Username",
        placeholder="e.g. John Trader"
    )
    expiry = col_u2.date_input("Expiry Date (optional)")
    notes = col_u3.text_input("Notes", placeholder="e.g. Premium user")

    if st.button("🎲 Generate Access Code", use_container_width=True):
        if not new_username:
            st.error("Please enter a username")
        else:
            new_code = generate_access_code()
            expiry_str = expiry.strftime("%Y-%m-%d") if expiry else None
            success, result = create_user(
                new_username, new_code,
                is_admin=False,
                expiry_date=expiry_str,
                notes=notes
            )
            if success:
                st.session_state["new_code"] = new_code
                st.session_state["new_username"] = new_username
                st.rerun()
            else:
                st.error(f"Failed to create user: {result}")

    # Show newly generated code
    if st.session_state.get("new_code"):
        st.markdown("---")
        st.success("✅ New user created!")
        st.markdown(f"""
        <div style='background: #1a1a2e; padding: 1.5rem;
                    border-radius: 10px; border: 2px solid #26a69a;
                    text-align: center;'>
            <h3>👤 {st.session_state['new_username']}</h3>
            <h1 style='color: #26a69a; letter-spacing: 0.3rem;'>
                {st.session_state['new_code']}
            </h1>
            <p style='color: #888;'>Share this code with the user — it cannot be recovered</p>
        </div>
        """, unsafe_allow_html=True)

        col_copy, col_clear = st.columns(2)
        if col_clear.button("✅ Done — Clear Code"):
            st.session_state["new_code"] = None
            st.session_state["new_username"] = None
            st.rerun()

    st.markdown("---")

    # User list
    st.subheader("👥 All Users")
    users = get_all_users()

    if not users:
        st.info("No users yet. Generate your first user above!")
    else:
        for user in users:
            uid, ts, uname, active, is_adm, expiry, last_login, login_count, unotes = user

            status_color = "🟢" if active else "🔴"
            admin_badge = "👑 Admin" if is_adm else "👤 User"

            with st.expander(f"{status_color} {uname} — {admin_badge} | Logins: {login_count}"):
                col_i1, col_i2, col_i3 = st.columns(3)
                col_i1.write(f"**Created:** {ts}")
                col_i2.write(f"**Last Login:** {last_login or 'Never'}")
                col_i3.write(f"**Expiry:** {expiry or 'Never'}")

                if unotes:
                    st.write(f"**Notes:** {unotes}")

                col_btn1, col_btn2, col_btn3 = st.columns(3)

                # Toggle active status
                if active:
                    if col_btn1.button(f"🔴 Deactivate",
                                      key=f"deact_{uid}",
                                      use_container_width=True):
                        toggle_user_status(uid, False)
                        st.success(f"✅ {uname} deactivated")
                        st.rerun()
                else:
                    if col_btn1.button(f"🟢 Activate",
                                      key=f"act_{uid}",
                                      use_container_width=True):
                        toggle_user_status(uid, True)
                        st.success(f"✅ {uname} activated")
                        st.rerun()

                # Delete user
                if col_btn3.button(f"🗑️ Delete User",
                                  key=f"del_user_{uid}",
                                  use_container_width=True):
                    delete_user(uid)
                    st.success(f"✅ {uname} deleted")
                    st.rerun()

    st.markdown("---")
    if st.button("🚪 Logout Admin", use_container_width=True):
        for key in list(st.session_state.keys()):
            del st.session_state[key]
        st.rerun()


def logout():
    """Log out the current user"""
    for key in list(st.session_state.keys()):
        del st.session_state[key]
