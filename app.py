import os, sqlite3, urllib.parse, time, re, io, json
import streamlit as st
import pandas as pd
from curl_cffi import requests
from bs4 import BeautifulSoup

DB = "jobs.db"

def init_db():
    c = sqlite3.connect(DB)
    c.executescript("""
    CREATE TABLE IF NOT EXISTS jobs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        company TEXT, title TEXT, city TEXT, link TEXT,
        target_date TEXT, description TEXT, full_text TEXT, 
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

def fetch_page(url, timeout=15):
    try:
        return requests.get(url, impersonate="chrome110", timeout=timeout, allow_redirects=True)
    except Exception: 
        return None

# ============ الزحف الجذري (بدون API) ============
def scrape_pure(url, target_date, deep_scrape=False):
    res = fetch_page(url, timeout=30)
    if not res: return None, "فشل الاتصال بالموقع."
    
    soup = BeautifulSoup(res.text, 'html.parser')
    jobs = []

    # 1. محاولة سحب البيانات المخفية (Next.js / JSON-LD)
    next_data = soup.find('script', id='__NEXT_DATA__')
    if next_data:
        try:
            data = json.loads(next_data.string)
            # البحث في البيانات عن مصفوفة الوظائف
            json_str = json.dumps(data)
            # البحث عن أي كائن يحتوي على 'title' و 'company'
            matches = re.findall(r'\{[^{}]*"title"[^{}]*\}', json_str)
            for m in matches:
                try:
                    item = json.loads(m)
                    if 'title' in item and ('company' in item or 'employer' in item):
                        jobs.append({
                            "company": item.get('company', item.get('employer', 'غير محدد')),
                            "title": item.get('title', 'بدون عنوان'),
                            "city": item.get('city', 'غير محدد'),
                            "link": urllib.parse.urljoin(url, item.get('url', item.get('link', ''))),
                            "target_date": target_date,
                            "description": item.get('description', ''),
                            "full_text": json.dumps(item, ensure_ascii=False),
                            "website": "", "email": "", "phone": "", "contact_source": "", "map_url": ""
                        })
                except: pass
        except: pass

    # 2. إذا لم نجد JSON، نبحث عن روابط الوظائف بعنف
    if not jobs:
        for a in soup.find_all('a', href=True):
            href = urllib.parse.urljoin(url, a['href'])
            if '/ausbildungsplatz/' in href or 'beruf/' in href:
                title = a.get_text(strip=True)
                if len(title) > 5:
                    jobs.append({
                        "company": "غير محدد", "title": title, "city": "غير محدد", "link": href,
                        "target_date": target_date, "description": "", "full_text": "",
                        "website": "", "email": "", "phone": "", "contact_source": "", "map_url": ""
                    })

    # 3. إذا فشل كل شيء، نعرض الروابط للتوضيح (حتى لا تضيع جهودك)
    if not jobs:
        all_links = []
        for a in soup.find_all('a', href=True):
            href = urllib.parse.urljoin(url, a['href'])
            if href.startswith('http') and url in href:
                all_links.append(href)
        
        unique_links = list(set(all_links))[:15]
        debug_msg = "عذراً، لم أستطع قراءة تصميم الموقع. لكن إليك 15 رابطاً موجوداً فيه. انسخ أي رابط وأرسله لي، وسأعرف كيف أستخرجها فوراً:\n\n"
        debug_msg += "\n".join(unique_links)
        return None, debug_msg

    return jobs, None

# ============ واجهة المستخدم ============
st.set_page_config(page_title="Job Engine", layout="wide", page_icon="💼")
init_db()

with st.sidebar:
    st.title("🏭 مصنع البيانات")
    
    st.subheader("🕷️ جلب العروض")
    url_input = st.text_input("رابط الصفحة", value="https://www.azubi.de/beruf/ausbildung-pflegefachfrau/ausbildungsplaetze")
    target_date_input = st.text_input("تاريخ البدء", value="2027-04")
    deep_scrape = st.checkbox("جلب التفاصيل", value=False)
    
    if st.button("🚀 بدء الزحف"):
        if url_input:
            with st.spinner("جاري تحليل الصفحة..."):
                jobs, err = scrape_pure(url_input, target_date_input, deep_scrape)
                if err: 
                    st.error("حدث خطأ!")
                    st.info(err)
                elif jobs:
                    c = sqlite3.connect(DB)
                    for j in jobs:
                        c.execute("INSERT INTO jobs (company, title, city, link, target_date, description, full_text, email, website, phone, contact_source, map_url) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", 
                                  (j.get('company',''), j.get('title',''), j.get('city',''), j.get('link',''), j.get('target_date',''), j.get('description',''), j.get('full_text',''), j.get('email',''), j.get('website',''), j.get('phone',''), j.get('contact_source',''), j.get('map_url','')))
                    c.commit(); c.close()
                    st.success(f"✅ تم إضافة {len(jobs)} عرض!")
                    st.rerun()
        else: st.warning("أدخل رابطاً أولاً.")
            
    st.divider()
    st.metric("إجمالي العروض", len(get_jobs()))
    
    st.divider()
    st.subheader("📥 تحميل الإكسل")
    df = pd.DataFrame(get_jobs())
    if not df.empty:
        towrite = io.BytesIO()
        df.to_excel(towrite, index=False, engine='openpyxl')
        towrite.seek(0)
        st.download_button("⬇️ تحميل ملف Excel", data=towrite, file_name="Jobs_Data.xlsx", use_container_width=True)
    else:
        st.info("لا توجد بيانات للتصدير.")

st.title("📋 سجل العروض")
jl = get_jobs()
if not jl:
    st.info("لا توجد عروض بعد. ابدأ الزحف من الشريط الجانبي.")
else:
    for j in jl:
        with st.expander(f"{j['title']} - {j['city']}"):
            st.write(f"**الشركة:** {j['company']}")
            st.write(f"**تاريخ البدء:** {j['target_date']}")
            st.write(f"**رابط الوظيفة:** [اضغط هنا]({j['link']})")
            
            prompt_text = f"""مرحباً، سأعطيك تفاصيل عرض عمل سحبتها من الموقع.
--- السياق ---
الوظيفة: {j['title']}
الشركة: {j['company']}
المدينة: {j['city']}
تاريخ البدء المطلوب: {j['target_date']}
وصف الوظيفة: 
{j['description'] or 'غير متوفر'}

--- الدستور ---
أنا شاب عمري 20 سنة، لغتي الألمانية B2، أبحث عن تدريب (Ausbildung) وأحتاج إلى سكن (Wohnheim) إن أمكن.

--- المطلوب ---
اعتماداً على النص أعلاه، اكتب Anschreiben مخصص، واقترح إيميلاً رسمياً لإرساله."""
            
            encoded = urllib.parse.quote(prompt_text)
            st.link_button("🤖 فتح ChatGPT (مع السياق والدستور)", f"https://chatgpt.com/?q={encoded}", use_container_width=True)
            
            new_url = st.text_input("رابط المحادثة:", value=j.get('chat_url', ''), key=f"url_{j['id']}")
            if st.button("💾 حفظ", key=f"save_{j['id']}"):
                update_job(j['id'], chat_url=new_url)
                st.rerun()
