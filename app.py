import re
import time
import json
import html
import streamlit as st
import streamlit.components.v1 as components
from youtube_transcript_api import YouTubeTranscriptApi
from google import genai
from google.genai import types

st.set_page_config(page_title="صانع الأسئلة الوزارية", page_icon="📝")
st.title("📝 صانع الأسئلة الوزارية من يوتيوب")

MODELS = ["gemini-3.8-flash", "gemini-3.5-flash", "gemini-flash-latest"]
TYPES = {
    "fill": "املأ الفراغات الآتية بما يناسبها",
    "mcq": "اختر الإجابة الصحيحة",
    "tf": "ضع علامة (✓) أمام العبارة الصحيحة وعلامة (✗) أمام الخاطئة",
    "explain": "علّل ما يأتي",
    "enum": "عدّد ما يأتي",
    "define": "عرّف ما يأتي",
    "compare": "قارن بين ما يأتي",
    "happen": "ماذا يحدث في الحالات الآتية",
    "term": "اكتب المصطلح العلمي الدال على العبارات الآتية",
    "correct": "صحّح ما تحته خط في العبارات الآتية",
    "other": "أجب عمّا يأتي",
}
TWO_ITEMS = {"enum", "compare"}
LETTERS = "أبجدهوزحطي"

JSON_EXAMPLE = (
    '{"questions":[{"parts":['
    '{"type":"explain","items":[{"q":"نص النقطة","options":[],"a":"الإجابة","tag":""}]},'
    '{"type":"fill","items":[]}'
    ']}]}'
)

ss = st.session_state
for k, v in {"exam": None, "regen_left": 3, "source": None, "history": [], "vid": None,
             "last_error": "غير معروف"}.items():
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
        return {"kind": "video", "data": "https://www.youtube.com/watch?v=" + video_id}


def build_prompt(selected, n_items, history):
    kinds = "\n".join('- "' + k + '": ' + TYPES[k] for k in selected)
    avoid = ""
    if history:
        avoid = "لا تكرر هذه الأسئلة من المحاولات السابقة:\n" + "\n".join("- " + h for h in history[-40:])
    lines = [
        "أنت مدرّس عراقي خبير بالامتحانات الوزارية. اكتب امتحاناً وزارياً باللغة العربية من محتوى هذا الفيديو.",
        "",
        "شكل الامتحان:",
        "- 6 أسئلة بالضبط، والطالب يجيب عن 5 فقط.",
        "- كل سؤال يتكوّن من فرعين: (أ) و (ب)، وكل فرع من نوع مختلف.",
        '- فرع "enum" (عدّد) وفرع "compare" (قارن) يحتوي كل منهما على نقطتين فقط بالضبط.',
        "- بقية الأنواع كل فرع يحتوي على " + str(n_items) + " نقاط.",
        '- إذا ذكر المدرس أسئلة وزارية بصيغة غير موجودة في القائمة، ضعها في فرع من نوع "other" واكتب في حقل "q" السؤال بصيغته الوزارية كما هي.',
        "- استخدم هذه الأنواع ووزّعها على الأسئلة بشكل متوازن:",
        kinds,
        "",
        "قواعد مهمة جداً:",
        "1. ركّز بنسبة 90% على النقاط التي يذكر المدرس أنها وزارية أو مهمة أو تتكرر في الامتحانات.",
        "2. لا تكرر أي معلومة أو مفهوم في الامتحان كله أبداً: إذا جاءت نقطة في التعليل فلا تأتي في الفراغات أو التعريف أو غيرها.",
        "3. اجعل الامتحان شاملاً لكل أجزاء الفيديو.",
        '4. في حقل "tag": اكتب "وزاري" إذا قال المدرس إن النقطة وزارية، أو "مكرر وزاري" إذا قال إنها تكررت في الامتحانات، وإلا اتركه فارغاً. لا تخترع هذا أبداً.',
        "5. في الفراغات ضع مكان الكلمة المحذوفة: ..........",
        "6. في الاختيار من متعدد ضع 4 خيارات لكل نقطة.",
        avoid,
        "",
        "أعد النتيجة بصيغة JSON فقط بهذا الشكل:",
        JSON_EXAMPLE,
    ]
    return "\n".join(lines)


