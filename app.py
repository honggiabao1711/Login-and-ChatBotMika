import os
import json
import time
import requests
import streamlit as st

# ==== Optional (Firebase) ====
import pyrebase
import firebase_admin
from firebase_admin import credentials, firestore

# -------------------- PAGE CONFIG --------------------
st.set_page_config(page_title="Mini Travel App", page_icon="🧭", layout="centered")

# -------------------- FIREBASE INIT --------------------
FIREBASE_CLIENT = st.secrets.get("firebase_client", None)
FIREBASE_ADMIN = st.secrets.get("firebase_admin", None)

def init_firebase():
    auth = None
    db = None
    try:
        if FIREBASE_CLIENT:
            firebase = pyrebase.initialize_app(dict(FIREBASE_CLIENT))
            auth = firebase.auth()
    except Exception as e:
        st.toast(f"Pyrebase init failed: {e}", icon="⚠️")

    try:
        if FIREBASE_ADMIN:
            if not firebase_admin._apps:
                cred = credentials.Certificate(dict(FIREBASE_ADMIN))
                firebase_admin.initialize_app(cred)
            db = firestore.client()
    except Exception as e:
        st.toast(f"Firestore init failed: {e}", icon="⚠️")

    return auth, db

auth, db = init_firebase()

# -------------------- OLLAMA --------------------
OLLAMA_HOST = os.getenv("OLLAMA_HOST", "http://127.0.0.1:11434").rstrip("/")
MODEL = os.getenv("OLLAMA_MODEL", "llama3.2:1b")

def ollama_health():
    try:
        r = requests.get(f"{OLLAMA_HOST}/api/tags", timeout=3)
        return r.ok
    except Exception:
        return False

def ollama_chat(messages, stream=False, temperature=0.2):
    url = f"{OLLAMA_HOST}/api/chat"
    payload = {"model": MODEL, "messages": messages, "stream": stream,
               "options": {"temperature": temperature}}
    r = requests.post(url, json=payload, timeout=60, stream=stream)
    r.raise_for_status()
    if stream:
        for line in r.iter_lines():
            if not line:
                continue
            try:
                data = json.loads(line.decode("utf-8"))
                content = data.get("message", {}).get("content", "")
                if content:
                    yield content
            except Exception:
                continue
    else:
        data = r.json()
        return data.get("message", {}).get("content", "")

# -------------------- SESSION --------------------
if "user" not in st.session_state:
    st.session_state.user = None  # {"email","uid"}
if "messages" not in st.session_state:
    st.session_state.messages = []  # [{role, content, ts}]
if "itinerary" not in st.session_state:
    st.session_state.itinerary = {
        "origin": "", "destination": "", "start": "", "end": "",
        "interests": "", "pace": "normal"
    }

# -------------------- PERSIST CHAT (Firestore) --------------------
def load_history_for_user(uid: str):
    """Load last 100 messages from Firestore into session_state.messages"""
    if not db:
        return
    try:
        docs = (db.collection("users").document(uid)
                .collection("messages")
                .order_by("ts")
                .limit(100)
                .stream())
        msgs = []
        for d in docs:
            x = d.to_dict()
            if "role" in x and "content" in x:
                msgs.append({"role": x["role"], "content": x["content"], "ts": x.get("ts", 0)})
        st.session_state.messages = msgs
    except Exception as e:
        st.toast(f"Load history failed: {e}", icon="⚠️")

def save_message(uid: str, role: str, content: str, ts: int):
    """Append one message to Firestore under users/{uid}/messages"""
    if not db:
        return
    try:
        ref = db.collection("users").document(uid).collection("messages")
        ref.add({"role": role, "content": content, "ts": ts})
    except Exception as e:
        st.toast(f"Save message failed: {e}", icon="⚠️")

# -------------------- AUTH UI --------------------
def auth_ui():
    tabs = st.tabs(["🔐 Login", "🆕 Register"])

    with tabs[0]:
        with st.form("login_form"):
            email = st.text_input("Email")
            password = st.text_input("Password", type="password")
            login_btn = st.form_submit_button("Login")
        if login_btn:
            try:
                user = auth.sign_in_with_email_and_password(email, password)
                st.session_state.user = {"email": email, "uid": user["localId"]}
                st.success("✅ Đăng nhập thành công!")
                # load history
                if db:
                    load_history_for_user(st.session_state.user["uid"])
                st.rerun()
            except Exception as e:
                st.error(f"Login thất bại: {e}")

    with tabs[1]:
        with st.form("register_form"):
            email_r = st.text_input("Email", key="reg_email")
            pass_r = st.text_input("Password", type="password", key="reg_pass")
            reg_btn = st.form_submit_button("Register")
        if reg_btn:
            try:
                auth.create_user_with_email_and_password(email_r, pass_r)
                st.success("🎉 Tạo tài khoản thành công! Hãy đăng nhập.")
            except Exception as e:
                st.error(f"Đăng ký thất bại: {e}")

