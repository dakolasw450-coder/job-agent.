import os, sqlite3, urllib.parse, json, time, re, io
import streamlit as st
import pandas as pd
from google import genai
from curl_cffi import requests
from bs4 import BeautifulSoup

DB = "jobs.db"
GEMINI_KEY = os.environ.get("GEMINI_API_KEY", "")
client = genai.Client(api_key=GEMINI_KEY)
MODEL = "gemini-2.0-flash"

def init_db():
    c = sqlite3.connect(DB)
    c.executescript("""
    CREATE TABLE IF NOT EXISTS jobs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        company TEXT, title TEXT, city TEXT, link TEXT,
        description TEXT, full_text TEXT, 
        email TEXT, website TEXT, phone TEXT, contact_source TEXT, map_url TEXT,
        status TEXT DEFAULT 'new', chat_url TEXT DEFAULT ''
    );
    """)
    c.commit(); c.close()

def get_jobs():
    c = sqlite3.connect(DB); c.row_factory = sqlite3.Row
    rows = c.execute("SELECT * FROM jobs ORDER BY id DESC").fetchall(); c.close()
    return [dict(r) for r in rows]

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
    if not res: return "", "", "", "لم يتم العثور على الموقع", ""
    
    soup = BeautifulSoup(res.text, 'html.parser')
    website = ""
    for a in soup.select('a.result__a'):
        href = a.get('href', '')
        if 'uddg=' in href:
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(href).query)
            if 'uddg' in qs:
                website = qs['uddg'][0]
                break
                
    if not website: return "", "", "", "لم يتم العثور على الموقع", ""

    emails, phone, source = set(), "", "الموقع الرسمي"
    
    # رابط المابس (للتأكيد)
    map_url = f"https://www.google.com/maps/search/?api=1&query={urllib.parse.quote_plus(company + ' ' + city)}"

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
                    source = "صفحة Impressum/Kontakt الرسمية"
                break
    
    clean_emails = [e for e in emails if not any(b in e.lower() for b in BAD_EMAILS)]
    if not clean_emails: source = "لم يتم العثور على إيميل"
    
    return website, ", ".join(clean_emails[:2]), phone, source, map_url

# ============ الزحف ============
def scrape_url(url, target_date="2027-04", deep_scrape=False):
    try:
        res = requests.get(url, impersonate="chrome110", timeout=30)
        soup = BeautifulSoup(res.text, 'html.parser')
        for s in soup(["script", "style"]): s.extract()
        text = soup.get_text(separator='\n', strip=True)[:40000]
    except Exception as e:
        return None, f"فشل الزحف: {e}"

    prompt = f"""استخرج الوظائف التي تبدأ في {target_date} من النص التالي. 
أرجع JSON نقي فقط يحتوي على: company, title, city, link, description (وصف مختصر للوظيفة).
النص: {text}"""
    
    try:
        resp = client.models.generate_content(model=MODEL, contents=prompt)
        out = resp.text.strip().replace("```json", "").replace("```", "").strip()
        a, b = out.find('['), out.rfind(']')
        jobs = json.loads(out[a:b+1]) if a != -1 else []
    except Exception as e:
        return None, f"فشل استخراج البيانات: {e}"

    if deep_scrape:
        for j in jobs:
            comp, city = j.get('company',''), j.get('city','')
            if comp:
                site, email, phone, source, map_url = find_company_info(comp, city)
                j['website'] = site
                j['email'] = email
                j['phone'] = phone
                j['contact_source'] = source
                j['map_url'] = map_url
                # نضع النص الأصلي كاملاً للتوثيق
                j['full_text'] = text[:10000] 
                time.sleep(1)

    return jobs, None

# ============ واجهة المستخدم ============
st.set_page_config(page_title="Job Engine", layout="wide", page_icon="💼")
init_db()

