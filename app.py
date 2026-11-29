import re
import streamlit as st
from youtube_transcript_api import YouTubeTranscriptApi
from google import genai
from google.genai import types

st.set_page_config(page_title="أسئلة من يوتيوب", page_icon="📝")
st.title("📝 استخراج أسئلة امتحان من يوتيوب")

MODEL = "gemini-3.5-flash"

def get_video_id(url):
    m = re.search(r"(?:v=|youtu\.be/|shorts/|embed/)([A-Za-z0-9_-]{11})", url)
    return m.group(1) if m else None

def get_transcript(video_id):
    ytt = YouTubeTranscriptApi()
    tlist = ytt.list(video_id)
    try:
        t = tlist.find_transcript(["ar", "en"])
    except Exception:
        t = next(iter(tlist))
    return " ".join(s.text for s in t.fetch())

def build_prompt(count):
    return f"""اكتب {count} أسئلة امتحان اختيار من متعدد باللغة العربية عن محتوى هذا الفيديو.
لكل سؤال 4 خيارات (أ، ب، ج، د)، ثم اكتب الجواب الصحيح وشرحاً قصيراً."""

def make_questions(video_id, count):
    client = genai.Client(api_key=st.secrets["GEMINI_API_KEY"])
    prompt = build_prompt(count)
    try:
        text = get_transcript(video_id)
        contents = prompt + "\n\nنص الفيديو:\n" + text
        config = None
    except Exception:
        st.info("لم أستطع سحب الترجمة، سيشاهد Gemini الفيديو مباشرة...")
        video_url = f"https://www.youtube.com/watch?v={video_id}"
        contents = types.Content(parts=[
            types.Part(file_data=types.FileData(file_uri=video_url)),
            types.Part(text=prompt),
        ])
        config = types.GenerateContentConfig(
            media_resolution=types.MediaResolution.MEDIA_RESOLUTION_LOW
        )
    resp = client.models.generate_content(model=MODEL, contents=contents, config=config)
    return resp.text

url = st.text_input("ضع رابط فيديو يوتيوب:")
count = st.slider("عدد الأسئلة", 3, 20, 10)

if st.button("استخراج الأسئلة"):
    vid = get_video_id(url)
    if not vid:
        st.error("الرابط غير صحيح")
    else:
        try:
            with st.spinner("جاري تجهيز الأسئلة..."):
                result = make_questions(vid, count)
            st.markdown(result)
            st.download_button("تحميل الأسئلة", result, file_name="questions.txt")
        except Exception as e:
            st.error(f"حدث خطأ: {e}")