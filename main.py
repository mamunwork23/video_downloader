from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel
import yt_dlp
import os
import re
import subprocess

app = FastAPI()

# মোবাইল ও পিসি অ্যাপ কানেকশনের জন্য CORS অন করা
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

DOWNLOAD_DIR = "downloads"
os.makedirs(DOWNLOAD_DIR, exist_ok=True)

# ১. অ্যালগরিদম চেঞ্জ হলেও যেন সমস্যা না হয় - অটোমেটিক yt-dlp আপগ্রেড
def auto_update_ytdlp():
    try:
        print("yt-dlp আপডেট চেক করা হচ্ছে...")
        subprocess.run(["python", "-m", "pip", "install", "--upgrade", "yt-dlp"], check=True)
        print("yt-dlp সফলভাবে আপ-টু-ডেট করা হয়েছে!")
    except Exception as e:
        print("অটো-আপডেট ব্যাকগ্রাউন্ডে নিশ্চিত করা যায়নি:", e)

# সার্ভার চালুর সাথে সাথে অটো আপডেট রান হবে
auto_update_ytdlp()

class VideoRequest(BaseModel):
    url: str
    lang: str = "bn"  # ডিফল্ট সাবটাইটেল ভাষা বাংলা

def sanitize_filename(filename):
    # ফাইলের নাম থেকে অবৈধ ক্যারেক্টার (যেমন \ / : * ? " < > |) সরিয়ে ফেলা
    return re.sub(r'[\\/*?:"<>|]', "", filename)

@app.get("/", response_class=HTMLResponse)
def read_index():
    if os.path.exists("index.html"):
        with open("index.html", "r", encoding="utf-8") as f:
            return f.read()
    return "<h1>index.html ফাইলটি পাওয়া যায়নি!</h1>"

@app.post("/download")
def download_video(request: VideoRequest):
    # ভিডিওর অরিজিনাল টাইটেল দিয়ে ফাইল নেম ফরম্যাট
    output_template = os.path.join(DOWNLOAD_DIR, '%(title)s.%(ext)s')
    
    ydl_opts = {
        'format': 'bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best',
        'outtmpl': output_template,
        'quiet': True,
        'no_warnings': True,
        # সাবটাইটেল সেটিংস
        'writesubtitles': True,             # আসল সাবটাইটেল
        'writeautomaticsub': True,          # অটো-জেনারেটেড সাবটাইটেল
        'subtitleslangs': [request.lang, 'en'], # টার্গেট ভাষা (বাংলা) এবং ইংরেজি
        'postprocessors': [{
            'key': 'FFmpegEmbedSubtitle',   # ভিডিওর ভেতরে সাবটাইটেল যুক্ত করা
        }],
    }
    
    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(request.url, download=True)
            original_filepath = ydl.prepare_filename(info)
            
            # নিশ্চিত করা যেন আউটপুট ফাইলটির নাম টাইটেল অনুযায়ী সঠিকভাবে আসে
            file_name = os.path.basename(original_filepath)
            clean_title = sanitize_filename(info.get('title', 'Video'))
            
            return {
                "success": True,
                "title": clean_title,
                "file_name": file_name
            }
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))

@app.get("/get-file/{file_name:path}")
def get_file(file_name: str):
    file_path = os.path.join(DOWNLOAD_DIR, file_name)
    if os.path.exists(file_path):
        return FileResponse(
            path=file_path, 
            filename=file_name, 
            media_type='video/mp4'
        )
    raise HTTPException(status_code=404, detail="File not found")