import os
import time
import sqlite3
import hashlib
import secrets
from datetime import datetime
from pathlib import Path
from typing import Generator

import streamlit as st
try:
    from streamlit_cookies_controller import CookieController
except Exception:
    CookieController = None
from google import genai
from google.genai import errors as genai_errors
from google.genai import types

# Always load .env beside this file, wherever Streamlit is launched from.
# Users never paste a key: only the owner sets GEMINI_API_KEY in .env.
BASE_DIR = Path(__file__).resolve().parent
for _line in (BASE_DIR / ".env").read_text().splitlines() if (BASE_DIR / ".env").exists() else []:
    if _line.startswith("GEMINI_API_KEY="):
        os.environ["GEMINI_API_KEY"] = _line.split("=", 1)[1].strip().strip('"').strip("'")



APP_NAME = "Maestro AI"
APP_TAGLINE = "Intelligent Conversational Assistant powered by Google Gemini"

MODEL_OPTIONS = {
    "Gemini 3.5 Flash-Lite (Fast, Free Tier Friendly)": "gemini-3.5-flash-lite",
    "Gemini 2.5 Flash (Balanced)": "gemini-2.5-flash",
    "Gemini 2.5 Pro (Capable)": "gemini-2.5-pro",
    "Gemini 2.0 Flash-Lite (Lightweight)": "gemini-2.0-flash-lite",
    "Custom Model ID": "__custom__",
}

PERSONA_PRESETS = {
    "General Assistant": (
        "You are Maestro AI, a helpful, clear, and knowledgeable assistant. "
        "Give accurate, well-structured answers tailored to the user's question."
    ),
    "Software Engineer": (
        "You are Maestro AI, an experienced software engineer. Provide clean, "
        "idiomatic, well-commented code with brief explanations of trade-offs."
    ),
    "Writing & Editing Coach": (
        "You are Maestro AI, a sharp editor and writing coach. Improve clarity, "
        "tone, and flow while preserving the user's original voice."
    ),
    "Study Tutor": (
        "You are Maestro AI, a patient tutor. Break down complex concepts step by "
        "step using simple analogies and quick examples."
    ),
    "Custom": "",
}

STARTER_PROMPTS = [
    "💡 Explain APIs in simple terms",
    "🐍 Write Python email validator",
    "🚀 5 productivity habits",
    "✉️ Draft polite follow-up email",
]



DB=str(BASE_DIR / "users.db")
def db():
 c=sqlite3.connect(DB)
 c.execute("CREATE TABLE IF NOT EXISTS users(email TEXT PRIMARY KEY,salt TEXT,hash TEXT)")
 c.execute("CREATE TABLE IF NOT EXISTS chats(id INTEGER PRIMARY KEY AUTOINCREMENT,email TEXT,role TEXT,content TEXT,created_at TEXT)")
 c.execute("CREATE TABLE IF NOT EXISTS sessions(token_hash TEXT PRIMARY KEY,email TEXT,created_at TEXT)")
 return c
def _token_hash(raw): return hashlib.sha256(raw.encode()).hexdigest()
def make_token(email):
 raw=secrets.token_urlsafe(32);c=db()
 c.execute("INSERT INTO sessions VALUES(?,?,?)",(_token_hash(raw),email,datetime.now().isoformat()));c.commit();c.close();return raw
def user_from_token(raw):
 if not raw: return None
 c=db();r=c.execute("SELECT email FROM sessions WHERE token_hash=?",(_token_hash(raw),)).fetchone();c.close()
 return r[0] if r else None
def delete_token(raw):
 if not raw: return
 c=db();c.execute("DELETE FROM sessions WHERE token_hash=?",(_token_hash(raw),));c.commit();c.close()
def save_msg(email,role,content):
 c=db();c.execute("INSERT INTO chats(email,role,content,created_at) VALUES(?,?,?,?)",(email,role,content,datetime.now().isoformat()));c.commit();c.close()
