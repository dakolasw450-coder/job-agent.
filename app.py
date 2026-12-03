import os, sqlite3
import streamlit as st
from google import genai

DB = "jobs.db"
GEMINI_KEY = os.environ.get("GEMINI_API_KEY", "")
client = genai.Client(api_key=GEMINI_KEY)

# 🚀 قائمة النماذج (سيحاول الأول، فإن فشل ينتقل للثاني وهكذا)
MODELS = ["gemini-3.8-flash", "gemini-2.0-flash", "gemini-1.5-flash"]

def init_db():
    c = sqlite3.connect(DB)
    c.executescript("""
    CREATE TABLE IF NOT EXISTS jobs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        company TEXT, title TEXT, city TEXT, link TEXT,
        email TEXT, website TEXT, phone TEXT, socials TEXT,
        status TEXT DEFAULT 'new',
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
    sys = f"""أنت مساعد تقديمات ألمانية. سياق العرض:
- الشركة: {job['company']}
- الوظيفة: {job['title']}
- المدينة: {job['city']}
- الرابط: {job['link']}
- الإيميل: {job['email'] or 'غير محدد'}

المستخدم: 20 سنة، B2 ألمانية، يريد سكناً.
ساعده في: كتابة Anschreiben، ترجمة الردود، تعديل النصوص.
كن عملياً بالعربية مع الأمثلة الألمانية."""

    contents = []
    for m in history:
        role = "user" if m['role'] == 'user' else "model"
        contents.append({"role": role, "parts": [{"text": m['content']}]})
    contents.append({"role": "user", "parts": [{"text": user_msg}]})

    # 🛡️ نظام الحماية (Fallback)
    last_error = ""
    for model_name in MODELS:
        try:
            response = client.models.generate_content(
                model=model_name,
                contents=contents,
                config={"system_instruction": sys}
            )
            # إذا نجح، نرجع الرد فوراً
            return response.text
        except Exception as e:
            last_error = str(e)
            continue # إذا فشل، يجرب النموذج التالي
            
    # إذا فشلت كل النماذج
    return f"❌ عذراً، جميع النماذج مشغولة حالياً. (الخطأ: {last_error})"

st.set_page_config(page_title="Job Engine", layout="wide", page_icon="💼")
init_db()

with st.sidebar:
    st.title("💼 Job Engine")
    jobs = get_jobs()
    st.metric("الإجمالي", len(jobs))
    c1, c2 = st.columns(2)
    c1.metric("🔴 ردّت", sum(1 for j in jobs if j['status']=='replied'))
    c2.metric("🟡 أُرسل", sum(1 for j in jobs if j['status']=='sent'))
    st.divider()
    filt = st.selectbox("فلتر الحالة", ["الكل","replied","sent","drafted","new"])
    st.divider()
    if st.button("➕ إضافة عرض تجريبي"):
        c = sqlite3.connect(DB)
        c.execute("INSERT INTO jobs (company,title,city,link,email) VALUES (?,?,?,?,?)",
                  ("AWO Test","Pflegefachmann","Berlin","https://awo.de","info@awo.de"))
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
            if st.button("💬 فتح المحادثة", key=f"o{j['id']}"):
                st.session_state['active'] = j['id']
                st.rerun()

with tab_chat:
    aid = st.session_state.get('active')
    if not aid:
        st.info("اختر عرضاً من التبويب الأول.")
    else:
        job = next((x for x in get_jobs() if x['id']==aid), None)
        st.subheader(f"💬 {job['company']} — {job['title']}")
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
        st.divider()
        opts = ["new","drafted","sent","replied"]
        ns = st.selectbox("الحالة", opts, index=opts.index(job['status']))
        if st.button("حفظ الحالة"):
            update_job(aid, status=ns); st.rerun()