# -------------------- PROMPT PIPELINE --------------------
def handle_prompt(prompt: str):
    """Append user msg, stream assistant, persist both if logged-in."""
    ts = int(time.time())
    st.session_state.messages.append({"role": "user", "content": prompt, "ts": ts})
    if st.session_state.user and db:
        save_message(st.session_state.user["uid"], "user", prompt, ts)

    # Render user immediately
    with st.chat_message("user"):
        st.markdown(prompt)

    # Call Ollama + stream
    with st.chat_message("assistant"):
        placeholder = st.empty()
        reply = ""
        try:
            for chunk in ollama_chat(
                [{"role": m["role"], "content": m["content"]} for m in st.session_state.messages],
                stream=True
            ):
                reply += chunk
                placeholder.markdown(reply)
        except Exception as e:
            st.error(f"⚠️ Kết nối Ollama lỗi: {e}")
            return

    ts2 = int(time.time())
    st.session_state.messages.append({"role": "assistant", "content": reply, "ts": ts2})
    if st.session_state.user and db:
        save_message(st.session_state.user["uid"], "assistant", reply, ts2)

# -------------------- ITINERARY UI --------------------
def itinerary_ui():
    st.subheader("🗺️ Itinerary form")

    defaults = st.session_state.itinerary
    options = ["relaxed", "normal", "tight"]
    idx = options.index(defaults.get("pace", "normal")) if defaults.get("pace", "normal") in options else 1

    with st.form("itinerary_form_widget", clear_on_submit=False):
        origin = st.text_input("Origin city", value=defaults.get("origin",""))
        destination = st.text_input("Destination city", value=defaults.get("destination",""))
        c1, c2 = st.columns(2)
        with c1:
            start = st.text_input("Start date (YYYY-MM-DD)", value=defaults.get("start",""))
        with c2:
            end   = st.text_input("End date (YYYY-MM-DD)",   value=defaults.get("end",""))
        interests = st.text_input("Interests (food/museums/nature/nightlife)", value=defaults.get("interests",""))
        pace = st.selectbox("Pace", options, index=idx)

        c3, c4 = st.columns(2)
        with c3:
            save_btn = st.form_submit_button("💾 Save")
        with c4:
            gen_btn = st.form_submit_button("✨ Generate itinerary from form")

    if save_btn:
        st.session_state.itinerary = {
            "origin": origin, "destination": destination,
            "start": start, "end": end, "interests": interests, "pace": pace
        }
        st.success("Itinerary saved!")

    if gen_btn:
        if not (origin and destination and start and end):
            st.warning("Vui lòng điền Origin, Destination, Start, End trước đã.")
        else:
            prompt = (
                f"Create a day-by-day itinerary for a trip.\n"
                f"Origin: {origin}\nDestination: {destination}\n"
                f"Start: {start}\nEnd: {end}\n"
                f"Interests: {interests or 'general'}\nPace: {pace}\n"
                "Output format by day with Morning / Afternoon / Evening and short explanations."
            )
            handle_prompt(prompt)

    st.button("📋 Prefill from last AI message", on_click=lambda: prefill_from_ai(
        next((m["content"] for m in reversed(st.session_state.messages) if m["role"]=="assistant"), "")
    ))

def prefill_from_ai(text: str):
    form = st.session_state.itinerary.copy()
    for line in text.splitlines():
        l = line.lower()
        if "origin" in l:
            form["origin"] = line.split(":", 1)[1].strip()
        elif "destination" in l:
            form["destination"] = line.split(":", 1)[1].strip()
        elif "start" in l:
            form["start"] = line.split(":", 1)[1].strip()
        elif "end" in l:
            form["end"] = line.split(":", 1)[1].strip()
        elif "interests" in l:
            form["interests"] = line.split(":", 1)[1].strip()
        elif "pace" in l:
            form["pace"] = line.split(":", 1)[1].strip()
    st.session_state.itinerary = form
    st.toast("Prefilled from last AI message.", icon="📋")

# -------------------- MAIN --------------------
st.title("🧭 Mini Travel Chat App")

if not st.session_state.user:
    auth_ui()
else:
    st.success(f"Xin chào, **{st.session_state.user['email']}**")
    c1, c2, c3 = st.columns(3)
    with c1:
        if st.button("🚪 Logout"):
            st.session_state.user = None
            st.session_state.messages = []
            st.rerun()
    with c2:
        if st.button("🗑️ Clear chat (local)"):
            st.session_state.messages = []
            st.rerun()
    with c3:
        st.caption("Chat is auto-saved per message when logged in.")

    # Ollama status
    if ollama_health():
        st.caption(f"✅ Ollama connected: {OLLAMA_HOST} • Model: {MODEL}")
    else:
        st.caption(f"❌ Cannot connect to Ollama at {OLLAMA_HOST}")

    st.divider()
    itinerary_ui()
    st.divider()

    st.subheader("💬 Chat with AI")
    # render history first
    for msg in st.session_state.messages:
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])

    # free-chat input
    if prompt := st.chat_input("Nhập tin nhắn hoặc yêu cầu gợi ý lịch trình..."):
        handle_prompt(prompt)