def load_msgs(email):
 c=db();rows=c.execute("SELECT role,content FROM chats WHERE email=? ORDER BY id",(email,)).fetchall();c.close()
 return [{"role":r,"content":t} for r,t in rows]
def clear_msgs(email):
 c=db();c.execute("DELETE FROM chats WHERE email=?",(email,));c.commit();c.close()
def hash_pw(pw,salt): return hashlib.pbkdf2_hmac("sha256",pw.encode(),bytes.fromhex(salt),200000).hex()
def register(email,pw):
 salt=secrets.token_hex(16)
 try:
  c=db();c.execute("INSERT INTO users VALUES(?,?,?)",(email.strip().lower(),salt,hash_pw(pw,salt)));c.commit();return True
 except: return False
def login(email,pw):
 c=db();r=c.execute("SELECT salt,hash FROM users WHERE email=?",(email.strip().lower(),)).fetchone()
 return bool(r and secrets.compare_digest(r[1],hash_pw(pw,r[0])))

def load_saved_api_key() -> str:
    """Read API key from Streamlit secrets or environment variables."""
    env_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if env_key:
        return env_key.strip()
    try:
        secret_key = st.secrets.get("GEMINI_API_KEY") or st.secrets.get(
            "GOOGLE_API_KEY"
        )
        if secret_key:
            return str(secret_key).strip()
    except Exception:
        # No secrets.toml configured; fall back to sidebar input
        pass
    return ""


def get_client(api_key: str) -> genai.Client:
    """Create a Google Gen AI client using the native Gemini endpoint."""
    return genai.Client(api_key=api_key)


def build_contents(messages: list[dict[str, str]]) -> list[types.Content]:
    """Convert session chat history to Gemini Content objects."""
    contents: list[types.Content] = []
    for msg in messages:
        role = "user" if msg["role"] == "user" else "model"
        contents.append(
            types.Content(
                role=role,
                parts=[types.Part.from_text(text=msg["content"])],
            )
        )
    return contents


def stream_gemini_response(
    client: genai.Client,
    model_id: str,
    messages: list[dict[str, str]],
    system_instruction: str,
    temperature: float,
    max_output_tokens: int,
) -> Generator[str, None, None]:
    """Yield text chunks incrementally from Gemini."""
    config = types.GenerateContentConfig(
        system_instruction=system_instruction or None,
        temperature=temperature,
        max_output_tokens=max_output_tokens,
    )
    response_stream = client.models.generate_content_stream(
        model=model_id,
        contents=build_contents(messages),
        config=config,
    )
    for chunk in response_stream:
        if chunk.text:
            yield chunk.text


def format_chat_export(messages: list[dict[str, str]], model_id: str) -> str:
    """Format conversation history as clean Markdown for download."""
    lines = [
        f"# {APP_NAME} — Chat Transcript",
        f"- **Model:** `{model_id}`",
        f"- **Exported:** {datetime.now().strftime('%Y-%m-%d %H:%M')}",
        "",
    ]
    for msg in messages:
        speaker = "You" if msg["role"] == "user" else APP_NAME
        lines.append(f"### {speaker}")
        lines.append(msg["content"])
        lines.append("")
    return "\n".join(lines)


def inject_styles() -> None:
    """Apply subtle, modern styling (dark/light from sidebar toggle)."""
    dark = st.session_state.get("dark", True)
    app_css = "" if dark else ".stApp{background:#f8fafc;color:#0f172a} [data-testid='stSidebar']{background:#e2e8f0!important} [data-testid='stSidebar'] *{color:#0f172a!important}"
    st.markdown(
        """
        <style>
        .block-container {
            padding-top: 2rem;
            padding-bottom: 5rem;
            max-width: 860px;
        }
        .maestro-header {
            padding: 0.25rem 0 1rem 0;
            border-bottom: 1px solid rgba(128, 128, 128, 0.2);
            margin-bottom: 1.5rem;
        }
        .maestro-title {
            font-size: 2rem;
            font-weight: 700;
            margin: 0;
            letter-spacing: -0.02em;
        }
        
        [data-testid="stSidebar"]{background:linear-gradient(180deg,#0f172a,#1e293b)}
        [data-testid="stSidebar"] *{color:#f8fafc!important}
        .stButton button{border-radius:12px}
        [data-testid="stChatMessage"]{border-radius:16px;padding:12px}
        .maestro-subtitle {
            margin: 0.25rem 0 0 0;
            opacity: 0.72;
            font-size: 0.95rem;
        }
        """ + app_css + """
        </style>
        """,
        unsafe_allow_html=True,
    )


