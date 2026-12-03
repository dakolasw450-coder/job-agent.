import os, sqlite3, urllib.parse, time, re, io, asyncio
import nest_asyncio
import streamlit as st
import pandas as pd
from playwright.async_api import async_playwright
from bs4 import BeautifulSoup

# ==========================================
# 🛠️ إعدادات هامة لتشغيل Playwright على Streamlit
# ==========================================
nest_asyncio.apply()

@st.cache_resource
def install_browser():
    os.system("playwright install chromium")

install_browser()
# ==========================================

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

# ============ محرك الزحف بمتصفح Playwright ============
async def scrape_with_browser(url, target_date):
    jobs = []
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()
        
        try:
            await page.goto(url, wait_until="networkidle", timeout=60000)
            await page.wait_for_timeout(2000) 
            
            # --- التعديل الجديد: التمرير لأسفل الصفحة لتحميل العناصر الديناميكية ---
            for _ in range(3):
                await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                await page.wait_for_timeout(1500)
            # ----------------------------------------------------------------------

            html = await page.content()
            soup = BeautifulSoup(html, 'html.parser')
            
            # شروط أوسع للبحث عن الروابط
            for a in soup.find_all('a', href=True):
                href = urllib.parse.urljoin(url, a['href'])
                
                # التحقق من وجود كلمات مفتاحية شائعة في رابط الوظيفة
                if any(keyword in href.lower() for keyword in ['/ausbildungsplatz/', '/job/', '/stelle', '/ausbildung/']):
                    title = a.get_text(strip=True)
                    if len(title) > 5:
                        parent = a.find_parent(['article', 'div'])
                        context = parent.get_text(separator=' | ', strip=True)[:300] if parent else title
                        
                        jobs.append({
                            "company": "غير محدد", 
                            "title": title, 
                            "city": "غير محدد", 
                            "link": href,
                            "target_date": target_date, 
                            "description": context, 
                            "full_text": context,
                            "website": "", "email": "", "phone": "", "contact_source": "", "map_url": ""
                        })
        except Exception as e:
            return None, f"خطأ في المتصفح: {e}"
        finally:
            await browser.close()
            
    return jobs, None

# ============ واجهة المستخدم ============
st.set_page_config(page_title="Job Engine", layout="wide", page_icon="💼")
init_db()

with st.sidebar:
    st.title("🏭 مصنع البيانات (متصفح حقيقي)")
    
    st.subheader("🕷️ جلب العروض")
    url_input = st.text_input("رابط الصفحة", value="https://www.azubi.de/beruf/ausbildung-pflegefachfrau/ausbildungsplaetze")
    target_date_input = st.text_input("تاريخ البدء", value="2027-04")
    
    if st.button("🚀 بدء الزحف"):
        if url_input:
            with st.spinner("جاري تشغيل المتصفح، التمرير، وقراءة الصفحة..."):
                jobs, err = asyncio.run(scrape_with_browser(url_input, target_date_input))
                
                if err: 
                    st.error(err)
                elif jobs:
                    c = sqlite3.connect(DB)
                    for j in jobs:
                        c.execute("INSERT INTO jobs (company, title, city, link, target_date, description, full_text, email, website, phone, contact_source, map_url) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", 
                                  (j.get('company',''), j.get('title',''), j.get('city',''), j.get('link',''), j.get('target_date',''), j.get('description',''), j.get('full_text',''), j.get('email',''), j.get('website',''), j.get('phone',''), j.get('contact_source',''), j.get('map_url','')))
                    c.commit(); c.close()
                    st.success(f"✅ تم إضافة {len(jobs)} عرض بنجاح!")
                    st.rerun()
                else:
                    st.warning("لم يتم العثور على وظائف. قد يكون المتصفح بحاجة لتحديث الكود.")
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
            st.write(f"**رابط الوظيفة:** [اضغط هنا]({j['link']})")
            st.write(f"**مقتطف من الوصف:** {j['description'][:200]}...")
            
            prompt_text = f"""مرحباً، سأعطيك تفاصيل عرض عمل سحبتها من الموقع.
--- السياق ---
الوظيفة: {j['title']}
الشركة: {j['company']}
المدينة: {j['city']}
تاريخ البدء: {j['target_date']}
وصف الوظيفة: 
{j['description'] or 'غير متوفر'}

--- الدستور ---
أنا شاب عمري 20 سنة، لغتي الألمانية B2، أبحث عن تدريب (Ausbildung) وأحتاج إلى سكن (Wohnheim) إن أمكن.

--- المطلوب ---
اعتماداً على النص أعلاه، اكتب Anschreiben مخصص، واقترح إيميلاً رسمياً لإرساله."""
            
            encoded = urllib.parse.quote(prompt_text)
            st.link_button("🤖 فتح ChatGPT (مع السياق)", f"https://chatgpt.com/?q={encoded}", use_container_width=True)
            
            new_url = st.text_input("رابط المحادثة:", value=j.get('chat_url', ''), key=f"url_{j['id']}")
            if st.button("💾 حفظ", key=f"save_{j['id']}"):
                update_job(j['id'], chat_url=new_url)
                st.rerun()
