import io
import re
import threading
from datetime import date
from pathlib import Path

import pandas as pd
import qrcode
import streamlit as st

# ----------------------------
# Configuration & File Paths
# ----------------------------
BASE_DIR = Path(__file__).parent
ATTENDANCE_FILE = BASE_DIR / "attendance.csv"
BASE_COLUMNS = ["SNo", "Name", "Emailid", "contact no"]
DEFAULT_APP_URL = "https://aida-attendance.streamlit.app"

_file_lock = threading.Lock()

st.set_page_config(page_title="AIDA QR Attendance", page_icon="📋", layout="wide")


# ----------------------------
# URL & CSV Helpers
# ----------------------------
def get_base_url() -> str:
    # 1. Explicit override via Streamlit Cloud Secrets
    try:
        secret_url = st.secrets.get("APP_URL", "")
        if secret_url:
            return str(secret_url).strip().rstrip("/")
    except Exception:
        pass

    # 2. Infer from incoming request headers on Streamlit Cloud
    try:
        headers = st.context.headers
        host = headers.get("host") or headers.get("x-forwarded-host", "")
        proto = headers.get("x-forwarded-proto", "https")
        if host and not host.startswith("localhost") and not host.startswith("127.0.0.1"):
            return f"{proto}://{host}".rstrip("/")
    except Exception:
        pass

    return DEFAULT_APP_URL


def load_attendance() -> pd.DataFrame:
    with _file_lock:
        if not ATTENDANCE_FILE.exists():
            df = pd.DataFrame(columns=BASE_COLUMNS)
            df.to_csv(ATTENDANCE_FILE, index=False)
            return df
        df = pd.read_csv(ATTENDANCE_FILE, dtype=str).fillna("")
        for col in BASE_COLUMNS:
            if col not in df.columns:
                df[col] = ""
        return df


def save_attendance(df: pd.DataFrame) -> None:
    with _file_lock:
        tmp = ATTENDANCE_FILE.with_suffix(".csv.tmp")
        tmp.write_text(df.to_csv(index=False), encoding="utf-8")
        tmp.replace(ATTENDANCE_FILE)


def is_valid_email(email: str) -> bool:
    return bool(re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email))


def is_valid_phone(phone: str) -> bool:
    return bool(re.fullmatch(r"\d{10}", phone))


def make_qr_image(url: str) -> bytes:
    qr = qrcode.QRCode(box_size=10, border=4)
    qr.add_data(url)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


# ----------------------------
# Navigation
# ----------------------------
query_params = st.query_params
qr_page = query_params.get("page", "")
qr_date = query_params.get("date", "")

PAGES = [
    "Student Registration",
    "QR Code Attendance (Admin)",
    "Mark Attendance (Student)",
    "Attendance Sheet",
]

if qr_page == "mark":
    default_index = 2
elif qr_page == "register":
    default_index = 0
else:
    default_index = 0

st.sidebar.title("AIDA Attendance")
page = st.sidebar.radio("Navigate", PAGES, index=default_index)


# ----------------------------
# Page 1: Student Registration
# ----------------------------
if page == "Student Registration":
    st.title("Student Registration")

    with st.form("registration_form", clear_on_submit=True):
        name = st.text_input("Full Name")
        email = st.text_input("Email ID")
        contact = st.text_input("Contact No (10 digits)")
        submitted = st.form_submit_button("Register")

    if submitted:
        name_clean = name.strip()
        email_clean = email.strip().lower()
        contact_clean = contact.strip()

        if not name_clean or not email_clean or not contact_clean:
            st.error("All fields are required.")
        elif not is_valid_email(email_clean):
            st.error("Please enter a valid Email ID.")
        elif not is_valid_phone(contact_clean):
            st.error("Contact No must be a 10-digit number.")
        else:
            df = load_attendance()
            existing = df["Emailid"].str.strip().str.lower().tolist()
            if email_clean in existing:
                st.error(f"Email ID '{email_clean}' is already registered.")
            else:
                if df.empty:
                    next_sno = 1
                else:
                    nums = pd.to_numeric(df["SNo"], errors="coerce").dropna()
                    next_sno = int(nums.max()) + 1 if not nums.empty else len(df) + 1

                row = {col: "" for col in df.columns}
                row["SNo"] = str(next_sno)
                row["Name"] = name_clean
                row["Emailid"] = email_clean
                row["contact no"] = contact_clean

                df = pd.concat([df, pd.DataFrame([row])], ignore_index=True)
                save_attendance(df)
                st.success(f"Registered! SNo: {next_sno} | Name: {name_clean}")


