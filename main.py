import os
import re
import sys
import subprocess
from fastapi import FastAPI, HTTPException, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel
import yt_dlp
import static_ffmpeg

# FFmpeg অটোমেটিক সেটআপ (ভিডিও ও অডিও কনভারশনের জন্য)
try:
    print("FFmpeg চেক করা হচ্ছে...")
    static_ffmpeg.add_paths()
    print("FFmpeg সফলভাবে যুক্ত করা হয়েছে!")
except Exception as e:
    print("FFmpeg লোড করতে সমস্যা হয়েছে:", e)

app = FastAPI(title="All-in-One Downloader Pro")

# CORS পলিসি সচল করা
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

DOWNLOAD_DIR = "downloads"
os.makedirs(DOWNLOAD_DIR, exist_ok=True)

# ১. অটোমেটিক yt-dlp আপগ্রেড ফাংশন
@app.on_event("startup")
async def startup_event():
    print("yt-dlp আপডেট চেক করা হচ্ছে...")
    try:
        subprocess.check_call([sys.executable, "-m", "pip", "install", "--upgrade", "yt-dlp"])
        print("yt-dlp সফলভাবে আপ-টু-ডেট করা হয়েছে!")
    except Exception as e:
        print("অটো-আপডেট ব্যাকগ্রাউন্ডে নিশ্চিত করা যায়নি:", e)

# রিকোয়েস্ট ডেটা মডেলসমূহ
class InfoRequest(BaseModel):
    url: str

class DownloadRequest(BaseModel):
    url: str
    download_type: str  # "video", "audio", "subtitle"
    format_id: str = None
    sub_lang: str = None

# ফ্রন্টএন্ডের যেকোনো সাবটাইটেল টেক্সটকে স্ট্যান্ডার্ড ল্যাঙ্গুয়েজ কোডে রূপান্তর করার হেল্পার
def clean_sub_lang(lang: str) -> str:
    if not lang:
        return "en"
    lang = lang.lower().strip()
    
    # বাংলা ভাষার সব ভ্যারিয়েশন হ্যান্ডেল করা
    if any(x in lang for x in ["bangla", "bengali", "bn", "বাংলা"]):
        return "bn"
    # ইংরেজি
    if any(x in lang for x in ["english", "en", "ইংরেজি"]):
        return "en"
    # আরবি
    if any(x in lang for x in ["arabic", "ar", "আরবি"]):
        return "ar"
    # হিন্দি
    if any(x in lang for x in ["hindi", "hi", "হিন্দি"]):
        return "hi"
    
    # ব্র্যাকেটের ভেতরের কোড বের করার চেষ্টা (যেমন: "English (en)" থেকে "en")
    match = re.search(r'\(([^)]+)\)', lang)
    if match:
        inner = match.group(1).strip()
        if len(inner) <= 3:
            return inner
            
    return lang[:3].strip()

# ফাইলের নাম থেকে নিষিদ্ধ ক্যারেক্টার পরিষ্কার করার উন্নত ফাংশন
def sanitize_filename(filename: str) -> str:
    if not filename:
        return "downloaded_file"
    
    # নিষিদ্ধ ক্যারেক্টারগুলোকে স্পেস দিয়ে পরিবর্তন করা হচ্ছে, যাতে আগের ও পরের সব লেখা বজায় থাকে
    clean = re.sub(r'[\\/*?:"<>|]', " ", filename)
    
    # অতিরিক্ত বা ডাবল স্পেস থাকলে তা একক স্পেসে রূপান্তর করা হচ্ছে
    clean = re.sub(r'\s+', " ", clean).strip()
    
    if not clean:
        return "downloaded_file"
        
    # উইন্ডোজ/লিনাক্স ফাইল সিস্টেমের লিমিট এড়াতে সর্বোচ্চ ১২০ ক্যারেক্টার রাখা হলো
    return clean[:120].strip()

# ফাইলের সাইজ ফরমেট করার ফাংশন
def format_size(bytes_size):
    if not bytes_size or bytes_size <= 0:
        return "Unknown Size"
    mb = bytes_size / (1024 * 1024)
    return f"{mb:.1f} MB"

# ডাউনলোড শেষে টেম্পোরারি ফাইল ডিলিট করার ব্যাকগ্রাউন্ড টাস্ক
def cleanup_file(filepath: str):
    try:
        if filepath and os.path.exists(filepath):
            os.remove(filepath)
            print(f"সার্ভার থেকে টেম্পোরারি ফাইল মুছে ফেলা হয়েছে: {filepath}")
    except Exception as e:
        print(f"ফাইল মুছতে সমস্যা হয়েছে: {e}")

