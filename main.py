import re
import sys
import json
import os
import time
import socket
import requests

BRAND = "Nolovius Tiktok"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
HDR = {"User-Agent": UA, "Referer": "https://www.tiktok.com/"}

LOG_FP = os.path.join(os.getcwd(), "logs.txt")
_LOGS = []

def log(msg):
    line = f"[{time.strftime('%H:%M:%S')}] {msg}"
    print(line)
    _LOGS.append(line)

def flush_logs():
    try:
        with open(LOG_FP, "w", encoding="utf-8") as f:
            f.write(f"=== {BRAND} log ===\n")
            f.write("\n".join(_LOGS) + "\n")
    except Exception as e:
        print(f"[warn] couldnt write logs: {e}")

def has_net():
    try:
        socket.create_connection(("1.1.1.1", 53), timeout=3).close()
        return True
    except Exception:
        return False

def wait_net():
    if has_net():
        return
    log("no network, waiting for connection...")
    while not has_net():
        time.sleep(3)
    log("network back, resuming")

def sanitize(name):
    name = re.sub(r'[\\/:*?"<>|]+', "_", name).strip()
    name = re.sub(r'\s+', " ", name)
    return name[:120] if name else ""

def ask_type():
    print(f"=== {BRAND} ===")
    print("1 = pfp")
    print("2 = video")
    print("3 = photo")
    while True:
        c = input("type: ").strip()
        if c in ("1", "2", "3"):
            log(f"selected type={c}")
            return c
        print("1/2/3 only")

def ask_link():
    l = input("link: ").strip()
    log(f"link={l}")
    return l

def ask_path():
    p = input("path: ").strip()
    if not p:
        p = os.getcwd()
    os.makedirs(p, exist_ok=True)
    log(f"path={p}")
    return p

def fetch_html(url):
    wait_net()
    log("fetching page...")
    s = requests.Session()
    s.headers.update(HDR)
    r = s.get(url, timeout=30, allow_redirects=True)
    r.raise_for_status()
    log(f"page ok -> {r.url}")
    return r.text, r.url, s

def extract_json(html):
    m = re.search(r'<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__"[^>]*>(.*?)</script>', html, re.S)
    if not m:
        m = re.search(r'<script id="SIGI_STATE"[^>]*>(.*?)</script>', html, re.S)
    if not m:
        log("no json blob found")
        return None
    try:
        log("json blob extracted")
        return json.loads(m.group(1))
    except Exception as e:
        log(f"json parse fail: {e}")
        return None

def deep_find(obj, keys, path=""):
    out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in keys and isinstance(v, str) and v.startswith("http"):
                out.append((path + "." + k, v))
            out += deep_find(v, keys, path + "." + k)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            out += deep_find(v, keys, f"{path}[{i}]")
    return out

def pick_clean(urls):
    for u in urls:
        if "aweme/v1/play" in u and "watermark" not in u.lower():
            return u
    for u in urls:
        if "watermark" not in u.lower() and "logo" not in u.lower():
            return u
    return urls[0] if urls else None

def get_title(data):
    if not data:
        return ""
    hits = deep_find(data, {"desc", "title", "text"})
    for p, v in hits:
        if isinstance(v, str) and len(v.strip()) > 0:
            return sanitize(v.strip())
    return ""

def next_index(dest, base):
    n = 1
    while True:
        if not os.path.exists(os.path.join(dest, f"{base}_{n}.mp4")) and \
           not os.path.exists(os.path.join(dest, f"{base}_{n}.jpg")):
            return n
        n += 1

def unique_name(dest, base, ext):
    fp = os.path.join(dest, base + ext)
    if not os.path.exists(fp):
        return base + ext
    n = 2
    while os.path.exists(os.path.join(dest, f"{base}_{n}{ext}")):
        n += 1
    return f"{base}_{n}{ext}"

def dl(url, dest, name, session):
    wait_net()
    fp = os.path.join(dest, name)
    log(f"downloading -> {fp}")
    with session.get(url, headers=HDR, stream=True, timeout=60) as r:
        r.raise_for_status()
        total = 0
        with open(fp, "wb") as f:
            for ch in r.iter_content(8192):
                if ch:
                    f.write(ch)
                    total += len(ch)
    log(f"saved {fp} ({total} bytes)")
    return fp

def do_video(link, dest):
    html, final, s = fetch_html(link)
    data = extract_json(html)
    urls = []
    if data:
        urls = [u for _, u in deep_find(data, {"playAddr", "downloadAddr", "playAddrNoWaterMark", "playUrl"})]
    if not urls:
        log("falling back to regex mp4 scan")
        urls = re.findall(r'https?://[^"\']+?\.mp4[^"\']*', html)
    clean = pick_clean(urls)
    if not clean:
        log("no video url found")
        return
    title = get_title(data)
    if title:
        fname = unique_name(dest, title, ".mp4")
    else:
        n = next_index(dest, "tiktok_video")
        fname = f"tiktok_video_{n}.mp4"
    log(f"filename decided: {fname}")
    dl(clean, dest, fname, s)

def do_pfp(link, dest):
    html, final, s = fetch_html(link)
    data = extract_json(html)
    urls = []
    if data:
        urls = [u for _, u in deep_find(data, {"avatarLarger", "avatarMedium", "avatarThumb"})]
    if not urls:
        log("falling back to regex img scan")
        urls = re.findall(r'https?://[^"\']+?\.(?:jpg|jpeg|png|webp)[^"\']*', html)
    if not urls:
        log("no pfp url found")
        return
    clean = urls[0]
    uname = re.search(r'@([^/?]+)', final)
    if uname:
        fname = unique_name(dest, sanitize(uname.group(1)), ".jpg")
    else:
        n = next_index(dest, "tiktok_pfp")
        fname = f"tiktok_pfp_{n}.jpg"
    log(f"filename decided: {fname}")
    dl(clean, dest, fname, s)

def do_photo(link, dest):
    html, final, s = fetch_html(link)
    data = extract_json(html)
    urls = []
    if data:
        urls = [u for _, u in deep_find(data, {"imagePost", "displayImage", "urlList"})]
    if not urls:
        log("falling back to regex img scan")
        urls = re.findall(r'https?://[^"\']+?\.(?:jpg|jpeg|png|webp)[^"\']*', html)
    uniq = list(dict.fromkeys(urls))
    if not uniq:
        log("no photo urls found")
        return
    title = get_title(data)
    for i, u in enumerate(uniq, start=1):
        if title:
            fname = unique_name(dest, f"{title}_{i}", ".jpg")
        else:
            n = next_index(dest, "tiktok_photo")
            fname = f"tiktok_photo_{n}.jpg"
        log(f"filename decided: {fname}")
        dl(u, dest, fname, s)

def main():
    try:
        t = ask_type()
        l = ask_link()
        p = ask_path()
        if t == "1":
            do_pfp(l, p)
        elif t == "2":
            do_video(l, p)
        else:
            do_photo(l, p)
    except Exception as e:
        log(f"ERROR: {e}")
    finally:
        flush_logs()
        log(f"log written -> {LOG_FP}")

if __name__ == "__main__":
    main()