@st.cache_data(ttl=3600, show_spinner=False)
def available_models(api_key):
    try:
        client = genai.Client(api_key=api_key)
        names = []
        for m in client.models.list():
            name = m.name.replace("models/", "")
            actions = getattr(m, "supported_actions", None) or []
            if "flash" in name and "generateContent" in actions and "image" not in name \
                    and "tts" not in name and "live" not in name and "audio" not in name:
                names.append(name)
        names.sort(key=lambda n: ("lite" in n, "preview" in n or "exp" in n, n), reverse=False)
        names.sort(key=lambda n: re.findall(r"\d+\.\d+", n)[0] if re.findall(r"\d+\.\d+", n) else "0",
                   reverse=True)
        return names[:4]
    except Exception:
        return []


def call_gemini(source, prompt, status):
    api_key = st.secrets["GEMINI_API_KEY"]
    client = genai.Client(api_key=api_key)
    models = available_models(api_key) or MODELS
    errors = []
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
    for model in models:
        for attempt in range(3):
            try:
                resp = client.models.generate_content(model=model, contents=contents, config=config)
                data = json.loads(resp.text)
                if data.get("questions"):
                    data["questions"] = data["questions"][:6]
                    for qu in data["questions"]:
                        for part in qu.get("parts", []):
                            if part.get("type") in TWO_ITEMS:
                                part["items"] = part.get("items", [])[:2]
                    return data
            except Exception as e:
                msg = str(e)
                errors.append(model + ": " + msg[:150])
                ss.last_error = "\n\n".join(errors[-4:])
                if "404" in msg or "400" in msg or "NOT_FOUND" in msg:
                    break
                if "429" in msg or "RESOURCE_EXHAUSTED" in msg:
                    status.write("⚠️ انتهت حصة هذا النموذج، جاري التجربة بنموذج آخر...")
                    break
                status.write("الخدمة مشغولة، جاري إعادة المحاولة...")
                time.sleep(4 * (attempt + 1))
    return None


def generate(selected, n_items):
    status = st.empty()
    with st.spinner("جاري تجهيز الامتحان... قد يستغرق ذلك دقيقة أو دقيقتين"):
        if ss.source is None:
            ss.source = get_source(ss.vid)
        exam = call_gemini(ss.source, build_prompt(selected, n_items, ss.history), status)
    status.empty()
    if exam:
        ss.exam = exam
        for qu in exam["questions"]:
            for part in qu.get("parts", []):
                for it in part.get("items", []):
                    ss.history.append(str(it.get("q", ""))[:80])
        return True
    st.warning("الخدمة مشغولة حالياً، حاول مرة أخرى بعد دقائق 🙏\n\nالسبب: " + ss.last_error)
    return False


def esc(x):
    if isinstance(x, list):
        x = "، ".join(str(i) for i in x)
    return html.escape(str(x))


STYLE = """
body {font-family: Tahoma, Arial; margin:0; background:#f0f2f6;}
#tools {display:flex; gap:8px; margin:8px;}
#tools button {flex:1; padding:10px; border:0; border-radius:8px; background:#ff4b4b; color:#fff; font-size:15px; cursor:pointer;}
#paper {background:#fff; color:#111; padding:28px; margin:8px; border-radius:6px;}
.title {text-align:center; font-size:22px; font-weight:bold;}
.sub {text-align:center; font-size:15px; margin-top:6px; border-bottom:2px solid #333; padding-bottom:10px;}
.info {display:flex; justify-content:space-between; margin:14px 0 18px; font-size:15px;}
.q {margin-bottom:24px; border:1px solid #ddd; border-radius:8px; padding:10px;}
.qn {display:flex; justify-content:space-between; font-weight:bold; font-size:18px; color:#b00020; margin-bottom:6px;}
.qh {display:flex; justify-content:space-between; font-weight:bold; font-size:16px; background:#f3f3f3; padding:7px 10px; border-radius:6px; margin:8px 0 6px;}
.it {padding:5px 10px; line-height:1.9; font-size:15px;}
.opts {display:flex; flex-wrap:wrap; gap:6px 24px; padding-right:18px;}
.ans {color:#0a7d32; font-weight:bold; padding-right:18px;}
.tag {background:#b00020; color:#fff; font-size:12px; padding:1px 8px; border-radius:10px; margin-right:6px;}
"""

