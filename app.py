import re
import time
import streamlit as st
from youtube_transcript_api import YouTubeTranscriptApi
from google import genai
from google.genai import types

st.set_page_config(page_title="أسئلة من يوتيوب", page_icon="📝")
st.title("📝 استخراج أسئلة امتحان من يوتيوب")

MODELS = ["gemini-3.5-flash", "gemini-2.5-flash", "gemini-2.0-flash"]

def get_video_id(url):
    m = re.search(r"(?:v=|youtu\.be/|shorts/|embed/|live/)([A-Za-z0-9_-]{11})", url)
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

def prepare_request(video_id, count):
    prompt = build_prompt(count)
    try:
        text = get_transcript(video_id)
        return prompt + "\n\nنص الفيديو:\n" + text, None
    except Exception:
        video_url = f"https://www.youtube.com/watch?v={video_id}"
        contents = types.Content(parts=[
            types.Part(file_data=types.FileData(file_uri=video_url)),
            types.Part(text=prompt),
        ])
        config = types.GenerateContentConfig(
            media_resolution=types.MediaResolution.MEDIA_RESOLUTION_LOW
        )
        return contents, config

def make_questions(video_id, count, status):
    client = genai.Client(api_key=st.secrets["GEMINI_API_KEY"])
    contents, config = prepare_request(video_id, count)
    for model in MODELS:
        for attempt in range(3):
            try:
                resp = client.models.generate_content(
                    model=model, contents=contents, config=config
                )
                if resp.text:
                    return resp.text
            except Exception as e:
                msg = str(e)
                if "404" in msg or "400" in msg or "NOT_FOUND" in msg:
                    break
                status.write("الخدمة مشغولة، جاري إعادة المحاولة...")
                time.sleep(4 * (attempt + 1))
    return None

url = st.text_input("ضع رابط فيديو يوتيوب:")
count = st.slider("عدد الأسئلة", 3, 20, 10)

if st.button("استخراج الأسئلة"):
    vid = get_video_id(url)
    if not vid:
        st.warning("الرابط غير صحيح، تأكد من رابط الفيديو.")
    else:
        status = st.empty()
        try:
            with st.spinner("جاري تجهيز الأسئلة... قد يستغرق ذلك دقيقة"):
                result = make_questions(vid, count, status)
            status.empty()
            if result:
                st.markdown(result)
                st.download_button("تحميل الأسئلة", result, file_name="questions.txt")
            else:
                st.warning("الخدمة مشغولة حالياً، حاول مرة أخرى بعد دقائق 🙏")
        except Exception:
            status.empty()
            st.warning("حدثت مشكلة مؤقتة، حاول مرة أخرى بعد قليل 🙏")