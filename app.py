import os, sqlite3, urllib.parse, json, time, re, io
import streamlit as st
import pandas as pd
from google import genai
from curl_cffi import requests
from bs4 import BeautifulSoup

DB = "jobs.db"
GEMINI_KEY = os.environ.get("GEMINI_API_KEY", "")
client = genai.Client(api_key=GEMINI_KEY)
MODELS = ["gemini-2.5-flash", "gemini-2.0-flash", "gemini-3.8-flash"]

def init_db():
    c = sqlite3.connect(DB)
    c.executescript("""
    CREATE TABLE IF NOT EXISTS jobs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        company TEXT, title TEXT, city TEXT, link TEXT,
        description TEXT, 
        email TEXT, website TEXT, phone TEXT, socials TEXT,
        status TEXT DEFAULT 'new', chat_url TEXT DEFAULT '',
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

# ============ Enrichment Tools ============
EMAIL_RE = re.compile(r'[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}')
BAD_EMAILS = ['example.com','sentry','.png','.jpg','.jpeg','.gif','.svg','.webp']

def fetch_page(url, timeout=10):
    try:
        return requests.get(url, impersonate="chrome110", timeout=timeout, allow_redirects=True)
    except: return None

def find_company_info(company, city):
    search_url = f"https://html.duckduckgo.com/html/?q={urllib.parse.quote_plus(f'{company} {city} Impressum Kontakt')}"
    res = fetch_page(search_url)
    if not res: return "", "", ""
    soup = BeautifulSoup(res.text, 'html.parser')
    website = ""
    for a in soup.select('a.result__a'):
        href = a.get('href', '')
        if 'uddg=' in href:
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(href).query)
            if 'uddg' in qs:
                website = qs['uddg'][0]
                break
    if not website: return "", "", ""

    emails, phone = set(), ""
    page = fetch_page(website)
    if page:
        text = page.text
        emails.update(EMAIL_RE.findall(text))
        soup = BeautifulSoup(text, 'html.parser')
        for a in soup.find_all('a', href=True):
            h = a['href'].lower()
            if 'impressum' in h or 'kontakt' in h:
                sub_page = fetch_page(urllib.parse.urljoin(website, a['href']))
                if sub_page:
                    emails.update(EMAIL_RE.findall(sub_page.text))
                    phone_match = re.search(r'(?:Tel|Telefon|Phone)[\s:]*([+0-9][0-9\s\-/]{7,})', sub_page.text, re.I)
                    if phone_match: phone = phone_match.group(1).strip()
                break
    
    clean_emails = [e for e in emails if not any(b in e.lower() for b in BAD_EMAILS)]
    return website, ", ".join(clean_emails[:2]), phone

# ============ محرك الزحف ============
def scrape_url(url, target_date="2027-04", deep_scrape=False):
    try:
        res = requests.get(url, impersonate="chrome110", timeout=30)
        soup = BeautifulSoup(res.text, 'html.parser')
        for s in soup(["script", "style"]): s.extract()
        text = soup.get_text(separator='\n', strip=True)[:40000]
    except Exception as e:
        return None, f"فشل الزحف: {e}"

    # 🔥 هنا أضفنا description لكي نستخرج وصف الوظيفة
    prompt = f"""استخرج الوظائف التي تبدأ في {target_date} من النص التالي. 
أرجع JSON نقي فقط يحتوي على: company, title, city, link, description (وصف مختصر للوظيفة والمهام).
مثال: [{{"company":"AWO","title":"Pflegefachmann","city":"Berlin","link":"","description":"..."}}]
النص: {text}"""
    
    jobs = None
    for model in MODELS:
        try:
            resp = client.models.generate_content(model=model, contents=prompt)
            out = resp.text.strip().replace("```json", "").replace("```", "").strip()
            a, b = out.find('['), out.rfind(']')
            if a != -1:
                jobs = json.loads(out[a:b+1])
                break
        except: continue
        
    if not jobs: return None, "فشل الذكاء الاصطناعي في استخراج العروض."

    if deep_scrape:
        for j in jobs:
            comp, city = j.get('company',''), j.get('city','')
            if comp:
                site, email, phone = find_company_info(comp, city)
                j['website'] = site
                j['email'] = email
                j['phone'] = phone
                time.sleep(1)

    return jobs, None

def chat_with_llm(job, history, user_msg):
    sys = f"أنت مساعد تقديمات ألمانية. سياق العرض: {job['company']} - {job['title']} في {job['city']}. الوصف: {job['description']}. الإيميل: {job['email']}. المستخدم: 20 سنة، B2، يريد سكناً."
    contents = [{"role": "user" if m['role']=='user' else "model", "parts": [{"text": m['content']}]} for m in history]
    contents.append({"role": "user", "parts": [{"text": user_msg}]})
    for model_name in MODELS:
        try:
            res = client.models.generate_content(model=model_name, contents=contents, config={"system_instruction": sys})
            return res.text
        except: pass 
    return "عذراً، حدث خطأ."

# ============ واجهة المستخدم ============
st.set_page_config(page_title="Job Engine", layout="wide", page_icon="💼")
init_db()

with st.sidebar:
    st.title("💼 Job Engine")
    
    st.subheader("🕷️ محرك الزحف")
    url_input = st.text_input("رابط الصفحة")
    date_input = st.text_input("تاريخ البدء", value="2027-04")
    deep_scrape = st.checkbox("بحث عميق (Enrichment)", value=True)
    
    if st.button("🚀 بدء الزحف"):
        if url_input:
            with st.spinner("جاري سحب العروض..."):
                jobs, err = scrape_url(url_input, date_input, deep_scrape)
                if err: st.error(err)
                elif jobs:
                    c = sqlite3.connect(DB)
                    for j in jobs:
                        c.execute("INSERT INTO jobs (company, title, city, link, description, email, website, phone) VALUES (?,?,?,?,?,?,?,?)", 
                                  (j.get('company',''), j.get('title',''), j.get('city',''), j.get('link',''), j.get('description',''), j.get('email',''), j.get('website',''), j.get('phone','')))
                    c.commit(); c.close()
                    st.success(f"✅ تم إضافة {len(jobs)} عرض!")
                    st.rerun()
        else: st.warning("أدخل رابطاً أولاً.")
            
    st.divider()
    st.metric("الإجمالي", len(get_jobs()))
    filt = st.selectbox("فلتر الحالة", ["الكل","replied","sent","drafted","new"])
    
    st.divider()
    st.subheader("📥 النسخ الاحتياطي (Excel)")
    df = pd.DataFrame(get_jobs())
    if not df.empty:
        towrite = io.BytesIO()
        df.to_excel(towrite, index=False, engine='openpyxl')
        towrite.seek(0)
        st.download_button(
            label="⬇️ تحميل ملف Excel",
            data=towrite,
            file_name="Jobs_Export.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            use_container_width=True
        )
        st.caption("💡 هذا الملف يحتوي على وصف الوظيفة، يمكنك رفعه لـ DeepSeek مباشرة.")
    else:
        st.info("لا توجد بيانات للتصدير.")

tab_jobs, tab_chat = st.tabs(["📋 العروض", "💬 المحادثة"])

with tab_jobs:
    jl = get_jobs(filt)
    if not jl: st.info("لا توجد عروض. استخدم الزاحف.")
    for j in jl:
        emoji = {"replied":"🔴","sent":"🟡","drafted":"🟠","new":"⚪"}.get(j['status'],"⚪")
        with st.expander(f"{emoji} {j['company']} — {j['title']} ({j['city']})"):
            st.write(f"**إيميل:** {j['email'] or '❌'} | **هاتف:** {j['phone'] or '❌'}")
            if j.get('chat_url'):
                st.success(f"🔗 **محادثة محفوظة:** [اضغط لفتحها]({j['chat_url']})")
            if st.button("💬 إدارة العرض", key=f"o{j['id']}"):
                st.session_state['active'] = j['id']
                st.rerun()

with tab_chat:
    aid = st.session_state.get('active')
    if not aid: st.info("اختر عرضاً من التبويب الأول.")
    else:
        job = next((x for x in get_jobs() if x['id']==aid), None)
        st.subheader(f"💬 {job['company']} — {job['title']}")
        
        prompt_text = f"""مرحباً، سأعطيك تفاصيل عرض عمل وأريدك أن تتصرف كخبير توظيف ألماني.
--- السياق ---
الشركة: {job['company']}
الوظيفة: {job['title']}
المدينة: {job['city']}
رابط العرض: {job['link']}
الموقع الرسمي: {job['website'] or 'غير متوفر'}
الإيميل: {job['email'] or 'غير متوفر'}
الهاتف: {job['phone'] or 'غير متوفر'}
وصف الوظيفة: {job['description'] or 'غير متوفر'}
--- معلوماتي ---
عمري 20 سنة، لغتي الألمانية B2، أبحث عن تدريب (Ausbildung) وأحتاج سكناً.
--- المطلوب ---
الرجاء كتابة Anschreiben مخصص، واقتراح بريد إلكتروني رسمي لإرساله."""
        
        encoded_prompt = urllib.parse.quote(prompt_text)
        
        st.write("### 🚀 أرسل هذا السياق إلى نموذجك المفضل:")
        col1, col2, col3 = st.columns(3)
        with col1:
            st.link_button("🤖 ChatGPT", f"https://chatgpt.com/?q={encoded_prompt}", use_container_width=True)
        with col2:
            st.link_button("🧠 Claude", f"https://claude.ai/new?q={encoded_prompt}", use_container_width=True)
        with col3:
            st.link_button("✨ Gemini", f"https://gemini.google.com/app", use_container_width=True)
            
        st.write("👇 **لـ DeepSeek أو غيره (انسخ النص):**")
        st.code(prompt_text, language="text")
        
        st.write("---")
        st.write("### 📥 حفظ رابط المحادثة:")
        new_url = st.text_input("الصق رابط المحادثة هنا للرجوع إليها لاحقاً:", value=job.get('chat_url', ''))
        if st.button("💾 حفظ الرابط"):
            update_job(aid, chat_url=new_url)
            st.success("✅ تم الحفظ!")
            st.rerun()

        st.write("---")
        st.write("### 💬 محادثة سريعة (داخل التطبيق):")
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