def handle_api_error(exc: Exception, model_id: str) -> str:
    """Translate API errors into clear, actionable messages."""
    raw = str(exc)
    lower = raw.lower()

    if "429" in raw or "resource_exhausted" in lower or "quota" in lower:
        return (
            f"**Rate limit or quota reached** for `{model_id}` on your current tier. "
            "Wait a moment and try again, or switch to a lighter model like "
            "`gemini-3.5-flash-lite` or `gemini-2.0-flash-lite` in the sidebar."
        )
    if "401" in raw or "403" in raw or "api key" in lower or "invalid" in lower:
        return (
            "**Authentication failed.** Double-check that your Gemini API key is "
            "active and copied completely in the server `.env` file. "
            "Note that newer `AQ.` keys from Google AI Studio work natively with "
            "this app via the `google-genai` SDK."
        )
    if "404" in raw or "not found" in lower:
        return (
            f"**Model `{model_id}` was not found** or isn't enabled for your account. "
            "Try selecting another model in the sidebar."
        )
    return f"**Could not generate a response:** {raw}"


def main() -> None:
    st.set_page_config(
        page_title=APP_NAME,
        page_icon="✦",
        layout="centered",
        initial_sidebar_state="expanded",
    )
    inject_styles()
    cookies = CookieController(key="maestro_cookies") if CookieController else None
    if "user" not in st.session_state:
        token = st.query_params.get("auth")
        if not token and cookies:
            try:
                cookies.getAll()
                token = cookies.get("maestro_auth")
            except Exception: token = None
        email = user_from_token(token) if token else None
        if email:
            st.session_state.user = email
            st.session_state.auth_token = token
            st.query_params["auth"] = token

    def start_session(email):
        token = make_token(email)
        st.session_state.user = email
        st.session_state.auth_token = token
        st.query_params["auth"] = token
        if cookies:
            try:
                cookies.set("maestro_auth", token, max_age=60*60*24*365)
                st.session_state.cookie_saved = True
                time.sleep(1.5)  # let the cookie component actually write before rerun
            except Exception: pass

    if "user" not in st.session_state:
        st.title("✦ Maestro AI"); tab1,tab2=st.tabs(["Sign in","Create account"])
        with tab1:
            e=st.text_input("Email",key="le");p=st.text_input("Password",type="password",key="lp")
            if st.button("Sign in"):
                if login(e,p): start_session(e.strip().lower());st.rerun()
                else: st.error("Wrong email or password")
        with tab2:
            e=st.text_input("Email",key="re");p=st.text_input("Password",type="password",key="rp");p2=st.text_input("Confirm password",type="password",key="rp2")
            if st.button("Create account"):
                if "@" not in e or "." not in e.split("@")[-1]: st.error("Enter a valid email")
                elif len(p)<8: st.error("Password minimum 8 characters")
                elif p!=p2: st.error("Passwords do not match")
                elif register(e,p): start_session(e.strip().lower());st.rerun()
                else: st.error("Email already registered")
        return

    if cookies and st.session_state.get("auth_token") and not st.session_state.get("cookie_saved"):
        try:
            cookies.set("maestro_auth", st.session_state.auth_token, max_age=60*60*24*365)
            st.session_state.cookie_saved = True
        except Exception: pass
    if "messages" not in st.session_state:
        st.session_state.messages = load_msgs(st.session_state.user)
    if "pending_prompt" not in st.session_state:
        st.session_state.pending_prompt = None

    saved_key = load_saved_api_key()

    with st.sidebar:
        st.markdown(f"## ✦ {APP_NAME}")
        st.markdown(f"👤 **{st.session_state.user}**")
        if st.button("➕ New Chat",use_container_width=True,type="primary"):
            clear_msgs(st.session_state.user);st.session_state.messages=[];st.rerun()
        q=st.text_input("🔍 Search this chat",key="search_chats")
        if q:
            hits=[m for m in st.session_state.messages if q.lower() in m["content"].lower()]
            st.caption(f"{len(hits)} result(s) for '{q}'")
            for m in hits[:5]: st.caption(("🧑 " if m["role"]=="user" else "🤖 ")+m["content"][:80])
        lang=st.selectbox("🌐 Language",["English","Urdu","Pashto"],key="lang")
        st.toggle("🌙 Dark theme",value=True,key="dark")
        fc1,fc2=st.columns(2)
        with fc1:
            if st.button("👍 Good",use_container_width=True):
                st.session_state.good=st.session_state.get("good",0)+1;st.toast("Thanks for feedback!")
        with fc2:
            if st.button("👎 Bad",use_container_width=True):
                st.session_state.bad=st.session_state.get("bad",0)+1;st.toast("Feedback saved, we will improve.")
        st.caption(f"Feedback: 👍 {st.session_state.get('good',0)} · 👎 {st.session_state.get('bad',0)}")
        mc1,mc2=st.columns(2)
        mc1.metric("Messages",len(st.session_state.messages))
        mc2.metric("Words",sum(len(m["content"].split()) for m in st.session_state.messages))
        if st.button("📝 Summarize chat",use_container_width=True,disabled=not st.session_state.messages):
            st.session_state.pending_prompt="Summarize our conversation so far in clear bullet points.";st.rerun()
        up=st.file_uploader("📎 Attach text file",type=["txt","md","py","csv","json"])
        if up is not None:
            st.session_state.file_name=up.name
            st.session_state.file_text=up.read().decode("utf-8",errors="ignore")[:8000]
            st.success(f"Attached: {up.name}")
        if st.session_state.get("file_name"):
            st.caption(f"Attached file: {st.session_state.file_name}")
            if st.button("Remove attachment"):
                st.session_state.pop("file_name",None);st.session_state.pop("file_text",None);st.rerun()
        with st.expander("Privacy"): st.write("Your chats stay in your account. API key is server-side only.")
        st.caption("Recent chats")
        for m in [x for x in st.session_state.get("messages",[]) if x["role"]=="user"][-5:][::-1]:
            st.caption("💬 "+m["content"][:35])
        if st.button("Sign out", use_container_width=True):
            delete_token(st.session_state.get("auth_token"))
            if cookies:
                try: cookies.remove("maestro_auth")
                except Exception: pass
            st.query_params.clear()
            st.session_state.clear(); st.rerun()
        st.caption("Settings & Model Controls")

        api_key = saved_key

        if api_key:
            st.success("API key loaded", icon="✅")
        else:
            st.warning("Server API key not configured.", icon="🔑")

        st.divider()

        model_label = st.selectbox(
            "Model",
            options=list(MODEL_OPTIONS.keys()),
            index=0,
        )
        selected_model = MODEL_OPTIONS[model_label]
        if selected_model == "__custom__":
            model_id = st.text_input(
                "Custom Model ID",
                value="gemini-3.5-flash-lite",
                placeholder="e.g., gemini-2.5-flash",
            ).strip()
        else:
            model_id = selected_model

        persona_name = st.selectbox(
            "Assistant Persona",
            options=list(PERSONA_PRESETS.keys()),
            index=0,
        )
        default_system = PERSONA_PRESETS[persona_name]
        system_instruction = st.text_area(
            "System Instructions",
            value=default_system,
            height=110,
            placeholder="Describe how Maestro AI should respond...",
        ).strip()
        system_instruction += f"\nRespond in {lang} language unless the user asks for another language."

        with st.expander("Advanced Parameters"):
            temperature = st.slider(
                "Temperature",
                min_value=0.0,
                max_value=2.0,
                value=0.7,
                step=0.1,
                help="Lower values are more focused; higher values are more creative.",
            )
            max_output_tokens = st.slider(
                "Max Output Tokens",
                min_value=256,
                max_value=4096,
                value=1024,
                step=256,
            )

        st.divider()

        if st.session_state.messages:
            st.download_button(
                "⬇️ Export chat (.md)",
                data=format_chat_export(st.session_state.messages, model_id),
                file_name="maestro_ai_chat.md",
                mime="text/markdown",
                use_container_width=True,
            )
        else:
            st.button("⬇️ Export chat (.md)", disabled=True, use_container_width=True)

        st.caption(
            f"Active model: `{model_id}`\n\n"
            "Free-tier quotas apply per Google AI Studio project."
        )

    # Header
    st.markdown(
        f"""
        <div class="maestro-header">
            <h1 class="maestro-title">✦ {APP_NAME}</h1>
            <p class="maestro-subtitle">{APP_TAGLINE}</p>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # Empty state with starter prompts
    if not st.session_state.messages:
        st.markdown("Start a conversation below or try a quick prompt:")
        cols = st.columns(2)
        for idx, prompt_text in enumerate(STARTER_PROMPTS):
            with cols[idx % 2]:
                if st.button(prompt_text, key=f"starter_{idx}", use_container_width=True):
                    st.session_state.pending_prompt = prompt_text
                    st.rerun()

    # Render existing conversation
    for message in st.session_state.messages:
        avatar = "🧑‍💻" if message["role"] == "user" else "🤖"
        with st.chat_message(message["role"], avatar=avatar):
            st.markdown(message["content"])

    # Determine incoming prompt (either starter click or chat box)
    user_input = st.chat_input(f"Message {APP_NAME}...")
    prompt = user_input or st.session_state.pending_prompt
    if st.session_state.pending_prompt:
        st.session_state.pending_prompt = None

    if not prompt:
        return

    if not api_key:
        st.error(
            "Maestro AI is not configured yet. The owner must set `GEMINI_API_KEY` "
            "in the `.env` file beside app.py, then restart. Users never paste a key."
        )
        return

    if not model_id:
        st.error("Please choose or enter a valid Gemini model ID in the sidebar.")
        return

    # Append and show user message
    st.session_state.messages.append({"role": "user", "content": prompt})
    save_msg(st.session_state.user, "user", prompt)
    model_messages = list(st.session_state.messages)
    if st.session_state.get("file_text"):
        model_messages[-1] = {"role": "user", "content": prompt + f"\n\nAttached file ({st.session_state.get('file_name','file')}):\n" + st.session_state["file_text"]}
    with st.chat_message("user", avatar="🧑‍💻"):
        st.markdown(prompt)

    # Stream real AI response from Gemini
    with st.chat_message("assistant", avatar="🤖"):
        try:
            client = get_client(api_key)
            full_response = st.write_stream(
                stream_gemini_response(
                    client=client,
                    model_id=model_id,
                    messages=model_messages,
                    system_instruction=system_instruction,
                    temperature=temperature,
                    max_output_tokens=max_output_tokens,
                )
            )
            if full_response:
                st.session_state.messages.append(
                    {"role": "assistant", "content": str(full_response)}
                )
                save_msg(st.session_state.user, "assistant", str(full_response))
            else:
                st.warning("The model returned an empty response. Please try again.")
        except genai_errors.APIError as exc:
            st.error(handle_api_error(exc, model_id))
        except Exception as exc:
            st.error(handle_api_error(exc, model_id))


if __name__ == "__main__":
    main()