SCRIPT = """
function shot() { return html2canvas(document.getElementById('paper'), {scale:2, backgroundColor:'#ffffff'}); }
function saveImg() {
  shot().then(c => { const a=document.createElement('a'); a.download='exam.png'; a.href=c.toDataURL('image/png'); a.click(); });
}
function savePdf() {
  shot().then(c => {
    const { jsPDF } = window.jspdf; const pdf = new jsPDF('p','mm','a4');
    const w = 210, h = c.height * w / c.width, img = c.toDataURL('image/jpeg', 0.95);
    let left = h, pos = 0;
    pdf.addImage(img,'JPEG',0,pos,w,h); left -= 297;
    while (left > 0) { pos = left - h; pdf.addPage(); pdf.addImage(img,'JPEG',0,pos,w,h); left -= 297; }
    pdf.save('exam.pdf');
  });
}
"""


def render_html(exam, title, show_answers):
    body = []
    for i, qu in enumerate(exam["questions"], 1):
        parts = qu.get("parts", [])
        body.append('<div class="q"><div class="qn"><span>س' + str(i) + '</span><span>(20 درجة)</span></div>')
        part_marks = 20 // max(len(parts), 1)
        for p, part in enumerate(parts):
            t = part.get("type")
            head = TYPES.get(t, "أجب عما يأتي")
            body.append('<div class="qh"><span>' + LETTERS[p % 10] + ') ' + head + '</span><span>('
                        + str(part_marks) + ' درجات)</span></div>')
            for j, it in enumerate(part.get("items", [])):
                tag = str(it.get("tag", "")).strip()
                tag_html = '<span class="tag">' + esc(tag) + '</span>' if tag else ""
                opts = it.get("options") or []
                opt_html = ""
                if opts:
                    opt_html = '<div class="opts">' + "".join(
                        "<span>" + LETTERS[k % 10] + ") " + esc(o) + "</span>" for k, o in enumerate(opts)) + "</div>"
                ans = '<div class="ans">الجواب: ' + esc(it.get("a", "")) + '</div>' if show_answers else ""
                body.append('<div class="it"><b>' + str(j + 1) + '.</b> ' + esc(it.get("q", "")) + ' '
                            + tag_html + opt_html + ans + '</div>')
        body.append("</div>")
    return (
        '<html dir="rtl"><head><meta charset="utf-8">'
        '<script src="https://cdnjs.cloudflare.com/ajax/libs/html2canvas/1.4.1/html2canvas.min.js"></script>'
        '<script src="https://cdnjs.cloudflare.com/ajax/libs/jspdf/2.5.1/jspdf.umd.min.js"></script>'
        '<style>' + STYLE + '</style></head><body>'
        '<div id="tools"><button onclick="saveImg()">🖼️ حفظ صورة</button>'
        '<button onclick="savePdf()">📄 حفظ PDF</button></div>'
        '<div id="paper">'
        '<div class="title">' + (esc(title) or "امتحان") + '</div>'
        '<div class="sub">ملاحظة: أجب عن خمسة أسئلة فقط، ولكل سؤال (20) درجة — الدرجة الكلية (100)</div>'
        '<div class="info"><span>الاسم: ........................</span><span>الصف: ..............</span></div>'
        + "".join(body) +
        '</div><script>' + SCRIPT + '</script></body></html>'
    )


url = st.text_input("ضع رابط فيديو يوتيوب:")
title = st.text_input("عنوان الامتحان (اختياري):", placeholder="مثال: امتحان الأحياء - الفصل الثاني")
selected = st.multiselect("أنواع الأسئلة:", list(TYPES), default=list(TYPES),
                          format_func=lambda k: TYPES[k])
n_items = st.number_input("عدد النقاط في كل فرع", 2, 10, 5)
st.caption("الامتحان: 6 أسئلة، يجيب الطالب عن 5، كل سؤال 20 درجة، المجموع 100")

if st.button("✨ استخراج الأسئلة", type="primary", use_container_width=True):
    vid = get_video_id(url)
    if not vid:
        st.warning("الرابط غير صحيح، تأكد من رابط الفيديو.")
    elif len(selected) < 2:
        st.warning("اختر نوعين من الأسئلة على الأقل.")
    else:
        ss.vid, ss.source, ss.history, ss.regen_left, ss.exam = vid, None, [], 3, None
        generate(selected, n_items)

if ss.exam:
    st.divider()
    a, b = st.columns(2)
    show = a.toggle("👁️ عرض الأجوبة")
    if b.button("🔄 تغيير الأسئلة (" + str(ss.regen_left) + " متبقية)", disabled=ss.regen_left == 0,
                use_container_width=True):
        if generate(selected, n_items):
            ss.regen_left -= 1
            st.rerun()
    components.html(render_html(ss.exam, title, show), height=1400, scrolling=True)