# Bilibili, FB, Insta, YT সবার জন্য ডাইনামিক রিকোয়েস্ট অপশন জেনারেটর
def get_ydl_opts(url: str, request_type: str = "info") -> dict:
    is_bilibili = "bilibili" in url or "bilibili.tv" in url
    referer = "https://www.bilibili.tv/" if is_bilibili else "https://www.google.com/"
    
    opts = {
        'quiet': True,
        'no_warnings': True,
        'geo_bypass': True,
        'geo_bypass_country': 'ID',  # বিলিবিলি বা অন্যান্য রিজিওনাল ব্লক এড়াতে সাহায্য করবে
        'http_headers': {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Referer': referer,
            'Accept-Language': 'en-US,en;q=0.9',
        }
    }
    
    # Errno 22 এড়াতে সার্ভারে ফাইলটি সবসময় ইউনিক আইডি দিয়ে সেভ হবে (টাইটেল দিয়ে নয়)
    if request_type == "download":
        opts['outtmpl'] = os.path.join(DOWNLOAD_DIR, '%(id)s.%(ext)s')
        
    if os.path.exists("cookies.txt"):
        opts['cookiefile'] = 'cookies.txt'
        print("কুকিজ ফাইল লোড করা হয়েছে!")
        
    return opts

# হোম পেজ রাউট
@app.get("/", response_class=HTMLResponse)
def read_index():
    if os.path.exists("index.html"):
        with open("index.html", "r", encoding="utf-8") as f:
            return f.read()
    return "<h1>index.html ফাইলটি পাওয়া যায়নি!</h1>"

# ২. ভিডিওর ইনফরমেশন, সাইজ এবং সাবটাইটেল লিস্ট বের করার এন্ডপয়েন্ট
@app.post("/info")
def get_video_info(request: InfoRequest):
    ydl_opts = get_ydl_opts(request.url, "info")
    
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        try:
            info = ydl.extract_info(request.url, download=False)
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"ভিডিও বিশ্লেষণ করা যায়নি: {str(e)}")
        
        best_audio_size = 0
        for f in info.get('formats', []):
            if f.get('acodec') != 'none' and f.get('vcodec') == 'none':
                size = f.get('filesize') or f.get('filesize_approx') or 0
                if size > best_audio_size:
                    best_audio_size = size
        
        formats = []
        seen_resolutions = set()
        for f in info.get('formats', []):
            height = f.get('height')
            if height and f.get('vcodec') != 'none':
                resolution = f"{height}p"
                if resolution not in seen_resolutions:
                    seen_resolutions.add(resolution)
                    v_size = f.get('filesize') or f.get('filesize_approx') or 0
                    total_size = v_size + (best_audio_size if f.get('acodec') == 'none' else 0)
                    
                    formats.append({
                        'format_id': f.get('format_id'),
                        'resolution': resolution,
                        'height': height,
                        'size': format_size(total_size)
                    })
        
        formats = sorted(formats, key=lambda x: x['height'], reverse=True)
        
        subtitles = []
        for lang, sub_info in info.get('subtitles', {}).items():
            subtitles.append({'code': lang, 'name': f"{lang.upper()} (Manual)"})
        for lang, sub_info in info.get('automatic_captions', {}).items():
            if not any(s['code'] == lang for s in subtitles):
                subtitles.append({'code': lang, 'name': f"{lang.upper()} (Auto)"})
                
        return {
            "title": info.get('title', 'Video'),
            "thumbnail": info.get('thumbnail'),
            "duration": info.get('duration'),
            "formats": formats,
            "subtitles": subtitles,
            "audio_size": format_size(best_audio_size) if best_audio_size > 0 else "Unknown Size"
        }

