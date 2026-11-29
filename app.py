import re
import time
import json
import html
import streamlit as st
import streamlit.components.v1 as components
from youtube_transcript_api import YouTubeTranscriptApi
from google import genai
from google.genai import types

st.set_page_config(page_title="صانع الأسئلة", page_icon="📝")
st.title("📝 صانع أسئلة الامتحان من يوتيوب")

MODELS = ["gemini-3.5-flash", "gemini-2.5-flash", "gemini-2.0-flash"]
TYPES = {
    "fill": "املأ الفراغات الآتية بما يناسبها",
    "mcq": "اختر الإجابة الصحيحة",
    "tf": "ضع علامة (✓) أمام العبارة الصحيحة وعلامة (✗) أمام الخاطئة",
    "explain": "علّل ما يأتي",
    "enum": "عدّد ما يأتي",
    "define": "عرّف ما يأتي",
}
LETTERS = "أبجدهوزحطي"

ss = st.session_state
for k, v in {"exam": None, "regen_left": 3, "source": None, "history": [], "vid": None}.items():
    if k not in ss:
        ss[k] = v

def get_video_id(url):
    m = re.search(r"(?:v=|youtu\.be/|shorts/|embed/|live/)([A-Za-z0-9_-]{11})", url)
    return m.group(1) if m else None

def get_source(video_id):
    try:
        ytt = YouTubeTranscriptApi()
        tlist = ytt.list(video_id)
        try:
            t = tlist.find_transcript(["ar", "en"])
        except Exception:
            t = next(iter(tlist))
        return {"kind": "text", "data": " ".join(s.text for s in t.fetch())}
    except Exception:
        return {"kind": "video", "data": f"https://www.youtube.com/watch?v={video_id}"}

def build_prompt(selected, n_items, history):
    kinds = "\n".join(f'- "{k}": {TYPES[k]}' for k in selected)
    avoid = ""
    if history:
        avoid = "لا تكرر هذه الأسئلة السابقة:\n" + "\n".join("- " + h for h in history[-30:])
    return f"""أنت مدرّس خبير تكتب أسئلة امتحان باللغة العربية من محتوى هذا الفيديو.
اكتب سؤالاً رئيسياً واحداً لكل نوع من الأنواع التالية، وكل سؤال يحتوي على {n_items} فروع:
{kinds}
قواعد:
- في الفراغات ضع مكان الكلمة المحذوفة: ..........
- في الاختيار من متعدد ضع 4 خيارات لكل فرع.
- في التعداد اجعل كل فرع يطلب تعداد شيئين أو أكثر.
- اجعل الأسئلة متنوعة وتغطي الفيديو كله.
{avoid}
أعد النتيجة بصيغة JSON فقط بهذا الشكل:
{{"sections":[{{"type":"fill","items":[{{"q":"نص الفرع","options":[],"a":"الإجابة"}}]}}]}}"""

def call_gemini(source, prompt, status):
    client = genai.Client(api_key=st.secrets["GEMINI_API_KEY"])
    if source["kind"] == "text":
        contents = prompt + "\n\nنص الفيديو:\n" + source["data"]
        config = types.GenerateContentConfig(response_mime_type="application/json")
    else:
        contents = types.Content(parts=[
            types.Part(file_data=types.FileData(file_uri=source["data"])),
            types.Part(text=prompt),
        ])
        config = types.GenerateContentConfig(
            response_mime_type="application/json",
            media_resolution=types.MediaResolution.MEDIA_RESOLUTION_LOW,
        )
    for model in MODELS:
        for attempt in range(3):
            try:
                resp = client.models.generate_content(model=model, contents=contents, config=config)
                data = json.loads(resp.text)
                if data.get("sections"):
                    return data
            except Exception as e:
                msg = str(e)
                if "404" in msg or "400" in msg or "NOT_FOUND" in msg:
                    break
                status.write("الخدمة مشغولة، جاري إعادة المحاولة...")
                time.sleep(4 * (attempt + 1))
    return None

def generate(selected, n_items):
    status = st.empty()
    with st.spinner("جاري تجهيز الأسئلة... قد يستغرق ذلك دقيقة"):
        if ss.source is None:
            ss.source = get_source(ss.vid)
        exam = call_gemini(ss.source, build_prompt(selected, n_items, ss.history), status)
    status.empty()
    if exam:
        ss.exam = exam
        for sec in exam["sections"]:
            for it in sec.get("items", []):
                ss.history.append(str(it.get("q", ""))[:80])
        return True
    st.warning("الخدمة مشغولة حالياً، حاول مرة أخرى بعد دقائق 🙏")
    return False

def esc(x):
    if isinstance(x, list):
        x = "، ".join(str(i) for i in x)
    return html.escape(str(x))

