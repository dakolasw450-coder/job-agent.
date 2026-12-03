import os, sqlite3, urllib.parse, time, re, io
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

def fetch_page(url, timeout=15):
    try:
        return requests.get(url, impersonate="chrome110", timeout=timeout, allow_redirects=True)
    except Exception: 
        return None

# ============ الزحف الصافي (بدون API) ============
def scrape_pure(url, deep_scrape=False):
    res = fetch_page(url, timeout=30)
    if not res: return None, "فشل الاتصال بالموقع."
    
    soup = BeautifulSoup(res.text, 'html.parser')
    for s in soup(["script", "style"]): s.extract()
    
    jobs = []
    seen_links = set()
    all_links_found = []

    # استراتيجية 1: البحث عن العناوين (H2, H3) وسحب الرابط بداخلها
    for h in soup.find_all(['h2', 'h3', 'h4']):
        a = h.find('a', href=True)
        if a:
            href = urllib.parse.urljoin(url, a['href'])
            title = h.get_text(strip=True)
            if len(title) > 5 and href not in seen_links and not any(x in href.lower() for x in ['mailto', 'tel', 'javascript']):
                seen_links.add(href)
                jobs.append({
                    "company": "غير محدد", "title": title, "city": "غير محدد", "link": href,
                    "description": "", "full_text": "", "website": "", "email": "", "phone": "", "contact_source": "", "map_url": ""
                })

    # استراتيجية 2: إذا فشلت الأولى، نبحث عن أي عنصر يحتوي على كلاس يدل على وظيفة
    if not jobs:
        for div in soup.find_all(class_=re.compile(r'job|stelle|ausbildung|card|teaser', re.I)):
            a = div.find('a', href=True)
            if a:
                href = urllib.parse.urljoin(url, a['href'])
                title = div.get_text(separator=' ', strip=True)[:100]
                if len(title) > 10 and href not in seen_links and not any(x in href.lower() for x in ['mailto', 'tel', 'javascript']):
                    seen_links.add(href)
                    jobs.append({
                        "company": "غير محدد", "title": title, "city": "غير محدد", "link": href,
                        "description": "", "full_text": "", "website": "", "email": "", "phone": "", "contact_source": "", "map_url": ""
                    })

    # إذا لم نجد شيئاً، نجمع كل الروابط لنعرضها للمستخدم
    if not jobs:
        for a in soup.find_all('a', href=True):
            href = urllib.parse.urljoin(url, a['href'])
            title = a.get_text(strip=True)
            if len(title) > 10 and not any(x in href.lower() for x in ['mailto', 'tel', 'javascript', 'facebook', 'instagram', 'linkedin']):
                all_links_found.append(f"{title} -> {href}")
        
        debug_msg = "لم يتم العثور على وظائف بالطرق التقليدية. إليك كل الروابط الموجودة في الصفحة لتختار منها:\n\n"
        debug_msg += "\n".join(all_links_found[:20])
        return None, debug_msg

    # جلب تفاصيل أول 15 وظيفة فقط لتجنب إغلاق التطبيق
    if deep_scrape:
        for j in jobs[:15]: 
            job_res = fetch_page(j['link'])
            if job_res:
                job_soup = BeautifulSoup(job_res.text, 'html.parser')
                for s in job_soup(["script", "style"]): s.extract()
                text = job_soup.get_text(separator='\n', strip=True)
                j['full_text'] = text[:5000]
                j['description'] = text[:1000]
                time.sleep(0.5)

    return jobs, None

# ============ واجهة المستخدم ============
st.set_page_config(page_title="Job Engine", layout="wide", page_icon="💼")
init_db()

with st.sidebar:
    st.title("🏭 مصنع البيانات")
    
    st.subheader("🕷️ جلب العروض")
    url_input = st.text_input("رابط الصفحة", value="https://www.azubi.de/beruf/ausbildung-pflegefachfrau/ausbildungsplaetze")
    deep_scrape = st.checkbox("جلب وصف الوظيفة (أول 15 وظيفة)", value=True)
    
    if st.button("🚀 بدء الزحف"):
        if url_input:
            with st.spinner("جاري تحليل الصفحة..."):
                jobs, err = scrape_pure(url_input, deep_scrape)
                if err: 
                    st.error("حدث خطأ!")
                    st.info(err)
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
        with st.expander(f"{j['title']}"):
            st.write(f"**رابط الوظيفة:** [اضغط هنا]({j['link']})")
            
            prompt_text = f"""مرحباً، سأعطيك تفاصيل عرض عمل سحبتها من الموقع.
--- السياق ---
الوظيفة: {j['title']}
الرابط: {j['link']}
وصف الوظيفة: 
{j['description'] or 'غير متوفر'}

--- المطلوب ---
اعتماداً على النص أعلاه، اكتب Anschreiben مخصص."""
            
            encoded = urllib.parse.quote(prompt_text)
            st.link_button("🤖 فتح ChatGPT (مع السياق)", f"https://chatgpt.com/?q={encoded}", use_container_width=True)
            
            new_url = st.text_input("رابط المحادثة:", value=j.get('chat_url', ''), key=f"url_{j['id']}")
            if st.button("💾 حفظ", key=f"save_{j['id']}"):
                update_job(j['id'], chat_url=new_url)
                st.rerun()
