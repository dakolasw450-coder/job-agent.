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

# ============ الزحف المخصص (بدون API) ============
def scrape_pure(url, target_date, deep_scrape=False):
    res = fetch_page(url, timeout=30)
    if not res: return None, "فشل الاتصال بالموقع."
    
    soup = BeautifulSoup(res.text, 'html.parser')
    for s in soup(["script", "style"]): s.extract()
    
    jobs = []
    seen_links = set()

    # البحث عن بطاقات الوظائف في موقع Azubi
    # نبحث عن أي رابط يحتوي على كلمة ausbildungsplatz
    for a in soup.find_all('a', href=True):
        href = urllib.parse.urljoin(url, a['href'])
        
        if '/ausbildungsplatz/' in href and href not in seen_links:
            seen_links.add(href)
            
            # محاولة استخراج العنوان والشركة والمدينة من العنصر الأب
            parent = a.find_parent(['article', 'div'], class_=re.compile(r'card|teaser|job|result', re.I))
            if not parent:
                parent = a.parent
                
            text = parent.get_text(separator='|', strip=True) if parent else a.get_text(strip=True)
            
            # إذا كان النص قصيراً جداً، نتجاهله (قد يكون رابطاً وهمياً)
            if len(text) < 10: continue

            # استخراج أولي (بدون ذكاء اصطناعي)
            title = a.get_text(strip=True)
            if not title or len(title) < 5:
                title = "وظيفة بدون عنوان"
                
            # محاولة يائسة لإيجاد المدينة (البحث عن كلمات تدل على المدينة)
            city = "غير محدد"
            city_match = re.search(r'([A-ZÄÖÜ][a-zäöüß]+(?:\s[a-zäöüß]+)?)', text)
            if city_match: city = city_match.group(1)

            jobs.append({
                "company": "شركة غير محددة",
                "title": title,
                "city": city,
                "link": href,
                "target_date": target_date,
                "description": text[:1000],
                "full_text": text,
                "website": "", "email": "", "phone": "", "contact_source": "", "map_url": ""
            })

    if not jobs:
        return None, "لم يتم العثور على وظائف. جرب رابطاً آخر."

    # جلب تفاصيل أول 10 وظائف فقط
    if deep_scrape:
        for j in jobs[:10]: 
            job_res = fetch_page(j['link'])
            if job_res:
                job_soup = BeautifulSoup(job_res.text, 'html.parser')
                for s in job_soup(["script", "style"]): s.extract()
                # البحث عن الشركة
                company_tag = job_soup.find(class_=re.compile(r'company|firma', re.I))
                if company_tag: j['company'] = company_tag.get_text(strip=True)
                
                # البحث عن المدينة
                city_tag = job_soup.find(class_=re.compile(r'city|ort|location', re.I))
                if city_tag: j['city'] = city_tag.get_text(strip=True)
                
                text = job_soup.get_text(separator='\n', strip=True)
                j['full_text'] = text[:5000]
                j['description'] = text[:1500]
                time.sleep(0.5)

    return jobs, None

# ============ واجهة المستخدم ============
st.set_page_config(page_title="Job Engine", layout="wide", page_icon="💼")
init_db()

with st.sidebar:
    st.title("🏭 مصنع البيانات")
    
    st.subheader("🕷️ جلب العروض (بدون API)")
    url_input = st.text_input("رابط الصفحة", value="https://www.azubi.de/beruf/ausbildung-pflegefachfrau/ausbildungsplaetze")
    
    # تمت إعادة خانة التاريخ
    target_date_input = st.text_input("تاريخ البدء (للفلترة)", value="2027-04")
    
    deep_scrape = st.checkbox("جلب التفاصيل (أول 10 وظائف)", value=True)
    
    if st.button("🚀 بدء الزحف"):
        if url_input:
            with st.spinner("جاري الزحف وقراءة الروابط..."):
                jobs, err = scrape_pure(url_input, target_date_input, deep_scrape)
                if err: 
                    st.error(err)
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
            
            # الدستور (Prompt)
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
