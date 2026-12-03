import os, sqlite3, urllib.parse
import streamlit as st
from google import genai
from groq import Groq

DB = "jobs.db"
GEMINI_KEY = os.environ.get("GEMINI_API_KEY", "")
GROQ_KEY = os.environ.get("GROQ_API_KEY", "")

client = genai.Client(api_key=GEMINI_KEY)
groq_client = Groq(api_key=GROQ_KEY)
MODELS = ["gemini-2.5-flash", "gemini-2.0-flash", "gemini-3.8-flash"]

def init_db():
    c = sqlite3.connect(DB)
    c.executescript("""
    CREATE TABLE IF NOT EXISTS jobs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        company TEXT, title TEXT, city TEXT, link TEXT,
        email TEXT, website TEXT, phone TEXT, socials TEXT,
        status TEXT DEFAULT 'new', 
        chat_url TEXT DEFAULT '', 
        reply_text TEXT, reply_date TEXT,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    );
    CREATE TABLE IF NOT EXISTS messages (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        job_id INTEGER, role TEXT, content TEXT,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    );
    """)
    c.commit(); c.close()

def get_jobs(status_filter=None):
    c = sqlite3.connect(DB); c.row_factory = sqlite3.Row
    q = "SELECT * FROM jobs"
    args = ()
    if status_filter and status_filter != "الكل":
        q += " WHERE status=?"; args = (status_filter,)
    q += " ORDER BY (status='replied') DESC, id DESC"
    rows = c.execute(q, args).fetchall(); c.close()
    return [dict(r) for r in rows]

def get_messages(job_id):
    c = sqlite3.connect(DB); c.row_factory = sqlite3.Row
    rows = c.execute("SELECT * FROM messages WHERE job_id=? ORDER BY id", (job_id,)).fetchall()
    c.close()
    return [dict(r) for r in rows]

def add_message(job_id, role, content):
    c = sqlite3.connect(DB)
    c.execute("INSERT INTO messages (job_id,role,content) VALUES (?,?,?)", (job_id, role, content))
    c.commit(); c.close()

def update_job(job_id, **kw):
    if not kw: return
    c = sqlite3.connect(DB)
    cols = ",".join(f"{k}=?" for k in kw)
    c.execute(f"UPDATE jobs SET {cols} WHERE id=?", (*kw.values(), job_id))
    c.commit(); c.close()

def chat_with_llm(job, history, user_msg):
    sys = f"أنت مساعد تقديمات ألمانية. سياق العرض: {job['company']} - {job['title']} في {job['city']}. الإيميل: {job['email']}. المستخدم: 20 سنة، B2، يريد سكناً."
    contents = [{"role": "user" if m['role']=='user' else "model", "parts": [{"text": m['content']}]} for m in history]
    contents.append({"role": "user", "parts": [{"text": user_msg}]})

    for model_name in MODELS:
        try:
            res = client.models.generate_content(model=model_name, contents=contents, config={"system_instruction": sys})
            return f"🤖 (Gemini):\n\n{res.text}"
        except Exception: pass 

    try:
        g_msgs = [{"role": "system", "content": sys}] + [{"role": "user" if m['role']=='user' else "assistant", "content": m['content']} for m in history] + [{"role": "user", "content": user_msg}]
        res = groq_client.chat.completions.create(messages=g_msgs, model="llama-3.3-70b-versatile")
        return f"🤖 (Groq):\n\n{res.choices[0].message.content}"
    except Exception as e:
        return f"❌ خطأ: {e}"

st.set_page_config(page_title="Job Engine", layout="wide", page_icon="💼")
init_db()