# ----------------------------
# Page 2: QR Code Attendance
# ----------------------------
elif page == "QR Code Attendance (Admin)":
    st.title("QR Codes (Projector View)")

    col1, col2 = st.columns(2)
    with col1:
        selected_date = st.date_input("Attendance Date", value=date.today())
        date_str = selected_date.strftime("%d-%m-%Y")
    with col2:
        base_url = st.text_input(
            "Base App URL",
            value=get_base_url(),
            help="Loaded from Streamlit Cloud Secrets (APP_URL).",
        ).strip().rstrip("/")

    register_url = f"{base_url}/?page=register"
    attendance_url = f"{base_url}/?page=mark&date={date_str}"

    qr_reg, qr_att = st.columns(2)
    with qr_reg:
        st.subheader("1. Registration QR")
        st.image(make_qr_image(register_url), caption="Scan to Register", width=300)
        st.code(register_url, language="text")

    with qr_att:
        st.subheader("2. Attendance QR")
        st.image(make_qr_image(attendance_url), caption=f"Scan for {date_str}", width=300)
        st.code(attendance_url, language="text")


# ----------------------------
# Page 3: Mark Attendance
# ----------------------------
elif page == "Mark Attendance (Student)":
    st.title("Mark Attendance")

    target_date = qr_date or date.today().strftime("%d-%m-%Y")
    st.subheader(f"Date: {target_date}")

    with st.form("mark_form"):
        student_email = st.text_input("Enter your registered Email ID")
        submitted = st.form_submit_button("Mark Present")

    if submitted:
        email_clean = student_email.strip().lower()
        if not is_valid_email(email_clean):
            st.error("Please enter a valid Email ID.")
            st.stop()

        df = load_attendance()
        if target_date not in df.columns:
            df[target_date] = ""

        matches = df.index[df["Emailid"].str.strip().str.lower() == email_clean].tolist()
        if not matches:
            st.warning("Email ID not registered. Please register first.")
            st.stop()

        idx = matches[0]
        if df.at[idx, target_date] == "P":
            st.info(f"Already marked Present for {df.at[idx, 'Name']} ({target_date}).")
        else:
            df.at[idx, target_date] = "P"
            save_attendance(df)
            st.success(
                f"Marked Present: SNo {df.at[idx, 'SNo']} | {df.at[idx, 'Name']} | {target_date}"
            )


# ----------------------------
# Page 4: Attendance Sheet
# ----------------------------
else:
    st.title("Attendance Sheet")

    df = load_attendance()
    date_cols = [c for c in df.columns if c not in BASE_COLUMNS]
    selected_view_date = (
        st.selectbox("Summary for Date", date_cols, index=len(date_cols) - 1)
        if date_cols
        else date.today().strftime("%d-%m-%Y")
    )

    total = len(df)
    present = int((df[selected_view_date] == "P").sum()) if selected_view_date in df.columns else 0
    absent = max(0, total - present)

    c1, c2, c3 = st.columns(3)
    c1.metric("Total Registered", total)
    c2.metric("Present", present)
    c3.metric("Absent", absent)

    st.dataframe(df, use_container_width=True, hide_index=True)

    st.download_button(
        label="Download attendance.csv",
        data=df.to_csv(index=False).encode("utf-8"),
        file_name="attendance.csv",
        mime="text/csv",
    )