# ৩. ডাউনলোড হ্যান্ডেল করার মূল এন্ডপয়েন্ট
@app.post("/download")
def download_media(request: DownloadRequest):
    ydl_opts = get_ydl_opts(request.url, "download")
    
    try:
        # ৩.১. ভিডিও ডাউনলোড
        if request.download_type == "video":
            format_str = f"{request.format_id}+bestaudio/best" if request.format_id else "bestvideo+bestaudio/best"
            ydl_opts['format'] = format_str
            ydl_opts['merge_output_format'] = 'mp4'
            
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(request.url, download=True)
                video_id = info.get('id')
                
                file_name = None
                for f in os.listdir(DOWNLOAD_DIR):
                    if f.startswith(video_id) and not f.endswith(('.vtt', '.srt', '.title')):
                        file_name = f
                        break
                if not file_name:
                    raise Exception("ডাউনলোড সম্পন্ন হলেও ফাইলটি সিস্টেমে পাওয়া যায়নি।")
                
        # ৩.২. অডিও (MP3) ডাউনলোড
        elif request.download_type == "audio":
            ydl_opts['format'] = 'bestaudio/best'
            ydl_opts['postprocessors'] = [{
                'key': 'FFmpegExtractAudio',
                'preferredcodec': 'mp3',
                'preferredquality': '192',
            }]
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(request.url, download=True)
                video_id = info.get('id')
                file_name = f"{video_id}.mp3"
                if not os.path.exists(os.path.join(DOWNLOAD_DIR, file_name)):
                    for f in os.listdir(DOWNLOAD_DIR):
                        if f.startswith(video_id) and f.endswith('.mp3'):
                            file_name = f
                            break
                
        # ৩.৩. সাবটাইটেল ডাউনলোড
        elif request.download_type == "subtitle":
            if not request.sub_lang:
                raise Exception("দয়া করে সাবটাইটেলের ভাষা সিলেক্ট করুন!")
            
            # ড্রপডাউন থেকে আসা ল্যাঙ্গুয়েজ টেক্সটকে স্ট্যান্ডার্ড কোডে রূপান্তর
            cleaned_lang = clean_sub_lang(request.sub_lang)
                
            ydl_opts.update({
                'skip_download': True,
                'writesubtitles': True,
                'writeautomaticsub': True,
                'subtitleslangs': [cleaned_lang],
            })
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(request.url, download=True)
                video_id = info.get('id')
                
                file_name = None
                for file in os.listdir(DOWNLOAD_DIR):
                    if file.startswith(video_id) and (file.endswith(".vtt") or file.endswith(".srt")):
                        file_name = file
                        break
                
                if not file_name:
                    raise Exception(f"দুঃখিত, এই ভিডিওর জন্য '{cleaned_lang}' সাবটাইটেলটি নামানো সম্ভব হয়নি।")
        
        else:
            raise HTTPException(status_code=400, detail="Invalid download type")

        # ৩.৪. সফল ডাউনলোড শেষে সাময়িকভাবে আসল টাইটেলটি একটি টেক্সট ফাইলে সেভ রাখা
        actual_title = info.get('title', 'Downloaded_File')
        title_file_path = os.path.join(DOWNLOAD_DIR, f"{video_id}.title")
        try:
            with open(title_file_path, "w", encoding="utf-8") as tf:
                tf.write(actual_title)
        except Exception as te:
            print("টাইটেল ব্যাকআপ রাখতে ব্যর্থ হয়েছে:", te)

        return {
            "success": True,
            "title": sanitize_filename(actual_title),
            "file_name": file_name
        }
        
    except Exception as e:
        print("ডাউনলোড এরর:", e)
        raise HTTPException(status_code=400, detail=str(e))

# ৪. ফাইলটি সুন্দর বাংলা বা আসল নামে ব্রাউজারে ফিরিয়ে দেওয়ার এন্ডপয়েন্ট
@app.get("/get-file/{file_name:path}")
def get_file(file_name: str, title: str = "download", background_tasks: BackgroundTasks = None):
    file_path = os.path.join(DOWNLOAD_DIR, file_name)
    if os.path.exists(file_path):
        ext = file_name.split('.')[-1]
        
        # ফাইলের নামের মূল অংশ (ভিডিও আইডি) বের করা
        video_id = file_name.split('.')[0]
        
        # সার্ভার থেকে সাময়িক .title ফাইলটি খুঁজে আসল নামটি উদ্ধার করা
        title_file_path = os.path.join(DOWNLOAD_DIR, f"{video_id}.title")
        original_title = None
        if os.path.exists(title_file_path):
            try:
                with open(title_file_path, "r", encoding="utf-8") as f:
                    original_title = f.read().strip()
            except Exception:
                pass
        
        # যদি কোনো কারণে .title ফাইলটি পাওয়া না যায়, তাহলে কুয়েরি প্যারামিটার বা আইডি ব্যবহার হবে
        if not original_title or original_title == "download":
            original_title = title if title != "download" else video_id
            
        # আসল সুন্দর টাইটেলটি স্যানিটাইজ করে ফাইলের নাম হিসেবে সেট করা হচ্ছে
        safe_title = sanitize_filename(original_title)
        safe_download_name = f"{safe_title}.{ext}"
        
        if background_tasks:
            background_tasks.add_task(cleanup_file, file_path)
            # ডাউনলোড শেষ হয়ে গেলে ব্যাকগ্রাউন্ডে সাময়িক .title ফাইলটিও মুছে দেওয়া হবে
            if os.path.exists(title_file_path):
                background_tasks.add_task(cleanup_file, title_file_path)
            
        return FileResponse(
            path=file_path, 
            filename=safe_download_name, 
            media_type='application/octet-stream'
        )
    raise HTTPException(status_code=404, detail="ফাইলটি সার্ভারে খুঁজে পাওয়া যায়নি!")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="127.0.0.1", port=8000, reload=True)