with st.sidebar:
    st.title("💼 Job Engine")
    jobs = get_jobs()
    st.metric("إجمالي العروض", len(jobs))
    filt = st.selectbox("فلتر الحالة", ["الكل","replied","sent","drafted","new"])
    st.divider()
    if st.button("➕ إضافة عرض تجريبي"):
        c = sqlite3.connect(DB)
        c.execute("INSERT INTO jobs (company,title,city,link,email) VALUES (?,?,?,?,?)", ("AWO Test","Pflegefachmann","Berlin","https://awo.de","info@awo.de"))
        c.commit(); c.close(); st.rerun()

tab_jobs, tab_chat = st.tabs(["📋 العروض", "💬 المحادثة"])

with tab_jobs:
    jl = get_jobs(filt)
    if not jl:
        st.info("لا توجد عروض. اضغط ➕ إضافة عرض تجريبي من الشريط الجانبي.")
    for j in jl:
        emoji = {"replied":"🔴","sent":"🟡","drafted":"🟠","new":"⚪"}.get(j['status'],"⚪")
        with st.expander(f"{emoji} {j['company']} — {j['title']} ({j['city']})"):
            st.write(f"**إيميل:** {j['email'] or '❌'}")
            
            # 🌟 هنا السحر: إذا كان هناك رابط محادثة محفوظ، نظهره كزر أخضر
            if j.get('chat_url'):
                st.success(f"🔗 **محادثة محفوظة:** [اضغط هنا للدخول للمحادثة القديمة]({j['chat_url']})")
                
            if st.button("💬 إدارة العرض", key=f"o{j['id']}"):
                st.session_state['active'] = j['id']
                st.rerun()

with tab_chat:
    aid = st.session_state.get('active')
    if not aid:
        st.info("اختر عرضاً من التبويب الأول.")
    else:
        job = next((x for x in get_jobs() if x['id']==aid), None)
        st.subheader(f"💬 {job['company']} — {job['title']}")
        
        # 1️⃣ نفخ المحادثة (تجهيز النص وفتح ChatGPT)
        prompt_text = f"أنا أتقدم لوظيفة {job['title']} في شركة {job['company']} بمدينة {job['city']}. رابط العرض: {job['link']}. إيميلي هو {job['email']}. أنا عمري 20 سنة، لغتي B2، وأبحث عن سكن. الرجاء مساعدتي في كتابة Anschreiben مخصص لهذه الشركة."
        encoded_prompt = urllib.parse.quote(prompt_text)
        chatgpt_url = f"https://chatgpt.com/?q={encoded_prompt}"
        
        st.write("### 🚀 1. ابدأ المحادثة في ChatGPT:")
        st.link_button("🤖 فتح في ChatGPT (مع نقل السياق)", chatgpt_url, use_container_width=True)
        
        st.write("---")
        
        # 2️⃣ لصق الرابط وحفظه
        st.write("### 📥 2. احفظ رابط المحادثة للرجوع إليها لاحقاً:")
        st.info("بعد أن تنتهي من المحادثة في ChatGPT، انسخ رابطها من المتصفح والصقه هنا.")
        new_url = st.text_input("الصق رابط المحادثة هنا (مثلاً: https://chatgpt.com/c/12345...)", value=job.get('chat_url', ''))
        if st.button("💾 حفظ الرابط"):
            update_job(aid, chat_url=new_url)
            st.success("✅ تم الحفظ بنجاح! سيظهر كزر أخضر في قائمة العروض.")
            st.rerun()

        st.write("---")
        
        # 3️⃣ المحادثة الداخلية (احتياطية)
        st.write("### 💬 3. محادثة سريعة (داخل التطبيق):")
        hist = get_messages(aid)
        for m in hist:
            with st.chat_message("user" if m['role']=='user' else "assistant"):
                st.write(m['content'])
        txt = st.chat_input("اكتب رسالتك...")
        if txt:
            add_message(aid, "user", txt)
            with st.chat_message("user"): st.write(txt)
            with st.chat_message("assistant"):
                with st.spinner("يفكر..."):
                    resp = chat_with_llm(job, hist, txt)
                st.write(resp)
            add_message(aid, "assistant", resp)
            st.rerun()