with st.sidebar:
    st.title("🏭 مصنع البيانات")
    
    st.subheader("🕷️ جلب العروض")
    url_input = st.text_input("رابط الصفحة")
    date_input = st.text_input("تاريخ البدء", value="2027-04")
    deep_scrape = st.checkbox("بحث عميق (إيميل، هاتف، مصدر)", value=True)
    
    if st.button("🚀 بدء الزحف"):
        if url_input:
            with st.spinner("جاري سحب العروض والتأكد من المصادر..."):
                jobs, err = scrape_url(url_input, date_input, deep_scrape)
                if err: st.error(err)
                elif jobs:
                    c = sqlite3.connect(DB)
                    for j in jobs:
                        c.execute("INSERT INTO jobs (company, title, city, link, description, full_text, email, website, phone, contact_source, map_url) VALUES (?,?,?,?,?,?,?,?,?,?,?)", 
                                  (j.get('company',''), j.get('title',''), j.get('city',''), j.get('link',''), j.get('description',''), j.get('full_text',''), j.get('email',''), j.get('website',''), j.get('phone',''), j.get('contact_source',''), j.get('map_url','')))
                    c.commit(); c.close()
                    st.success(f"✅ تم إضافة {len(jobs)} عرض!")
                    st.rerun()
        else: st.warning("أدخل رابطاً أولاً.")
            
    st.divider()
    st.metric("إجمالي العروض", len(get_jobs()))
    
    # تصدير الإكسل
    st.divider()
    st.subheader("📥 تحميل الإكسل")
    df = pd.DataFrame(get_jobs())
    if not df.empty:
        towrite = io.BytesIO()
        df.to_excel(towrite, index=False, engine='openpyxl')
        towrite.seek(0)
        st.download_button(
            label="⬇️ تحميل ملف Excel",
            data=towrite,
            file_name="Jobs_Data.xlsx",
            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            use_container_width=True
        )
        st.caption("💡 الملف يحتوي على مصدر المعلومة ورابط المابس.")
    else:
        st.info("لا توجد بيانات للتصدير.")

st.title("📋 سجل العروض")
jl = get_jobs()
if not jl:
    st.info("لا توجد عروض بعد. ابدأ الزحف من الشريط الجانبي.")
else:
    for j in jl:
        with st.expander(f"{j['company']} — {j['title']} ({j['city']})"):
            st.write(f"**إيميل:** {j['email'] or '❌'} | **هاتف:** {j['phone'] or '❌'}")
            st.write(f"**مصدر المعلومات:** {j['contact_source']}")
            if j['map_url']:
                st.markdown(f"🗺️ [تأكيد الموقع على Google Maps]({j['map_url']})")
            
            # بناء سياق يعتمد على النص المسحوب وليس الرابط
            prompt_text = f"""مرحباً، سأعطيك تفاصيل عرض عمل (لقد سحب النص من الموقع بواسطة أداة).
--- السياق (مستخرج) ---
الشركة: {j['company']}
الوظيفة: {j['title']}
المدينة: {j['city']}
الموقع الرسمي: {j['website'] or 'غير متوفر'}
الإيميل: {j['email'] or 'غير متوفر'}
الهاتف: {j['phone'] or 'غير متوفر'}
مصدر المعلومة: {j['contact_source']}
رابط الخريطة: {j['map_url'] or 'غير متوفر'}
وصف الوظيفة: 
{j['description'] or 'غير متوفر'}

--- معلوماتي ---
عمري 20 سنة، لغتي B2، أبحث عن تدريب وأحتاج سكناً.

--- المطلوب ---
اعتماداً على النص أعلاه، اكتب Anschreiben مخصص، واقترح بريداً رسمياً.
(ملاحظة: لا تحاول فتح الروابط، النص جاهز أمامك)."""
            
            encoded = urllib.parse.quote(prompt_text)
            st.link_button("🤖 فتح ChatGPT (مع السياق الكامل)", f"https://chatgpt.com/?q={encoded}", use_container_width=True)
            
            new_url = st.text_input("رابط المحادثة لحفظها:", value=j.get('chat_url', ''), key=f"url_{j['id']}")
            if st.button("💾 حفظ الرابط", key=f"save_{j['id']}"):
                update_job(j['id'], chat_url=new_url)
                st.success("تم الحفظ!")
                st.rerun()