def render_html(exam, title, marks, show_answers):
    body = []
    for i, sec in enumerate(exam["sections"], 1):
        t = sec.get("type")
        head = TYPES.get(t, "أجب عما يأتي")
        body.append(f'<div class="q"><div class="qh"><span>س{i}: {head}</span><span>({marks} درجات)</span></div>')
        for j, it in enumerate(sec.get("items", [])):
            num = f"{LETTERS[j % 10]})" if t == "enum" else f"{j + 1}."
            opts = it.get("options") or []
            opt_html = ""
            if opts:
                opt_html = '<div class="opts">' + "".join(
                    f"<span>{LETTERS[k % 10]}) {esc(o)}</span>" for k, o in enumerate(opts)) + "</div>"
            ans = f'<div class="ans">الجواب: {esc(it.get("a", ""))}</div>' if show_answers else ""
            body.append(f'<div class="it"><b>{num}</b> {esc(it.get("q", ""))}{opt_html}{ans}</div>')
        body.append("</div>")
    return f"""
<html dir="rtl"><head><meta charset="utf-8">
<script src="https://cdnjs.cloudflare.com/ajax/libs/html2canvas/1.4.1/html2canvas.min.js"></script>
<script src="https://cdnjs.cloudflare.com/ajax/libs/jspdf/2.5.1/jspdf.umd.min.js"></script>
<style>
body {{font-family: Tahoma, Arial; margin:0; background:#f0f2f6;}}
#tools {{display:flex; gap:8px; margin:8px;}}
#tools button {{flex:1; padding:10px; border:0; border-radius:8px; background:#ff4b4b; color:#fff; font-size:15px; cursor:pointer;}}
#paper {{background:#fff; color:#111; padding:28px; margin:8px; border-radius:6px;}}
.title {{text-align:center; font-size:22px; font-weight:bold; border-bottom:2px solid #333; padding-bottom:10px;}}
.info {{display:flex; justify-content:space-between; margin:14px 0 18px; font-size:15px;}}
.q {{margin-bottom:22px;}}
.qh {{display:flex; justify-content:space-between; font-weight:bold; font-size:17px; background:#f3f3f3; padding:8px 10px; border-radius:6px; margin-bottom:8px;}}
.it {{padding:6px 10px; line-height:1.9; font-size:15px;}}
.opts {{display:flex; flex-wrap:wrap; gap:6px 24px; padding-right:18px;}}
.ans {{color:#0a7d32; font-weight:bold; padding-right:18px;}}
</style></head><body>
<div id="tools"><button onclick="saveImg()">🖼️ حفظ صورة</button><button onclick="savePdf()">📄 حفظ PDF</button></div>
<div id="paper">
<div class="title">{esc(title) or "امتحان"}</div>
<div class="info"><span>الاسم: ........................</span><span>الصف: ..............</span></div>
{"".join(body)}
</div>
<script>
function shot() {{ return html2canvas(document.getElementById('paper'), {{scale:2, backgroundColor:'#ffffff'}}); }}
function saveImg() {{
  shot().then(c => {{ const a=document.createElement('a'); a.download='exam.png'; a.href=c.toDataURL('image/png'); a.click(); }});
}}
function savePdf() {{
  shot().then(c => {{
    const {{ jsPDF }} = window.jspdf; const pdf = new jsPDF('p','mm','a4');
    const w = 210, h = c.height * w / c.width, img = c.toDataURL('image/jpeg', 0.95);
    let left = h, pos = 0;
    pdf.addImage(img,'JPEG',0,pos,w,h); left -= 297;
    while (left > 0) {{ pos = left - h; pdf.addPage(); pdf.addImage(img,'JPEG',0,pos,w,h); left -= 297; }}
    pdf.save('exam.pdf');
  }});
}}
</script></body></html>"""

url = st.text_input("ضع رابط فيديو يوتيوب:")
title = st.text_input("عنوان الامتحان (اختياري):", placeholder="مثال: امتحان الأحياء - الفصل الثاني")
selected = st.multiselect("أنواع الأسئلة:", list(TYPES), default=["fill", "mcq", "explain", "enum"],
                          format_func=lambda k: TYPES[k])
c1, c2 = st.columns(2)
n_items = c1.number_input("عدد الفروع لكل سؤال", 2, 10, 5)
marks = c2.number_input("درجة كل سؤال", 1, 100, 10)

if st.button("✨ استخراج الأسئلة", type="primary", use_container_width=True):
    vid = get_video_id(url)
    if not vid:
        st.warning("الرابط غير صحيح، تأكد من رابط الفيديو.")
    elif not selected:
        st.warning("اختر نوعاً واحداً من الأسئلة على الأقل.")
    else:
        ss.vid, ss.source, ss.history, ss.regen_left, ss.exam = vid, None, [], 3, None
        generate(selected, n_items)

if ss.exam:
    st.divider()
    a, b = st.columns(2)
    show = a.toggle("👁️ عرض الأجوبة")
    if b.button(f"🔄 تغيير الأسئلة ({ss.regen_left} متبقية)", disabled=ss.regen_left == 0,
                use_container_width=True):
        if generate(selected, n_items):
            ss.regen_left -= 1
            st.rerun()
    components.html(render_html(ss.exam, title, marks, show), height=1100, scrolling=True)
    