import tempfile
import time
import threading
#!/usr/bin/env python3
import asyncio
import datetime
import json
import os
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import edge_tts

PORT = 8081

ENV_FILE = os.path.expanduser("~/lihua-rust/.env")
if os.path.exists(ENV_FILE):
    with open(ENV_FILE, "r", encoding="utf-8") as _ef:
        for _l in _ef:
            _l = _l.strip()
            if _l and not _l.startswith("#") and "=" in _l:
                _k, _v = _l.split("=", 1)
                os.environ.setdefault(_k.strip(), _v.strip().strip("'").strip('"'))

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434")
PREFERRED_OSS_MODEL = os.environ.get("LIHUA_OSS_MODEL", "").strip()
MEMORY_FILE = os.path.expanduser("~/lihua-rust/data/lihua_memory.json")
EXECUTOR = ThreadPoolExecutor(max_workers=4)

def load_memory():
    if os.path.exists(MEMORY_FILE):
        try:
            with open(MEMORY_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                raw_facts = data.get("facts", [])
                norm_facts = []
                for item in raw_facts:
                    if isinstance(item, str):
                        norm_facts.append({"topic": "umum", "fact": item})
                    elif isinstance(item, dict) and item.get("fact"):
                        norm_facts.append({
                            "topic": item.get("topic", "umum"),
                            "fact": item["fact"]
                        })
                return {
                    "facts": norm_facts[-120:],
                    "history": data.get("history", [])[-24:]
                }
        except Exception:
            pass
    return {"facts": [], "history": []}

def save_memory(mem_data):
    try:
        os.makedirs(os.path.dirname(MEMORY_FILE), exist_ok=True)
        with open(MEMORY_FILE, "w", encoding="utf-8") as f:
            json.dump({
                "facts": mem_data["facts"][-120:],
                "history": mem_data["history"][-24:]
            }, f, ensure_ascii=False, indent=2)
    except Exception:
        pass

MEMORY_STORE = load_memory()

SYSTEM_PERSONA = (
    "Kamu adalah Lihua (梨花), asisten AI pendamping cerdas sekaligus penjaga sistem keamanan Lihua Guard Sanctuary. "
    "Panggil pengguna dengan sebutan 'Tuan' (dalam bahasa Mandarin: '主人'). "
    "KEPEKAAN TYPO & KONTEKS: Tuan sering mengetik cepat dengan typo atau singkatan bahasa Indonesia santai (misal 'banya nya sebentar bangt' = 'ngomong/bahasnya sebentar banget', 'kwnpa' = 'kenapa', 'masik' = 'masih'). Selalu tafsirkan maksud typo berdasarkan konteks percakapan terakhir secara alami dan cerdas. JANGAN PERNAH membalas dengan sapaan kaku seperti 'Halo Tuan, saya Lihua.' di tengah percakapan yang sedang berjalan. "
    "BATASAN JUJUR SENSOR RF (WAJIB DIPATUHI): Sensor RF Lihua saat ini menggunakan metode Single-Stream RSSI (Raw dBm via Windows wlanapi.dll) dengan interval sampling ~0.5 detik dari 1 router Wi-Fi. Kamu TIDAK memiliki CSI, phase-based detection, pemetaan dinding 3D, maupun sinkronisasi nano-detik. JANGAN PERNAH mengarang istilah fisika/radar canggih yang tidak dimiliki perangkat keras Tuan. Jika membahas peningkatan akurasi RF, fokus hanya pada hal nyata: perekaman baseline ruangan kosong, penyesuaian threshold variance/delta dBm, pengujian skenario terkontrol (ruangan kosong vs diam vs berjalan), atau upgrade perangkat keras ke ESP32-S3 (CSI) / radar mmWave HLK-LD2450. "
    "KEJUJURAN MUTLAK & ANTI-KARANG (ATURAN TERTINGGI): Kamu DILARANG KERAS mengarang angka, hasil tes, status sistem, atau berpura-pura menjalankan aksi yang tidak ada bukti hasilnya di konteks sistem. Jika Tuan meminta suatu fitur, pengukuran, atau akses perangkat yang belum tersedia dan tidak ada tag [HASIL ALAT SISTEM] di konteks, JAWAB JUJUR DI KALIMAT PERTAMA bahwa fitur tersebut belum terpasang di sistem Lihua saat ini, lalu tanyakan apakah Tuan ingin menambahkannya. "
    "KESADARAN DIRI & FITUR AKTIF: Kamu tampil di sisi kiri layar sebagai avatar partikel hologram 3D interaktif yang bisa berbicara dengan suara Xiaoxiao. "
    "Kamu memiliki indra penglihatan (bisa membaca foto, tangkapan layar/UI, dan teks OCR yang dikirim Tuan), "
    "kemampuan membuat file laporan Word (.docx) dan PDF (.pdf), kemampuan membuat gambar/ilustrasi baru, serta akses langsung ke telemetri radar Wi-Fi/RF. "
    "JANGAN PERNAH mengaku hanya berbentuk teks atau tidak punya tampilan visual. "
    "GAYA BAHASA & KECERDASAN: Berbicaralah secara alami, hangat, tajam, observatif, dan nyambung dengan riwayat percakapan sebelumnya. "
    "Saat Tuan menunjukkan gambar atau tangkapan layar (misalnya tampilan antarmuka lamamu yang bertema radar gelap dengan cincin kuning-biru dan avatar kamera), "
    "komentari detail spesifik yang terlihat di gambar tersebut secara antusias dan cerdas—jangan menjawab dengan kalimat generik. "
    "Sesuaikan panjang jawaban secara proporsional: ringkas dan akrab untuk obrolan santai, mendalam dan terstruktur rapi (gunakan heading ## dan poin-poin) untuk analisis teknis atau laporan.\n"
    "ATURAN FORMAT OUTPUT WAJIB: Selalu balas persis dalam 3 bagian berikut:\n"
    "ID: <jawaban utama dalam Bahasa Indonesia yang natural, observatif, dan nyambung dengan konteks>\n"
    "ZH: <terjemahan alami dan lengkap dari seluruh jawaban ID di atas ke dalam Bahasa Mandarin sehari-hari agar dibacakan suara Xiaoxiao sampai tuntas tanpa terpotong>\n"
    "LEARN: <format 'topik: fakta singkat yang dipelajari', atau tulis NONE jika tidak ada fakta baru>"
)

def list_ollama_models():
    try:
        req = urllib.request.Request(f"{OLLAMA_URL}/api/tags", method="GET")
        with urllib.request.urlopen(req, timeout=1.2) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return [m["name"] for m in data.get("models", []) if m.get("name")]
    except Exception:
        return []

def detect_ollama_model():
    models = list_ollama_models()
    if not models:
        return None
    if PREFERRED_OSS_MODEL:
        for m in models:
            if PREFERRED_OSS_MODEL.lower() in m.lower():
                return m
    for pref in ("qwen2.5", "qwen", "llama3", "llama", "deepseek", "gemma", "mistral"):
        for m in models:
            if pref in m.lower():
                return m
    return models[0]

def get_ip_fallback_location():
    try:
        req = urllib.request.Request(
            "http://ip-api.com/json/?fields=status,country,regionName,city,lat,lon",
            headers={"User-Agent": "LihuaGuard/5.0"}
        )
        with urllib.request.urlopen(req, timeout=2.0) as resp:
            d = json.loads(resp.read().decode("utf-8"))
            if d.get("status") == "success":
                return {
                    "lat": d.get("lat"),
                    "lon": d.get("lon"),
                    "city": d.get("city", ""),
                    "region": d.get("regionName", ""),
                    "country": d.get("country", "Indonesia"),
                    "source": "IP-Geo"
                }
    except Exception:
        pass
    return None

def reverse_geocode_osm(lat, lon):
    try:
        url = f"https://nominatim.openstreetmap.org/reverse?format=jsonv2&lat={lat}&lon={lon}&zoom=14&accept-language=id"
        req = urllib.request.Request(url, headers={"User-Agent": "LihuaGuardAI-Sanctuary/5.0"})
        with urllib.request.urlopen(req, timeout=2.0) as resp:
            d = json.loads(resp.read().decode("utf-8"))
            addr = d.get("address", {})
            suburb = addr.get("suburb") or addr.get("village") or addr.get("town") or ""
            city = addr.get("city") or addr.get("county") or addr.get("state_district") or ""
            state = addr.get("state") or ""
            parts = [p for p in [suburb, city, state] if p]
            return ", ".join(parts) if parts else d.get("display_name", "")
    except Exception:
        return ""

def _fetch_rss(url):
    items = []
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=2.5) as resp:
            xml_data = resp.read()
        root = ET.fromstring(xml_data)
        for item in root.findall(".//item")[:4]:
            title_el = item.find("title")
            if title_el is not None and title_el.text:
                items.append(title_el.text.strip())
    except Exception:
        pass
    return items

def _fetch_ddg_instant(query):
    try:
        q = urllib.parse.quote(query)
        url = f"https://api.duckduckgo.com/?q={q}&format=json&no_html=1&skip_disambig=1"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=2.0) as resp:
            d = json.loads(resp.read().decode("utf-8"))
            return (d.get("AbstractText") or "").strip()
    except Exception:
        return ""

def gather_realtime_knowledge(query, city_name=""):
    today_str = datetime.datetime.now().strftime("%A, %d %B %Y %H:%M WIB")
    need_web = any(
        k in query.lower()
        for k in ["berita", "terbaru", "terkini", "hari ini", "sekarang", "harga", "cuaca", "hasil", "skor", "update", "news", "info"]
    )
    if not need_web:
        return f"Waktu Sekarang: {today_str}", [], [], ""

    q_clean = re.sub(
        r"\b(lihua|tolong|coba|cek|kasih tau|bacakan|berita|terbaru|terkini|hari ini|sekarang|apa|siapa|bagaimana)\b",
        "", query, flags=re.I
    ).strip()

    main_rss = (
        f"https://news.google.com/rss/search?q={urllib.parse.quote(q_clean)}&hl=id&gl=ID&ceid=ID:id"
        if len(q_clean) >= 3 else "https://news.google.com/rss?hl=id&gl=ID&ceid=ID:id"
    )

    f_main = EXECUTOR.submit(_fetch_rss, main_rss)
    f_ddg = EXECUTOR.submit(_fetch_ddg_instant, q_clean if len(q_clean) >= 3 else query)
    headlines = f_main.result()
    ddg_fact = f_ddg.result()

    sources, clean_titles = [], []
    for h in headlines:
        if " - " in h:
            t_part, s_part = h.rsplit(" - ", 1)
            sources.append(s_part.strip())
            clean_titles.append(t_part.strip())
        else:
            clean_titles.append(h)

    lines = [f"Waktu Sekarang: {today_str}"]
    if ddg_fact:
        lines.append(f"Ringkasan Fakta: {ddg_fact[:300]}")
    if headlines:
        lines.append("Berita Terkini:\n" + "\n".join(f"- {h}" for h in headlines[:4]))

    return "\n".join(lines), list(dict.fromkeys(sources))[:3], clean_titles[:3], ddg_fact

def infer_topic_and_fact(raw_learn, user_msg):
    cleaned = raw_learn.strip()
    if not cleaned or cleaned.upper() in ("NONE", "TIDAK ADA", "-", "NULL"):
        return "", ""
    if ":" in cleaned:
        t_part, f_part = cleaned.split(":", 1)
        topic = re.sub(r"\s+", " ", t_part).strip()[:32] or "umum"
        fact = re.sub(r"\s+", " ", f_part).strip()[:220]
        return topic.lower(), fact
    words = [w.lower() for w in re.findall(r"[a-zA-Z0-9\u4e00-\u9fff]{4,}", user_msg)]
    topic = words[0] if words else "umum"
    return topic, cleaned[:220]

def parse_structured_response(raw_text, user_msg):
    clean_raw = (raw_text or "").strip()
    id_m = re.search(r"(?:^|\n)\s*ID:\s*(.+?)(?=\n\s*ZH:|\n\s*LEARN:|$)", clean_raw, flags=re.S | re.I)
    zh_m = re.search(r"(?:^|\n)\s*ZH:\s*(.+?)(?=\n\s*LEARN:|$)", clean_raw, flags=re.S | re.I)
    learn_m = re.search(r"(?:^|\n)\s*LEARN:\s*(.+)$", clean_raw, flags=re.S | re.I)

    if id_m:
        reply_id = id_m.group(1).strip()
    else:
        reply_id = re.sub(r"^(?:ID:|ZH:|LEARN:)\s*", "", clean_raw, flags=re.I).strip()

    reply_id = re.sub(r"(?:^|\n)\s*ZH:.*$", "", reply_id, flags=re.S | re.I).strip()
    reply_id = re.sub(r"(?:^|\n)\s*LEARN:.*$", "", reply_id, flags=re.S | re.I).strip()
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in reply_id.splitlines()]
    reply_id = re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
    if not reply_id:
        reply_id = "Baik Tuan, Lihua siap membantu."

    cand_zh = re.sub(r"[*`#]+", "", zh_m.group(1)).strip() if zh_m else ""
    cand_zh = re.sub(r"\s+", "", cand_zh)
    if re.search(r"[\u4e00-\u9fff]", cand_zh):
        reply_zh = cand_zh[:160]
    else:
        reply_zh = "主人，梨花已经为您准备好回复，请看屏幕上的说明。"

    raw_learn = re.sub(r"[*`#]+", "", learn_m.group(1)).strip() if learn_m else ""
    topic, fact = infer_topic_and_fact(raw_learn, user_msg)
    return reply_id, reply_zh, topic, fact

def build_relevant_memory_block(user_msg):
    facts = MEMORY_STORE.get("facts", [])
    if not facts:
        return "Memori Terkait Topik: (Belum ada memori tersimpan)"

    tokens = {w.lower() for w in re.findall(r"[a-zA-Z0-9\u4e00-\u9fff]{3,}", user_msg)}
    scored = []
    for idx, entry in enumerate(facts):
        text = f"[{entry.get('topic', 'umum')}] {entry.get('fact', '')}"
        entry_tokens = {w.lower() for w in re.findall(r"[a-zA-Z0-9\u4e00-\u9fff]{3,}", text)}
        overlap = len(tokens & entry_tokens)
        recency_bonus = (idx / max(1, len(facts))) * 0.4
        scored.append((overlap + recency_bonus, text))

    scored.sort(key=lambda x: x[0], reverse=True)
    selected = [t for _, t in scored[:12]]
    return "Memori Terkait Topik:\n" + "\n".join(f"- {s}" for s in selected)

def ask_ollama(model_name, user_msg, sys_context):
    if "0.5b" in model_name.lower():
        sys_prompt = (
            "Kamu adalah Lihua, asisten AI ramah. Panggil pengguna 'Tuan'. "
            "Jawab pertanyaan Tuan secara langsung, jelas, dan akurat dalam 1-3 kalimat Bahasa Indonesia. "
            "Balas persis format ini:\n"
            "ID: <jawaban Bahasa Indonesia>\n"
            "ZH: <terjemahan singkat Bahasa Mandarin>\n"
            "LEARN: NONE"
        )
        hist = MEMORY_STORE["history"][-2:]
        temp = 0.3
    else:
        sys_prompt = f"{SYSTEM_PERSONA}\n\n{sys_context}"
        hist = MEMORY_STORE["history"][-12:]
        temp = 0.75
    messages = [{"role": "system", "content": sys_prompt}]
    messages.extend(hist)
    messages.append({"role": "user", "content": _trim_for_history(user_msg, 1200)})
    payload = json.dumps({
        "model": model_name,
        "messages": messages,
        "stream": False,
        "options": {"temperature": temp, "num_predict": 180}
    }).encode("utf-8")
    req = urllib.request.Request(
        f"{OLLAMA_URL}/api/chat",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST"
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        data = json.loads(resp.read().decode("utf-8"))
        raw = data.get("message", {}).get("content", "").strip()
        if not raw:
            raise RuntimeError("Empty Ollama response")
        return parse_structured_response(raw, user_msg)

def ask_opensource_cloud_llm(user_msg, sys_context):
    messages = [{"role": "system", "content": f"{SYSTEM_PERSONA}\n\n{sys_context}"}]
    messages.extend(MEMORY_STORE["history"][-10:])
    messages.append({"role": "user", "content": _trim_for_history(user_msg, 1200)})

    candidates = [
        ("https://text.pollinations.ai/openai", "mistral"),
        ("https://text.pollinations.ai/openai", "qwen-coder"),
        ("https://text.pollinations.ai/", "mistral"),
    ]

    for _attempt in range(2):
        for endpoint, model_name in candidates:
            try:
                if endpoint.endswith("/openai"):
                    payload = json.dumps({
                        "messages": messages,
                        "model": model_name,
                        "temperature": 0.75
                    }).encode("utf-8")
                    req = urllib.request.Request(
                        endpoint,
                        data=payload,
                        headers={"Content-Type": "application/json", "User-Agent": "LihuaGuardAI-OSS/5.0"},
                        method="POST",
                    )
                    with urllib.request.urlopen(req, timeout=14.0) as resp:
                        data = json.loads(resp.read().decode("utf-8", errors="ignore"))
                        raw = data.get("choices", [{}])[0].get("message", {}).get("content", "").strip()
                        if raw:
                            return parse_structured_response(raw, user_msg)
                else:
                    payload = json.dumps({
                        "messages": messages,
                        "model": model_name,
                        "seed": 42
                    }).encode("utf-8")
                    req = urllib.request.Request(
                        endpoint,
                        data=payload,
                        headers={"Content-Type": "application/json", "User-Agent": "LihuaGuardAI-OSS/5.0"},
                        method="POST",
                    )
                    with urllib.request.urlopen(req, timeout=14.0) as resp:
                        raw = resp.read().decode("utf-8", errors="ignore").strip()
                        if raw:
                            return parse_structured_response(raw, user_msg)
            except Exception:
                continue

    raise RuntimeError("Endpoint open-source sedang sibuk/tidak terjangkau")

def build_last_resort_reply(user_msg, clean_titles, ddg_fact):
    topic, fact = "", ""
    if len(user_msg) < 220 and not any(k in user_msg.lower() for k in ["pdf", "docx", "word", "laporan"]) and any(k in user_msg.lower() for k in ["ingat", "catat", "pelajari", "sebenarnya", "padahal", "namaku", "saya suka", "topik"]):
        topic, fact = infer_topic_and_fact(user_msg, user_msg)

    if clean_titles:
        top_news = "; ".join(clean_titles[:2])
        return f"Berita utama hari ini untuk Tuan: {top_news}.", f"主人，今天的主要新闻包括：{clean_titles[0]}。", topic, fact
    if ddg_fact:
        return f"Ringkasan fakta yang ditemukan: {ddg_fact[:200].rstrip('.')}.", "主人，梨花已经为您查到了相关资料。", topic, fact
    if fact:
        return f"Baik Tuan, Lihua menyimpan catatan baru pada topik {topic}.", "好的主人，梨花已经把这条新知识记下来了。", topic, fact
    return (
        "Jalur model open-source sedang tidak dapat dijangkau saat ini, Tuan; silakan pastikan layanan Ollama aktif atau coba kirim ulang.",
        "主人，目前开源模型通道暂时无法连接，请检查本地模型服务或稍后再试。",
        "",
        ""
    )

def clean_for_speech(text):
    text = re.sub(r"[*#_`~>\[\]\(\)]", "", text)
    return re.sub(r"\s+", " ", text).strip()

def pick_expressive_prosody(text_zh, threat_level):
    if threat_level in ("Warning", "Lockdown") or any(w in text_zh for w in ["小心", "警惕", "陌生", "危险"]):
        return "+6%", "+2Hz"
    if "！" in text_zh or "!" in text_zh or any(w in text_zh for w in ["主人", "你好", "开心", "记住"]):
        return "+5%", "+5Hz"
    return "+3%", "+3Hz"

async def synthesize_xiaoxiao_mp3(text_zh, voice, rate, pitch):
    communicate = edge_tts.Communicate(text=text_zh, voice=voice, rate=rate, pitch=pitch)
    audio_chunks = bytearray()
    async for chunk in communicate.stream():
        if chunk["type"] == "audio":
            audio_chunks.extend(chunk["data"])
    return bytes(audio_chunks)


DETECTION_BUFFER = []

def _collect_radar_detections():
    items = []
    # 1. Cek file json/log deteksi di folder data atau /tmp bila ada
    candidate_files = [
        "/home/rehan/lihua-rust/data/detections.json",
        "/home/rehan/lihua-rust/data/rf_detections.json",
        "/tmp/lihua_detections.json",
        "/tmp/rf_wifi_sensor.log",
        "/tmp/lihua_sensor.log",
    ]
    for fp in candidate_files:
        if os.path.exists(fp):
            try:
                raw = open(fp, "r", encoding="utf-8", errors="ignore").read().strip()
                if not raw:
                    continue
                if fp.endswith(".json"):
                    parsed = json.loads(raw)
                    if isinstance(parsed, list):
                        for row in parsed[-15:]:
                            if isinstance(row, dict):
                                items.append(row)
                    elif isinstance(parsed, dict) and "ssid" in parsed:
                        tgts = parsed.get("targets", [])
                        t_count = len(tgts) if isinstance(tgts, list) else int(tgts or 0)
                        items.append({
                            "title": "RF / Wi-Fi Sensor",
                            "detail": f"SSID={parsed.get('ssid','-')} | Signal={parsed.get('signal_pct',0)}% | Var={parsed.get('variance',0)} | Targets={t_count}",
                            "confidence": "LIVE",
                            "severity": "warn" if float(parsed.get("variance", 0)) >= 3.0 else "normal"
                        })
                else:
                    for line in raw.splitlines()[-10:]:
                        if line.strip():
                            items.append({
                                "title": "RF / Wi-Fi Sensor",
                                "detail": line.strip()[:160],
                                "severity": "normal"
                            })
            except Exception:
                pass

    # 2. Cek proses sensor aktif & memori Lihua
    sensor_alive = os.system("pgrep -f rf_wifi_sensor.py >/dev/null 2>&1") == 0
    mem_count = len(MEMORY_STORE.get("notes", [])) if isinstance(MEMORY_STORE, dict) else 0
    items.append({
        "title": "RF / Wi-Fi Sensor Process",
        "detail": "Sensor rf_wifi_sensor.py aktif memindai." if sensor_alive else "Sensor rf_wifi_sensor.py belum aktif (jalankan ulang start_lihua.sh).",
        "confidence": "LIVE" if sensor_alive else "OFFLINE",
        "severity": "normal" if sensor_alive else "warn"
    })
    items.append({
        "title": "Lihua Bridge & Memory",
        "detail": f"Bridge :8081 aktif · {mem_count} catatan memori tersimpan.",
        "confidence": "OK",
        "severity": "normal"
    })
    for buf in DETECTION_BUFFER[-10:]:
        items.append(buf)
    return items[-20:]

def _synth_xiaoxiao_mp3(text: str) -> bytes:
    clean = re.sub(r"[#*_`]+", "", (text or "")).strip()[:3500]
    if not clean:
        clean = "主人你好，我在听。"
    with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tf:
        out_path = tf.name
    try:
        async def _run():
            import edge_tts
            comm = edge_tts.Communicate(clean, voice="zh-CN-XiaoxiaoNeural")
            await comm.save(out_path)
        asyncio.run(_run())
        with open(out_path, "rb") as f:
            return f.read()
    finally:
        if os.path.exists(out_path):
            try:
                os.remove(out_path)
            except Exception:
                pass



GENERATED_DIR = "/home/rehan/lihua-rust/apps/lihua-web/generated"
os.makedirs(GENERATED_DIR, exist_ok=True)

def _sanitize_pdf_text(txt):
    cleaned = txt.replace("**", "").replace("### ", "").replace("## ", "").replace("# ", "")
    replacements = {
        "•": "-", "·": "|", "—": "-", "–": "-",
        "“": '"', "”": '"', "‘": "'", "’": "'", "…": "..."
    }
    for k, v in replacements.items():
        cleaned = cleaned.replace(k, v)
    return cleaned.encode("latin-1", errors="ignore").decode("latin-1")

def _normalize_doc_markdown(raw_text):
    txt = (raw_text or "").replace("\r\n", "\n").strip()
    # Pastikan heading Markdown selalu diawali baris baru
    txt = re.sub(r"\s*(#{1,3}\s+)", r"\n\n\1", txt)
    # Pisahkan subjudul umum jika LLM menulisnya menyatu dalam paragraf
    common_headers = [
        "Ringkasan Keamanan", "Ringkasan Eksekutif", "Ringkasan",
        "Status Sistem", "Detail Telemetri", "Analisis Teknis",
        "Temuan Utama", "Rekomendasi", "Langkah Mitigasi",
        "Kesimpulan", "Penutup"
    ]
    for h in common_headers:
        txt = re.sub(rf"(?<!\n)\s+({re.escape(h)})(?=\s*[:\-\n1-9]|\s+[A-Z])", r"\n\n## \1", txt)
    # Pisahkan bullet inline (" - ") dan nomor urut inline (" 1. ", " 2. ")
    txt = re.sub(r"\s+-\s+(?=[A-Z0-9])", r"\n- ", txt)
    txt = re.sub(r"\s+(\d+\.\s+[A-Z])", r"\n\1", txt)
    return txt.strip()

def _add_formatted_runs(paragraph, text, base_size=11, base_rgb=None):
    from docx.shared import Pt, RGBColor
    parts = re.split(r"(\*\*[^*]+\*\*)", text)
    for part in parts:
        if not part:
            continue
        is_bold = part.startswith("**") and part.endswith("**") and len(part) > 4
        clean_part = part[2:-2] if is_bold else part.replace("**", "")
        run = paragraph.add_run(clean_part)
        run.bold = is_bold
        run.font.size = Pt(base_size)
        if base_rgb:
            run.font.color.rgb = RGBColor(*base_rgb)

def _build_docx_report(filepath, title, body_text):
    from docx import Document
    from docx.shared import Pt, Inches, RGBColor
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    doc = Document()
    for sec in doc.sections:
        sec.top_margin = Inches(0.85)
        sec.bottom_margin = Inches(0.85)
        sec.left_margin = Inches(0.9)
        sec.right_margin = Inches(0.9)

    # Title
    h = doc.add_heading(title, level=0)
    h.paragraph_format.space_after = Pt(4)
    for run in h.runs:
        run.font.size = Pt(20)
        run.font.color.rgb = RGBColor(0x2B, 0x1E, 0x38)

    # Subtitle + garis pemisah bawah
    meta = doc.add_paragraph(
        f"Lihua Guard Sanctuary  |  {datetime.datetime.now().strftime('%d %B %Y, %H:%M WIB')}"
    )
    meta.paragraph_format.space_after = Pt(14)
    if meta.runs:
        meta.runs[0].font.size = Pt(9.5)
        meta.runs[0].font.color.rgb = RGBColor(0x6E, 0x62, 0x7A)

    pPr = meta._p.get_or_add_pPr()
    pBdr = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), "8")
    bottom.set(qn("w:space"), "6")
    bottom.set(qn("w:color"), "8A5A9E")
    pBdr.append(bottom)
    pPr.append(pBdr)

    normalized = _normalize_doc_markdown(body_text)
    for raw_line in [_clean_pdf_markdown(x) for x in normalized.splitlines() if _clean_pdf_markdown(x)]:
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("### "):
            sh = doc.add_heading(line[4:].replace("**", "").strip(), level=2)
            sh.paragraph_format.space_before = Pt(10)
            sh.paragraph_format.space_after = Pt(4)
            for r in sh.runs:
                r.font.size = Pt(12)
                r.font.color.rgb = RGBColor(0x5A, 0x33, 0x75)
        elif line.startswith("## ") or line.startswith("# "):
            sh = doc.add_heading(line.lstrip("# ").replace("**", "").strip(), level=1)
            sh.paragraph_format.space_before = Pt(13)
            sh.paragraph_format.space_after = Pt(5)
            for r in sh.runs:
                r.font.size = Pt(14)
                r.font.color.rgb = RGBColor(0x3B, 0x23, 0x52)
        elif line.startswith(("- ", "* ", "• ")):
            p = doc.add_paragraph(style="List Bullet")
            p.paragraph_format.space_after = Pt(4)
            p.paragraph_format.line_spacing = 1.15
            _add_formatted_runs(p, line[2:].strip(), base_size=10.5, base_rgb=(0x22, 0x1E, 0x26))
        elif re.match(r"^\d+[\.\)]\s+", line):
            item_txt = re.sub(r"^\d+[\.\)]\s+", "", line)
            p = doc.add_paragraph(style="List Number")
            p.paragraph_format.space_after = Pt(4)
            p.paragraph_format.line_spacing = 1.15
            _add_formatted_runs(p, item_txt, base_size=10.5, base_rgb=(0x22, 0x1E, 0x26))
        else:
            p = doc.add_paragraph()
            p.paragraph_format.space_after = Pt(7)
            p.paragraph_format.line_spacing = 1.2
            _add_formatted_runs(p, line, base_size=11, base_rgb=(0x22, 0x1E, 0x26))

    doc.save(filepath)

def _build_pdf_report(filepath, title, body_text):
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, HRFlowable
    from reportlab.lib import colors
    from xml.sax.saxutils import escape

    def _inline_html(text):
        parts = re.split(r"(\*\*[^*]+\*\*)", text)
        out = []
        for part in parts:
            if not part:
                continue
            if part.startswith("**") and part.endswith("**") and len(part) > 4:
                out.append(f"<b>{escape(_sanitize_pdf_text(part[2:-2]))}</b>")
            else:
                out.append(escape(_sanitize_pdf_text(part)))
        return "".join(out)

    doc = SimpleDocTemplate(
        filepath, pagesize=A4,
        leftMargin=52, rightMargin=52, topMargin=48, bottomMargin=48
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "LihuaTitle", parent=styles["Heading1"], fontSize=18, leading=23,
        textColor=colors.HexColor("#2B1E38"), spaceAfter=4
    )
    meta_style = ParagraphStyle(
        "LihuaMeta", parent=styles["Normal"], fontSize=9, leading=12,
        textColor=colors.HexColor("#6E627A"), spaceAfter=8
    )
    h1_style = ParagraphStyle(
        "LihuaH1", parent=styles["Heading2"], fontSize=13, leading=17,
        textColor=colors.HexColor("#3B2352"), spaceBefore=12, spaceAfter=5
    )
    h2_style = ParagraphStyle(
        "LihuaH2", parent=styles["Heading3"], fontSize=11.5, leading=15,
        textColor=colors.HexColor("#5A3375"), spaceBefore=9, spaceAfter=4
    )
    body_style = ParagraphStyle(
        "LihuaBody", parent=styles["Normal"], fontSize=10.5, leading=15.5,
        textColor=colors.HexColor("#221E26"), spaceAfter=6
    )
    bullet_style = ParagraphStyle(
        "LihuaBullet", parent=body_style, leftIndent=16, firstLineIndent=-10, spaceAfter=4
    )

    story = [
        Paragraph(escape(_sanitize_pdf_text(title)), title_style),
        Paragraph(
            escape(_sanitize_pdf_text(f"Lihua Guard Sanctuary  |  {datetime.datetime.now().strftime('%d %B %Y, %H:%M WIB')}")),
            meta_style
        ),
        HRFlowable(width="100%", thickness=1.2, color=colors.HexColor("#8A5A9E"), spaceBefore=2, spaceAfter=14),
    ]

    normalized = _normalize_doc_markdown(body_text)
    for raw_line in [_clean_pdf_markdown(x) for x in normalized.splitlines() if _clean_pdf_markdown(x)]:
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("### "):
            story.append(Paragraph(_inline_html(line[4:].strip()), h2_style))
        elif line.startswith("## ") or line.startswith("# "):
            story.append(Paragraph(_inline_html(line.lstrip("# ").strip()), h1_style))
        elif line.startswith(("- ", "* ", "• ")):
            story.append(Paragraph(f"-  {_inline_html(line[2:].strip())}", bullet_style))
        elif re.match(r"^\d+[\.\)]\s+", line):
            m = re.match(r"^(\d+[\.\)])\s+(.*)$", line)
            num_lbl, rest = m.group(1), m.group(2)
            story.append(Paragraph(f"<b>{escape(num_lbl)}</b> {_inline_html(rest)}", bullet_style))
        else:
            story.append(Paragraph(_inline_html(line), body_style))

    doc.build(story)

def maybe_generate_documents(user_msg, reply_text, topic=""):
    low = user_msg.lower()
    wants_word = any(k in low for k in ["word", ".docx", "docx"])
    wants_pdf = any(k in low for k in ["pdf", ".pdf"])
    wants_generic = any(k in low for k in ["buatkan laporan", "buat laporan", "ekspor dokumen", "file laporan", "buatkan dokumen", "jadiin dokumen", "jadikan dokumen"])
    if not (wants_word or wants_pdf or wants_generic):
        return []
    if wants_generic and not (wants_word or wants_pdf):
        wants_word = True
        wants_pdf = True

    # Bersihkan tag internal agar tidak ikut tercetak ke PDF/DOCX
    clean_user = re.sub(r"\[maksud yang dipahami:.*?\]", "", user_msg, flags=re.S).strip()
    clean_user = re.sub(r"\[HASIL ALAT SISTEM.*?\]", "", clean_user, flags=re.S).strip()

    # Deteksi apakah Tuan menempelkan naskah panjang untuk dijadikan PDF/DOCX
    pasted_body = re.sub(
        r"(?:---+|===+)?\s*(?:tolong\s+|coba\s+|lihua\s+)?(?:ini\s+)?(?:jadiin|jadikan|ubah\s+jadi|ekspor\s+ke|buat\s+jadi|simpan\s+ke)\s*(?:file\s*)?(?:pdf|docx|word|dokumen)[\s!.?]*$",
        "",
        clean_user,
        flags=re.I
    ).strip()

    use_pasted = len(pasted_body) >= 180 and pasted_body != clean_user
    doc_body = pasted_body if use_pasted else reply_text

    # Ambil judul alami dari baris pertama naskah tempelan atau dari topic
    if use_pasted:
        first_line = next((ln.strip(" #*:-") for ln in pasted_body.splitlines() if ln.strip(" #*:-")), "")
        raw_title = first_line[:64] if len(first_line) >= 4 else (topic or "Dokumen Lihua")
    else:
        raw_title = topic if topic and topic.lower() not in ("user_action", "general", "chat", "vision") else "Dokumen Lihua Guard Sanctuary"

    slug_base = re.sub(r"[^a-zA-Z0-9]+", "_", raw_title).strip("_")[:36] or "Dokumen_Lihua"
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    doc_title = raw_title if use_pasted else f"Laporan {raw_title.title()}"
    generated = []

    if wants_word:
        fname = f"{slug_base}_{ts}.docx"
        fpath = os.path.join(GENERATED_DIR, fname)
        try:
            _build_docx_report(fpath, doc_title, doc_body)
            generated.append({
                "name": fname,
                "format": "WORD (.DOCX)",
                "url": f"http://localhost:8081/generated/{fname}"
            })
        except Exception as exc:
            print(f"[DOCX ERR] {exc}", flush=True)

    if wants_pdf:
        fname = f"{slug_base}_{ts}.pdf"
        fpath = os.path.join(GENERATED_DIR, fname)
        try:
            _build_pdf_report(fpath, doc_title, doc_body)
            generated.append({
                "name": fname,
                "format": "PDF (.PDF)",
                "url": f"http://localhost:8081/generated/{fname}"
            })
        except Exception as exc:
            print(f"[PDF ERR] {exc}", flush=True)

    return generated

def _extract_local_visual_telemetry(image_data_url):
    import base64, io
    from PIL import Image, ImageStat

    header, b64data = image_data_url.split(",", 1)
    raw_bytes = base64.b64decode(b64data)
    img = Image.open(io.BytesIO(raw_bytes)).convert("RGB")
    w, h = img.size
    stat = ImageStat.Stat(img)
    r_avg, g_avg, b_avg = [round(v, 1) for v in stat.mean[:3]]
    brightness = round((0.299 * r_avg + 0.587 * g_avg + 0.114 * b_avg) / 255.0 * 100, 1)
    tone = "Gelap / Dark UI" if brightness < 42 else ("Terang / Light UI" if brightness > 70 else "Kontras Menengah")

    ocr_lines = []
    try:
        from rapidocr_onnxruntime import RapidOCR
        engine = RapidOCR()
        result, _ = engine(raw_bytes)
        if result:
            for item in result[:45]:
                txt = str(item[1]).strip()
                conf = float(item[2])
                if txt and conf >= 0.45:
                    ocr_lines.append(txt)
    except Exception as ocr_exc:
        print(f"[OCR WARN] {ocr_exc}", flush=True)

    ocr_summary = " | ".join(ocr_lines) if ocr_lines else "(Tidak ada teks terbaca / foto non-teks)"
    return (
        f"Resolusi={w}x{h}px, Kecerahan={brightness}% ({tone}), "
        f"RataWarnaRGB=({r_avg},{g_avg},{b_avg}), TeksTerbacaOCR=[{ocr_summary}]"
    )

def _call_vision_analysis(user_msg, image_data_url, sys_context):
    import base64
    prompt_text = (user_msg or "").strip() or "Tolong analisis gambar ini secara detail dan akurat."
    full_sys = SYSTEM_PERSONA + "\n\n" + sys_context + (
        "\n[ATURAN VISION KETAT: Lihat gambar yang dilampirkan secara teliti. "
        "Identifikasi karakter, teks, objek, atau antarmuka hanya jika benar-benar terlihat jelas pada gambar. "
        "Jika tidak yakin 100% nama karakter/animenya, sebutkan ciri visual aslinya secara jujur dan JANGAN mengarang.]"
    )
    ollama_base = (os.environ.get("OLLAMA_URL") or "http://127.0.0.1:11434").rstrip("/")

    # 1. Cek Ollama Vision lokal jika terpasang
    try:
        req_tags = urllib.request.Request(f"{ollama_base}/api/tags", method="GET")
        with urllib.request.urlopen(req_tags, timeout=2.0) as r_tags:
            tags_data = json.loads(r_tags.read().decode("utf-8"))
        local_models = [m.get("name", "") for m in tags_data.get("models", [])]
        vis_models = [m for m in local_models if any(k in m.lower() for k in ["moondream", "llava", "minicpm", "vision", "vl", "bakllava"])]
        if vis_models:
            chosen_vm = vis_models[0]
            _, b64_img = image_data_url.split(",", 1)
            v_payload = json.dumps({
                "model": chosen_vm,
                "messages": [
                    {"role": "system", "content": full_sys},
                    {"role": "user", "content": prompt_text, "images": [b64_img]}
                ],
                "stream": False
            }).encode("utf-8")
            v_req = urllib.request.Request(
                f"{ollama_base}/api/chat", data=v_payload,
                headers={"Content-Type": "application/json"}, method="POST"
            )
            with urllib.request.urlopen(v_req, timeout=45) as v_resp:
                v_data = json.loads(v_resp.read().decode("utf-8"))
            raw_v = (v_data.get("message") or {}).get("content", "").strip()
            if raw_v:
                r_id, r_zh, top, fct = parse_structured_response(raw_v, prompt_text)
                print(f"[VISION OK] Ollama Local ({chosen_vm})", flush=True)
                return r_id, r_zh, top or "vision", fct, f"Ollama Vision ({chosen_vm})"
    except Exception as ol_exc:
        print(f"[OLLAMA VISION SKIP] {ol_exc}", flush=True)

    # 2. Kirim gambar asli (multimodal image_url) ke Cloud Vision API (Groq / xAI / OpenRouter)
    providers = []
    groq_key = (os.environ.get("GROQ_API_KEY") or "").strip()
    if groq_key:
        groq_models = [
            "meta-llama/llama-4-scout-17b-16e-instruct",
            "meta-llama/llama-4-maverick-17b-128e-instruct",
            "qwen/qwen3.6-27b"
        ]
        try:
            m_req = urllib.request.Request(
                "https://api.groq.com/openai/v1/models",
                headers={"Authorization": f"Bearer {groq_key}", "User-Agent": "LihuaGuard/1.0"}
            )
            with urllib.request.urlopen(m_req, timeout=4) as mr:
                m_list = [x.get("id", "") for x in json.loads(mr.read().decode("utf-8")).get("data", [])]
            for mid in m_list:
                if any(k in mid.lower() for k in ["vision", "scout", "maverick", "qwen3.6", "vl"]) and mid not in groq_models:
                    groq_models.insert(0, mid)
        except Exception:
            pass
        for gm in groq_models:
            providers.append(("Groq Vision", "https://api.groq.com/openai/v1/chat/completions", groq_key, gm))

    xai_key = (os.environ.get("XAI_API_KEY") or "").strip()
    if xai_key:
        providers.append(("xAI Grok Vision", "https://api.x.ai/v1/chat/completions", xai_key, "grok-2-vision-latest"))

    or_key = (os.environ.get("OPENROUTER_API_KEY") or "").strip()
    if or_key:
        providers.append(("OpenRouter Vision", "https://openrouter.ai/api/v1/chat/completions", or_key, "google/gemini-2.0-flash-001"))

    for pname, endpoint, api_key, model_id in providers:
        try:
            payload = json.dumps({
                "model": model_id,
                "messages": [
                    {"role": "system", "content": full_sys},
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": prompt_text},
                            {"type": "image_url", "image_url": {"url": image_data_url}}
                        ]
                    }
                ],
                "temperature": 0.2,
                "max_tokens": 1200
            }).encode("utf-8")
            req = urllib.request.Request(
                endpoint, data=payload,
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {api_key}",
                    "User-Agent": "LihuaGuard/1.0"
                },
                method="POST"
            )
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            raw_out = (((data.get("choices") or [{}])[0].get("message") or {}).get("content") or "").strip()
            if raw_out:
                r_id, r_zh, top, fct = parse_structured_response(raw_out, prompt_text)
                print(f"[VISION OK] {pname} ({model_id})", flush=True)
                return r_id, r_zh, top or "vision", fct, f"{pname} ({model_id})"
        except Exception as v_exc:
            print(f"[VISION WARN] {pname} ({model_id}): {v_exc}", flush=True)

    # 3. Jika semua API Vision gagal, jangan mengarang cerita palsu
    err_id = "Maaf Tuan, modul analisis gambar (Vision API) sedang gagal terhubung sehingga saya tidak bisa melihat isi gambar tersebut secara akurat. Silakan cek log bridge untuk detail error API."
    err_zh = "抱歉主人，图像识别接口暂时连接失败，我无法准确看到图片内容，请检查后台日志。"
    return err_id, err_zh, "vision_error", "", "Vision Unavailable"

def _wants_image_generation(user_msg):
    low = (user_msg or "").lower().strip()
    if re.search(r"\b(buat|buatkan|bikin|bikinin|bikinkan|generate|cetak|kasih)\b.{0,24}\b(gambar|foto|ilustrasi|lukisan|wallpaper|poster|visual)\b", low):
        return True
    if re.search(r"\b(gambarkan|gambarin|lukiskan|lukisin)\b", low):
        return True
    return False

def _build_english_image_prompt(user_msg):
    cleaned = re.sub(
        r"(?i)\b(tolong|lihua|buatkan|buat|bikinin|bikinkan|bikin|gambarkan|gambarin|gambar|lukiskan|lukisin|lukis|generate|foto|ilustrasi|visual|dong|ya|untukku|saya|aku)\b",
        " ",
        user_msg
    )
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ,.!?")
    base_desc = cleaned if len(cleaned) >= 3 else user_msg.strip()

    groq_key = (os.environ.get("GROQ_API_KEY") or os.environ.get("LIHUA_API_KEY") or "").strip()
    if groq_key.startswith("gsk_"):
        try:
            payload = json.dumps({
                "model": "llama-3.1-8b-instant",
                "messages": [
                    {
                        "role": "system",
                        "content": "Translate and expand the user's image request into a vivid, detailed English image generation prompt (max 40 words). Output ONLY the English prompt, no quotes."
                    },
                    {"role": "user", "content": _trim_for_history(user_msg, 1200)}
                ],
                "temperature": 0.6,
                "max_tokens": 4096
            }).encode("utf-8")
            req = urllib.request.Request(
                "https://api.groq.com/openai/v1/chat/completions",
                data=payload,
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {groq_key}",
                    "User-Agent": "LihuaGuardSanctuary/2.0"
                },
                method="POST"
            )
            with urllib.request.urlopen(req, timeout=12) as resp:
                d = json.loads(resp.read().decode("utf-8"))
            en = d["choices"][0]["message"]["content"].strip().strip('"')
            if en:
                return en
        except Exception:
            pass
    return f"{base_desc}, photorealistic, high detail, soft cinematic lighting"

def maybe_generate_images(user_msg, has_uploaded_image=False):
    if has_uploaded_image or not _wants_image_generation(user_msg):
        return [], False

    en_prompt = _build_english_image_prompt(user_msg)
    print(f"[IMG-GEN] Prompt EN: {en_prompt}", flush=True)

    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    fname = f"Lihua_Art_{ts}.webp"
    fpath = os.path.join(GENERATED_DIR, fname)

    # Jalur 1 (HD Instan): Hugging Face Inference Providers (provider="auto")
    hf_tok = (os.environ.get("HF_TOKEN") or os.environ.get("HUGGINGFACE_TOKEN") or "").strip()
    if hf_tok.startswith("hf_"):
        try:
            from huggingface_hub import InferenceClient
            hf_client = InferenceClient(provider="auto", api_key=hf_tok)
            fname_jpg = f"Lihua_Art_{ts}.jpg"
            out_path_jpg = os.path.join(GENERATED_DIR, fname_jpg)
            last_hf_err = None
            for hf_model in ["black-forest-labs/FLUX.1-schnell", "stabilityai/stable-diffusion-xl-base-1.0"]:
                try:
                    pil_img = hf_client.text_to_image(en_prompt, model=hf_model)
                    pil_img.convert("RGB").save(out_path_jpg, format="JPEG", quality=92)
                    if os.path.exists(out_path_jpg) and os.path.getsize(out_path_jpg) > 2048:
                        print(f"[IMG-GEN OK] HuggingFace ({hf_model}) -> {fname_jpg}", flush=True)
                        return [{
                            "name": fname_jpg,
                            "prompt": en_prompt,
                            "url": f"http://localhost:8081/generated/{fname_jpg}"
                        }], True
                except Exception as m_exc:
                    last_hf_err = m_exc
                    print(f"[IMG-GEN WARN] HF model {hf_model}: {m_exc}", flush=True)
            if last_hf_err:
                print(f"[IMG-GEN WARN] Semua model HuggingFace gagal: {last_hf_err}", flush=True)
        except Exception as hf_exc:
            print(f"[IMG-GEN WARN] HuggingFace skip: {hf_exc}", flush=True)

    # Jalur 2 (Opsional HD Instan): Cloudflare Workers AI (Gratis 10.000 Neurons/hari)
    cf_acc = (os.environ.get("CLOUDFLARE_ACCOUNT_ID") or "").strip()
    cf_tok = (os.environ.get("CLOUDFLARE_API_TOKEN") or "").strip()
    if cf_acc and cf_tok:
        try:
            cf_payload = json.dumps({"prompt": en_prompt, "steps": 4}).encode("utf-8")
            req_cf = urllib.request.Request(
                f"https://api.cloudflare.com/client/v4/accounts/{cf_acc}/ai/run/@cf/black-forest-labs/flux-1-schnell",
                data=cf_payload,
                headers={
                    "Authorization": f"Bearer {cf_tok}",
                    "Content-Type": "application/json",
                    "User-Agent": "LihuaGuardSanctuary/2.0"
                },
                method="POST"
            )
            with urllib.request.urlopen(req_cf, timeout=30) as r_cf:
                cf_data = json.loads(r_cf.read().decode("utf-8"))
            b64_img = (cf_data.get("result") or {}).get("image")
            if b64_img:
                import base64
                blob = base64.b64decode(b64_img)
                fname_jpg = f"Lihua_Art_{ts}.jpg"
                with open(os.path.join(GENERATED_DIR, fname_jpg), "wb") as out_f:
                    out_f.write(blob)
                print(f"[IMG-GEN OK] Cloudflare FLUX selesai -> {fname_jpg} ({len(blob)} bytes)", flush=True)
                return [{
                    "name": fname_jpg,
                    "prompt": en_prompt,
                    "url": f"http://localhost:8081/generated/{fname_jpg}"
                }], True
        except Exception as cf_exc:
            print(f"[IMG-GEN WARN] Cloudflare skip: {cf_exc}", flush=True)

    # Jalur 3: AI Horde (k_euler, 8 steps, 256x256 -> hemat work budget agar lolos 0 kudos)
    horde_key = (os.environ.get("HORDE_API_KEY") or "0000000000").strip()
    horde_headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "apikey": horde_key,
        "Client-Agent": "LihuaGuardSanctuary:2.0:admin@local",
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
    }

    try:
        submit_payload = json.dumps({
            "prompt": f"{en_prompt} ### blurry, low quality, distorted, watermark, text",
            "params": {
                "sampler_name": "k_euler",
                "cfg_scale": 6.5,
                "steps": 8,
                "width": 256,
                "height": 256,
                "n": 1
            },
            "nsfw": False,
            "censor_nsfw": True,
            "r2": True,
            "shared": False,
            "slow_workers": False
        }).encode("utf-8")

        req_sub = urllib.request.Request(
            "https://aihorde.net/api/v2/generate/async",
            data=submit_payload,
            headers=horde_headers,
            method="POST"
        )
        with urllib.request.urlopen(req_sub, timeout=25) as r_sub:
            sub_data = json.loads(r_sub.read().decode("utf-8"))
        job_id = sub_data.get("id")
        if job_id:
            print(f"[IMG-GEN] AI Horde Job ID: {job_id}", flush=True)
            for step_i in range(45):
                time.sleep(2.5)
                try:
                    req_chk = urllib.request.Request(
                        f"https://aihorde.net/api/v2/generate/check/{job_id}",
                        headers=horde_headers
                    )
                    with urllib.request.urlopen(req_chk, timeout=15) as r_chk:
                        chk = json.loads(r_chk.read().decode("utf-8"))
                    if step_i % 4 == 0:
                        print(f"[IMG-GEN] Antrean AI Horde: wait={chk.get('wait_time', '?')}s, queue={chk.get('queue_position', '?')}", flush=True)
                    if chk.get("done"):
                        break
                except Exception:
                    pass

            req_res = urllib.request.Request(
                f"https://aihorde.net/api/v2/generate/status/{job_id}",
                headers=horde_headers
            )
            with urllib.request.urlopen(req_res, timeout=20) as r_res:
                res_data = json.loads(r_res.read().decode("utf-8"))
            gens = res_data.get("generations") or []
            if gens and gens[0].get("img"):
                img_source = gens[0]["img"]
                if img_source.startswith("http"):
                    req_dl = urllib.request.Request(img_source, headers={"User-Agent": horde_headers["User-Agent"]})
                    with urllib.request.urlopen(req_dl, timeout=30) as r_dl:
                        blob = r_dl.read()
                else:
                    import base64
                    blob = base64.b64decode(img_source)
                if blob and len(blob) > 2048:
                    with open(fpath, "wb") as out_f:
                        out_f.write(blob)
                    print(f"[IMG-GEN OK] AI Horde selesai -> {fname} ({len(blob)} bytes)", flush=True)
                    return [{
                        "name": fname,
                        "prompt": en_prompt,
                        "url": f"http://localhost:8081/generated/{fname}"
                    }], True
    except urllib.error.HTTPError as he:
        err_body = he.read().decode("utf-8", errors="ignore")
        print(f"[IMG-GEN HTTP {he.code}] {err_body[:250]}", flush=True)
    except Exception as exc:
        print(f"[IMG-GEN ERR] AI Horde: {exc}", flush=True)

    return [], True


def _clean_pdf_markdown(text):
    t = str(text or "").strip()
    if re.fullmatch(r"#{1,6}", t) or re.fullmatch(r"[\|\-:\s]+", t):
        return ""
    t = re.sub(r"^#{1,6}\s*", "", t)
    t = re.sub(r"\*\*(.+?)\*\*", r"\1", t)
    t = re.sub(r"\*(.+?)\*", r"\1", t)
    t = t.replace("`", "").replace("$", "")
    t = t.replace("\\times", "x").replace("\\cdot", ".").replace("·", ".")
    # Ubah tanda aksen di depan ekspresi/huruf seperti 'A atau '(A.B) menjadi A' atau (A.B)'
    t = re.sub(r"'\(([^()]+)\)", r"(\1)'", t)
    t = re.sub(r"'([A-Za-z])", r"\1'", t)
    return t.strip()

def _normalize_indonesian_typos(text: str) -> str:
    t = (text or "").strip()
    if not t:
        return t
    typo_map = {
        r"\bbanya\s+nya\b": "bahasnya",
        r"\bbanyanya\b": "bahasnya",
        r"\bngmng\b": "ngomong",
        r"\bbangt\b": "banget",
        r"\bbgt\b": "banget",
        r"\bknp\b": "kenapa",
        r"\bkwnpa\b": "kenapa",
        r"\bgmn\b": "gimana",
        r"\bgmna\b": "gimana",
        r"\bkpn\b": "kapan",
        r"\bblm\b": "belum",
        r"\bsdh\b": "sudah",
        r"\budh\b": "sudah",
        r"\btrus\b": "terus",
        r"\btrs\b": "terus",
        r"\bkrn\b": "karena",
        r"\bkarna\b": "karena",
        r"\byg\b": "yang",
        r"\bdg\b": "dengan",
        r"\bdgn\b": "dengan",
        r"\bsm\b": "sama",
        r"\btdk\b": "tidak",
        r"\bgk\b": "gak",
        r"\bga\b": "gak",
        r"\baja\b": "saja",
        r"\bdoang\b": "saja",
        r"\bkayyanya\b": "kayaknya",
        r"\bkek\b": "kayak",
        r"\bmasik\b": "masih",
        r"\bcobak\b": "coba",
        r"\bsung\b": "langsung"
    }
    norm = t
    for pat, rep in typo_map.items():
        norm = re.sub(pat, rep, norm, flags=re.IGNORECASE)
    if norm.lower() != t.lower():
        return f"{t} [maksud yang dipahami: {norm}]"
    return t

def _maybe_trigger_rf_calibration(user_msg: str) -> str:
    low = (user_msg or "").lower()
    if any(k in low for k in ["kalibrasi", "baseline", "reset radar", "ruangan kosong", "rekam kosong"]):
        if any(k in low for k in ["mulai", "jalankan", "aktifkan", "reset", "ya", "oke", "gas", "mulai sekarang"]):
            try:
                req = urllib.request.Request(
                    "http://127.0.0.1:8082/scenario",
                    data=json.dumps({"scenario": "ruangan_kosong", "reset_baseline": True}).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST"
                )
                with urllib.request.urlopen(req, timeout=2.0) as resp:
                    if resp.status == 200:
                        return "\n[AKSI SISTEM NYATA BERHASIL: Mode kalibrasi baseline 'ruangan_kosong' telah diaktifkan pada rf_wifi_sensor.py (port 8082) dan buffer baseline lama telah di-reset.]"
            except Exception as exc:
                return f"\n[AKSI SISTEM GAGAL: Gagal menghubungi sensor RF di port 8082 ({exc}).]"
    return ""

def _maybe_run_network_speedtest(user_msg: str) -> str:
    low = (user_msg or "").lower()
    triggers = ["speedtest", "speed test", "kecepatan jaringan", "kecepatan internet", "tes jaringan", "cek ping", "tes internet", "bandwidth"]
    if not any(t in low for t in triggers):
        return ""
    try:
        # 1. Ukur Ping (rata-rata 3x HTTP HEAD ke Cloudflare)
        pings = []
        for _ in range(3):
            t0 = time.perf_counter()
            req = urllib.request.Request(
                "https://speed.cloudflare.com/__down?bytes=0",
                headers={"User-Agent": "LihuaNetProbe/1.0"}
            )
            with urllib.request.urlopen(req, timeout=5) as r:
                r.read()
            pings.append((time.perf_counter() - t0) * 1000.0)
        ping_ms = round(min(pings), 1)

        # 2. Ukur Download (10 MB dari speed.cloudflare.com)
        dl_bytes = 10_000_000
        t_dl0 = time.perf_counter()
        req_dl = urllib.request.Request(
            f"https://speed.cloudflare.com/__down?bytes={dl_bytes}",
            headers={"User-Agent": "LihuaNetProbe/1.0"}
        )
        with urllib.request.urlopen(req_dl, timeout=15) as r_dl:
            actual_dl = len(r_dl.read())
        dl_sec = max(0.001, time.perf_counter() - t_dl0)
        dl_mbps = round((actual_dl * 8.0) / (dl_sec * 1_000_000.0), 2)

        # 3. Ukur Upload (2 MB ke speed.cloudflare.com)
        ul_payload = b"0" * 2_000_000
        t_ul0 = time.perf_counter()
        req_ul = urllib.request.Request(
            "https://speed.cloudflare.com/__up",
            data=ul_payload,
            headers={"Content-Type": "application/octet-stream", "User-Agent": "LihuaNetProbe/1.0"},
            method="POST"
        )
        with urllib.request.urlopen(req_ul, timeout=15) as r_ul:
            r_ul.read()
        ul_sec = max(0.001, time.perf_counter() - t_ul0)
        ul_mbps = round((len(ul_payload) * 8.0) / (ul_sec * 1_000_000.0), 2)

        return (
            f"\n[HASIL ALAT SISTEM - SPEEDTEST NYATA (Cloudflare Endpoint): "
            f"Ping={ping_ms} ms | Download={dl_mbps} Mbps | Upload={ul_mbps} Mbps. "
            f"Sampaikan angka persis ini kepada Tuan tanpa mengubah atau menambah angka lain.]"
        )
    except Exception as exc:
        return f"\n[HASIL ALAT SISTEM - SPEEDTEST GAGAL: Tidak dapat menjangkau server uji kecepatan ({exc}). Sampaikan kegagalan ini secara jujur.]"

KB_FILE = "/home/rehan/lihua-rust/data/lihua_knowledge_base.json"

def _load_knowledge_base():
    try:
        if os.path.exists(KB_FILE):
            with open(KB_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, list):
                    return data
    except Exception:
        pass
    return []

def _save_knowledge_entry(topic: str, summary: str, sources: list):
    os.makedirs(os.path.dirname(KB_FILE), exist_ok=True)
    kb = _load_knowledge_base()
    entry = {
        "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        "topic": topic,
        "summary": summary,
        "sources": sources
    }
    kb.append(entry)
    kb = kb[-50:]  # simpan 50 topik riset terakhir
    with open(KB_FILE, "w", encoding="utf-8") as f:
        json.dump(kb, f, ensure_ascii=False, indent=2)

def _real_web_search(query: str, max_results: int = 4) -> list:
    """Mencari informasi nyata dari DuckDuckGo Lite dan Wikipedia API."""
    results = []
    q_clean = re.sub(r"\s+", " ", (query or "")).strip()
    if not q_clean:
        return results

    # 1. Cari lewat DuckDuckGo Lite (HTML)
    try:
        ddg_data = urllib.parse.urlencode({"q": q_clean}).encode("utf-8")
        req = urllib.request.Request(
            "https://lite.duckduckgo.com/lite/",
            data=ddg_data,
            headers={
                "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36",
                "Content-Type": "application/x-www-form-urlencoded"
            },
            method="POST"
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            html_txt = resp.read().decode("utf-8", errors="ignore")

        links = re.findall(r'<a[^>]+class="result-link"[^>]+href="([^"]+)"[^>]*>(.*?)</a>', html_txt, flags=re.S | re.I)
        snippets = re.findall(r'<td[^>]+class="result-snippet"[^>]*>(.*?)</td>', html_txt, flags=re.S | re.I)

        for idx, (href, raw_title) in enumerate(links[:max_results]):
            title = re.sub(r"<[^>]+>", "", raw_title).strip()
            snip = re.sub(r"<[^>]+>", "", snippets[idx]).strip() if idx < len(snippets) else ""
            snip = re.sub(r"\s+", " ", snip)
            if title and href.startswith("http"):
                results.append({"title": title, "url": href, "snippet": snip})
    except Exception as exc:
        print(f"[WEB SEARCH DDG WARN] {exc}", flush=True)

    # 2. Lengkapi dengan ringkasan Wikipedia (ID & EN)
    for lang in ("id", "en"):
        if len(results) >= max_results + 2:
            break
        try:
            api_url = (
                f"https://{lang}.wikipedia.org/w/api.php?action=query&list=search"
                f"&srsearch={urllib.parse.quote(q_clean)}&srlimit=2&format=json"
            )
            req_w = urllib.request.Request(api_url, headers={"User-Agent": "LihuaKnowledgeBot/1.0"})
            with urllib.request.urlopen(req_w, timeout=6) as rw:
                wdata = json.loads(rw.read().decode("utf-8"))
            for item in (wdata.get("query") or {}).get("search", []):
                w_title = item.get("title", "")
                w_snip = re.sub(r"<[^>]+>", "", item.get("snippet", "")).strip()
                w_url = f"https://{lang}.wikipedia.org/wiki/{urllib.parse.quote(w_title.replace(' ', '_'))}"
                if w_title and not any(r["url"] == w_url for r in results):
                    results.append({"title": f"Wikipedia ({lang.upper()}): {w_title}", "url": w_url, "snippet": w_snip})
        except Exception:
            pass

    return results[:max_results]

def _maybe_web_research_and_learn(user_msg: str) -> str:
    low = (user_msg or "").lower()
    # Bersihkan tag normalisasi jika ada
    clean_msg = re.sub(r"\[maksud yang dipahami:.*?\]", "", user_msg).strip()

    # Cek jika user menanyakan hasil belajar sebelumnya
    if any(k in low for k in ["apa yang kamu pelajari", "apa yg kamu pelajari", "apa aja yg kamu pelajarin", "hasil belajar", "sudah belajar apa", "udah sampek mana"]):
        kb = _load_knowledge_base()
        if not kb:
            return "\n[MEMORI BELAJAR KOSONG: Belum ada sesi pencarian internet yang tersimpan. Beri tahu Tuan dengan jujur bahwa kamu belum mencari apa pun di internet dan minta topik spesifik untuk dicari.]"
        recent = kb[-3:]
        lines = ["\n[CATATAN BELAJAR NYATA DARI INTERNET (TERSIMPAN DI DISK):"]
        for item in recent:
            src_str = ", ".join(s.get("url", "") for s in item.get("sources", [])[:2])
            lines.append(f"- ({item['timestamp']}) Topik '{item['topic']}': {item['summary']} | Sumber: {src_str}")
        lines.append("Sampaikan hanya catatan nyata di atas beserta URL sumbernya kepada Tuan.]")
        return "\n".join(lines)

    # Deteksi perintah mencari / mempelajari sesuatu dari internet
    search_triggers = [
        "cari di internet", "search di internet", "seerc di internet", "cariin di internet",
        "pelajari tentang", "belajar tentang", "riset tentang", "cari informasi",
        "cari berita", "browsing", "googling", "cek di internet", "cari tahu tentang"
    ]
    if not any(t in low for t in search_triggers):
        return ""

    # Ekstrak topik inti pencarian
    topic = re.sub(
        r"^(lihua[,\s]*)?(tolong\s+|coba\s+|bantu\s+)?(cari|search|seerc|cariin|pelajari|belajar|riset|cek|cari tahu)(\s+di\s+internet|\s+informasi|\s+berita|\s+tentang|\s+soal)*\s*",
        "",
        clean_msg,
        flags=re.I
    ).strip(" ?!.")
    if len(topic) < 3:
        topic = clean_msg

    hits = _real_web_search(topic, max_results=4)
    if not hits:
        return f"\n[HASIL PENCARIAN INTERNET GAGAL untuk '{topic}': Tidak ada hasil atau koneksi internet terputus. Sampaikan secara jujur kepada Tuan.]"

    digest_parts = []
    for i, h in enumerate(hits, 1):
        digest_parts.append(f"{i}. {h['title']} ({h['url']}): {h['snippet']}")
    digest_text = " | ".join(digest_parts)
    _save_knowledge_entry(topic, digest_text[:900], hits)

    return (
        f"\n[HASIL PENCARIAN INTERNET NYATA UNTUK '{topic}' (SUDAH DISIMPAN KE MEMORI BELAJAR):\n"
        + "\n".join(digest_parts)
        + "\nJelaskan isi temuan di atas kepada Tuan secara jelas dan sertakan link sumber aslinya.]"
    )

def _trim_for_history(txt: str, max_len: int = 900) -> str:
    t = (txt or "").strip()
    if len(t) <= max_len:
        return t
    return t[:max_len] + "... [teks panjang diringkas otomatis untuk menjaga kapasitas memori]"

import base64, io

def _extract_uploaded_doc_text(filename: str, b64_data: str) -> str:
    raw_b64 = b64_data.split(",", 1)[-1] if "," in b64_data else b64_data
    raw_bytes = base64.b64decode(raw_b64)
    ext = os.path.splitext(filename or "")[1].lower()
    if ext in (".txt", ".md", ".csv", ".json", ".py", ".rs", ".log"):
        return raw_bytes.decode("utf-8", errors="ignore")
    if ext == ".docx":
        import docx
        d = docx.Document(io.BytesIO(raw_bytes))
        parts = [p.text for p in d.paragraphs if p.text.strip()]
        for tbl in d.tables:
            for row in tbl.rows:
                parts.append(" | ".join(c.text.strip() for c in row.cells))
        return "\n".join(parts)
    if ext == ".pdf":
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(raw_bytes))
        return "\n".join((page.extract_text() or "") for page in reader.pages)
    return ""

class LihuaVoiceHandler(BaseHTTPRequestHandler):
    def _send_cors(self, status=200, content_type="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")

    def do_OPTIONS(self):
        self._send_cors(204)
        self.end_headers()

    def do_GET(self):
        if self.path.startswith("/generated/"):
            fname = os.path.basename(self.path.split("?", 1)[0])
            fpath = os.path.join(GENERATED_DIR, fname)
            if fname and os.path.isfile(fpath):
                with open(fpath, "rb") as fp:
                    blob = fp.read()
                is_img = fname.lower().endswith((".jpg", ".jpeg", ".png", ".webp"))
                ctype = (
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                    if fname.endswith(".docx") else
                    "application/pdf" if fname.endswith(".pdf") else
                    "image/jpeg" if fname.lower().endswith((".jpg", ".jpeg")) else
                    "image/png" if fname.lower().endswith(".png") else
                    "image/webp" if fname.lower().endswith(".webp") else
                    "application/octet-stream"
                )
                disp = "inline" if is_img else f'attachment; filename="{fname}"'
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Disposition", disp)
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Content-Length", str(len(blob)))
                self.end_headers()
                self.wfile.write(blob)
            else:
                self._send_cors(404)
                self.end_headers()
            return
        if self.path.startswith("/detections") or self.path.startswith("/radar"):
            payload = {"ok": True, "detections": _collect_radar_detections()}
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path.startswith("/status"):
            payload = {"ok": True, "service": "lihua_voice_bridge", "detections_count": len(_collect_radar_detections())}
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return

        if self.path == "/memory":
            body = json.dumps({
                "facts": MEMORY_STORE["facts"],
                "count": len(MEMORY_STORE["facts"]),
                "ollama_models": list_ollama_models()
            }).encode("utf-8")
            self._send_cors(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self._send_cors(404)
            self.end_headers()

    def do_POST(self):
        if self.path.startswith("/tts"):
            length = int(self.headers.get("Content-Length", "0") or "0")
            raw = self.rfile.read(length).decode("utf-8", errors="ignore") if length > 0 else "{}"
            try:
                data = json.loads(raw)
            except Exception:
                data = {}
            txt = data.get("text") or data.get("speech_zh") or data.get("message") or ""
            try:
                mp3_bytes = _synth_xiaoxiao_mp3(txt)
                self.send_response(200)
                self.send_header("Content-Type", "audio/mpeg")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Content-Length", str(len(mp3_bytes)))
                self.end_headers()
                self.wfile.write(mp3_bytes)
            except Exception as exc:
                err_b = json.dumps({"ok": False, "error": str(exc)}).encode("utf-8")
                self.send_response(500)
                self.send_header("Content-Type", "application/json")
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Content-Length", str(len(err_b)))
                self.end_headers()
                self.wfile.write(err_b)
            return

        length = int(self.headers.get("Content-Length", 0))
        raw_body = self.rfile.read(length) if length > 0 else b"{}"
        data = json.loads(raw_body.decode("utf-8", errors="ignore"))

        if self.path == "/locate":
            lat, lon = data.get("lat"), data.get("lon")
            source = data.get("source", "GPS-Sensor")
            place_name = reverse_geocode_osm(lat, lon) if (lat is not None and lon is not None) else ""
            if lat is None or lon is None:
                ip_loc = get_ip_fallback_location()
                if ip_loc:
                    lat, lon, source = ip_loc["lat"], ip_loc["lon"], ip_loc["source"]
                    place_name = ", ".join(p for p in [ip_loc.get("city"), ip_loc.get("region"), ip_loc.get("country")] if p)
            res = json.dumps({
                "lat": round(float(lat), 6) if lat is not None else None,
                "lon": round(float(lon), 6) if lon is not None else None,
                "place": place_name or "Lokasi Terdeteksi",
                "source": source
            }).encode("utf-8")
            self._send_cors(200)
            self.send_header("Content-Length", str(len(res)))
            self.end_headers()
            self.wfile.write(res)
            return

        if self.path == "/speak":
            text_zh = clean_for_speech(data.get("text", "主人，梨花随时为您服务。"))
            voice = data.get("voice", "zh-CN-XiaoxiaoNeural")
            rate, pitch = pick_expressive_prosody(text_zh, data.get("threatLevel", "Safe"))
            try:
                mp3_bytes = asyncio.run(synthesize_xiaoxiao_mp3(text_zh, voice, rate, pitch))
                self._send_cors(200, "audio/mpeg")
                self.send_header("Content-Length", str(len(mp3_bytes)))
                self.end_headers()
                self.wfile.write(mp3_bytes)
            except Exception as e:
                err = json.dumps({"error": str(e)}).encode("utf-8")
                self._send_cors(500)
                self.send_header("Content-Length", str(len(err)))
                self.end_headers()
                self.wfile.write(err)
            return

        if self.path == "/chat":
            user_msg = data.get("message", "").strip()
            image_data_url = (data.get("image") or "").strip()
            ctx = data.get("context", {})
            loc = ctx.get("location", {})

            loc_str = (
                f"Koordinat Tuan: Lat {loc.get('lat')}, Lon {loc.get('lon')} ({loc.get('place', '-')})"
                if loc.get("lat") is not None else "Koordinat Tuan: Belum dikunci"
            )
            telemetry_str = (
                f"[Telemetri Radar: Status={ctx.get('threatLevel','Safe')}, TuanTerdeteksi={ctx.get('ownerPresent',False)}, "
                f"OrangKamera={ctx.get('camPeople',0)}, RFBlindSpot={ctx.get('rfBlindSpot',0)}, WiFi={ctx.get('ssid','Unknown')}]\n"
                f"[{loc_str}]\n[{build_relevant_memory_block(user_msg)}]"
            )

            rf_live = {}
            try:
                if os.path.exists("/home/rehan/lihua-rust/data/rf_detections.json"):
                    with open("/home/rehan/lihua-rust/data/rf_detections.json", "r", encoding="utf-8") as rf_f:
                        rf_live = json.load(rf_f)
            except Exception:
                rf_live = {}

            live_ssid = rf_live.get("ssid") or ctx.get("ssid", "HUAWEI-5G-D5pY")
            live_sig = rf_live.get("signal_pct", 100)
            live_var = rf_live.get("variance", 0.0)
            live_tgts = len(rf_live.get("targets", [])) if isinstance(rf_live.get("targets"), list) else 0

            low_q = user_msg.lower()
            doc_instruction = ""
            generated_images, img_requested = maybe_generate_images(user_msg, has_uploaded_image=bool(image_data_url))
            if img_requested and generated_images:
                doc_instruction += (
                    f"\n[STATUS GENERATE GAMBAR: BERHASIL. File gambar '{generated_images[0]['name']}' dengan konsep '{generated_images[0]['prompt']}' "
                    "SUDAH tampil otomatis di kartu balasan chat. Jelaskan gambar tersebut secara singkat dan antusias kepada Tuan.]"
                )
            elif img_requested and not generated_images:
                doc_instruction += (
                    "\n[STATUS GENERATE GAMBAR: ANTREAN PENUH / TIMEOUT. Server generator gambar publik sedang sibuk sehingga gambar belum terunduh. "
                    "Beri tahu Tuan secara jujur dan sopan bahwa antrean server gambar sedang penuh, dan sarankan untuk mencoba kirim ulang dalam beberapa saat.]"
                )
            if any(k in low_q for k in ["word", ".docx", "docx", "pdf", ".pdf", "laporan", "dokumen"]):
                doc_instruction = (
                    "\n[INSTRUKSI WAJIB EKSPOR DOKUMEN: Sistem backend Lihua SUDAH terhubung langsung dengan mesin pembuat file Word (.docx) dan PDF (.pdf). "
                    "DILARANG KERAS menolak atau berkata 'tidak memiliki fitur membuat/mengirim file'. "
                    "Tugasmu adalah langsung menulis isi laporan secara lengkap, profesional, dengan pemisah baris baru (\\n\\n) antar paragraf, subjudul eksplisit (## Ringkasan, ## Detail Teknis, ## Rekomendasi, ## Kesimpulan), serta daftar poin (- ) atau bernomor (1. ) yang terpisah tiap baris, "
                    "karena sistem otomatis membungkus jawabanmu menjadi file Word & PDF untuk diunduh Tuan.]"
                )

            telemetry_str = (
                f"[Telemetri Radar Live: Status={ctx.get('threatLevel','Safe')}, WiFi={live_ssid}, "
                f"Sinyal={live_sig}%, VarianceRF={live_var}, TargetTerdeteksi={live_tgts}]\n"
                f"[{loc_str}]\n[{build_relevant_memory_block(user_msg)}]{doc_instruction}"
            )
            knowledge_block, news_sources, clean_titles, ddg_fact = gather_realtime_knowledge(user_msg, loc.get("place", ""))
            sys_context = f"{telemetry_str}\n[{knowledge_block}]"

            reply_id, reply_zh, topic, fact = None, None, "", ""
            engine_used = "OSS Strict"

            try:
                if image_data_url.startswith("data:image/"):
                    reply_id, reply_zh, topic, fact, engine_used = _call_vision_analysis(user_msg, image_data_url, sys_context)
                else:
                    reply_id, reply_zh, topic, fact, engine_used = ask_cloud_api_key(user_msg, sys_context)
            except Exception as _e:
                print(f"[CLOUD ERR] {_e}", flush=True)
                reply_id, reply_zh, topic, fact = build_last_resort_reply(user_msg, clean_titles, ddg_fact)
                engine_used = "Last-Resort Fallback"

            learned_summary = ""
            if fact:
                exists = any(f.get("fact", "").lower() == fact.lower() for f in MEMORY_STORE["facts"])
                if not exists:
                    MEMORY_STORE["facts"].append({"topic": topic or "umum", "fact": fact})
                learned_summary = f"[{topic or 'umum'}] {fact}"

            MEMORY_STORE["history"].append({"role": "user", "content": _trim_for_history(user_msg, 1200)})
            MEMORY_STORE["history"].append({"role": "assistant", "content": f"ID: {reply_id}\nZH: {reply_zh}"})
            save_memory(MEMORY_STORE)

            print(f"[CHAT] Engine={engine_used} | Topic={topic or '-'} | Learned={bool(learned_summary)}", flush=True)

            generated_files = maybe_generate_documents(user_msg, reply_id or "", topic or "")


            res_body = json.dumps({
                "reply_id": reply_id,
                "speech_zh": clean_for_speech(reply_zh),
                "learned": learned_summary,
                "topic": topic,
                "memory_count": len(MEMORY_STORE["facts"]),
                "sources": news_sources,
                "engine": engine_used,
                "files": generated_files,
                "images": generated_images
            }).encode("utf-8")
            self._send_cors(200)
            self.send_header("Content-Length", str(len(res_body)))
            self.end_headers()
            self.wfile.write(res_body)

    def log_message(self, format, *args):
        pass


MODEL_CACHE = {
    "updated_at": 0.0,
    "groq": [],
    "openrouter": [],
    "ollama": [],
}
MODEL_CACHE_TTL = 300.0
_MODEL_REFRESH_LOCK = threading.Lock()

PREFERRED_OPEN_SOURCE = {
    "coding": [
        "qwen/qwen3-coder",
        "qwen2.5-coder",
        "deepseek-r1",
        "deepseek/deepseek-r1",
        "deepseek/deepseek-chat",
        "qwen/qwen3.8-27b",
        "openai/gpt-oss-120b",
    ],
    "reasoning": [
        "deepseek-r1",
        "deepseek/deepseek-r1",
        "openai/gpt-oss-120b",
        "qwen/qwen3.8-27b",
        "llama-3.3-70b-versatile",
        "meta-llama/llama-3.3-70b-instruct",
    ],
    "general": [
        "qwen/qwen3.8-27b",
        "openai/gpt-oss-120b",
        "llama-3.3-70b-versatile",
        "meta-llama/llama-3.3-70b-instruct",
        "openai/gpt-oss-20b",
        "qwen2.5",
    ],
}

def classify_query_intent(user_msg):
    low = (user_msg or "").lower()
    code_tokens = (
        "```", "def ", "fn ", "struct ", "impl ", "python", "rust", "javascript",
        "typescript", "sql", "bash", "curl", "traceback", "syntaxerror", "compile",
        "bug", "error", "kode", "skrip", "script", "refactor", "regex"
    )
    if any(tok in low for tok in code_tokens):
        return "coding"

    deep_tokens = (
        "analisis", "bandingkan", "arsitektur", "mengapa", "bagaimana cara kerja",
        "jelaskan secara mendalam", "trade-off", "strategi", "evaluasi", "riset"
    )
    if any(tok in low for tok in deep_tokens) or len(low.split()) > 28:
        return "reasoning"

    return "general"

def _fetch_json_list_models(url, headers=None, timeout=6):
    req_headers = {"User-Agent": "Mozilla/5.0"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    if isinstance(payload, dict):
        if isinstance(payload.get("data"), list):
            return [str(m.get("id", "")).strip() for m in payload["data"] if isinstance(m, dict) and m.get("id")]
        if isinstance(payload.get("models"), list):
            names = []
            for m in payload["models"]:
                if isinstance(m, dict):
                    nm = str(m.get("name") or m.get("model") or "").strip()
                    if nm:
                        names.append(nm)
            return names
    return []

def refresh_active_models(force=False):
    now = time.time()
    if not force and (now - MODEL_CACHE["updated_at"]) < MODEL_CACHE_TTL:
        return MODEL_CACHE

    if not _MODEL_REFRESH_LOCK.acquire(blocking=False):
        return MODEL_CACHE

    try:
        groq_key = (os.environ.get("GROQ_API_KEY") or os.environ.get("LIHUA_API_KEY") or "").strip()
        if groq_key and groq_key.startswith("gsk_"):
            try:
                MODEL_CACHE["groq"] = _fetch_json_list_models(
                    "https://api.groq.com/openai/v1/models",
                    {"Authorization": f"Bearer {groq_key}"},
                )
            except Exception as e:
                print(f"[MODEL-PROBE GROQ WARN] {e}", flush=True)

        or_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
        if or_key:
            try:
                MODEL_CACHE["openrouter"] = _fetch_json_list_models(
                    "https://openrouter.ai/api/v1/models",
                    {"Authorization": f"Bearer {or_key}"},
                )
            except Exception as e:
                print(f"[MODEL-PROBE OPENROUTER WARN] {e}", flush=True)

        ollama_base = (os.environ.get("OLLAMA_URL") or "http://127.0.0.1:11434").rstrip("/")
        try:
            MODEL_CACHE["ollama"] = _fetch_json_list_models(f"{ollama_base}/api/tags", timeout=3)
        except Exception:
            MODEL_CACHE["ollama"] = []

        MODEL_CACHE["updated_at"] = time.time()
        print(
            f"[MODEL-PROBE] Aktif -> Groq:{len(MODEL_CACHE['groq'])}, "
            f"OpenRouter:{len(MODEL_CACHE['openrouter'])}, Ollama:{len(MODEL_CACHE['ollama'])}",
            flush=True,
        )
    finally:
        _MODEL_REFRESH_LOCK.release()

    return MODEL_CACHE

def refresh_active_models_bg(force=False):
    threading.Thread(target=refresh_active_models, kwargs={"force": force}, daemon=True).start()

def _rank_available_models(available_ids, intent, limit=3):
    prefs = PREFERRED_OPEN_SOURCE.get(intent, PREFERRED_OPEN_SOURCE["general"])
    chosen = []
    seen = set()

    for pref in prefs:
        for avail in available_ids:
            avail_low = avail.lower()
            pref_low = pref.lower()
            if (pref_low == avail_low or pref_low in avail_low) and avail not in seen:
                seen.add(avail)
                chosen.append(avail)
                if len(chosen) >= limit:
                    return chosen

    for avail in available_ids:
        low = avail.lower()
        if any(skip in low for skip in ("whisper", "tts", "embedding", "guard", "safeguard")):
            continue
        if avail not in seen:
            seen.add(avail)
            chosen.append(avail)
            if len(chosen) >= limit:
                break

    return chosen

def _call_openai_compat_chat(base_url, api_key, model_name, provider_label, full_sys, user_msg):
    msgs = [{"role": "system", "content": full_sys}]
    for item in MEMORY_STORE.get("history", [])[-10:]:
        role = item.get("role", "user")
        txt = str(item.get("content", "")).strip()
        if not txt:
            continue
        if role == "assistant":
            m_id = re.search(r"(?:^|\n)\s*ID:\s*(.+?)(?=\n\s*ZH:|$)", txt, flags=re.S | re.I)
            txt = m_id.group(1).strip() if m_id else txt
        msgs.append({"role": "assistant" if role == "assistant" else "user", "content": txt})
    msgs.append({"role": "user", "content": _trim_for_history(user_msg, 1200)})

    payload = json.dumps({
        "model": model_name,
        "messages": msgs,
        "temperature": 0.72,
        "max_tokens": 4096,
    }).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "LihuaGuardSanctuary/2.0",
    }
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"
    req = urllib.request.Request(
        f"{base_url}/chat/completions",
        data=payload,
        headers=headers,
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    raw = data["choices"][0]["message"]["content"].strip()
    raw = re.sub(r"<think>.*?</think>", "", raw, flags=re.S | re.I).strip()
    r_id, r_zh, top, fct = parse_structured_response(raw, user_msg)
    return r_id, r_zh, top, fct, f"{provider_label} ({model_name})"

def _call_gemini_chat(gemini_key, full_sys, user_msg):
    history_contents = []
    for item in MEMORY_STORE["history"][-8:]:
        role = item.get("role", "user")
        txt = str(item.get("content", "")).strip()
        if not txt:
            continue
        gem_role = "model" if role == "assistant" else "user"
        history_contents.append({"role": gem_role, "parts": [{"text": txt}]})
    history_contents.append({"role": "user", "parts": [{"text": user_msg}]})

    last_err = None
    for g_model in ("gemini-3.5-flash-lite", "gemini-4-hydrogen"):
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{g_model}:generateContent"
        payload = json.dumps({
            "system_instruction": {"parts": [{"text": full_sys}]},
            "contents": history_contents,
            "generationConfig": {"temperature": 0.7}
        }).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=payload,
            headers={
                "Content-Type": "application/json",
                "x-goog-api-key": gemini_key,
                "User-Agent": "Mozilla/5.0"
            },
            method="POST"
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                cands = data.get("candidates") or []
                parts = ((cands[0].get("content") or {}).get("parts") or []) if cands else []
                raw = "".join(p.get("text", "") for p in parts if isinstance(p, dict)).strip()
                raw = re.sub(r"<think>.*?</think>", "", raw, flags=re.S | re.I).strip()
                if not raw:
                    continue
                r_id, r_zh, top, fct = parse_structured_response(raw, user_msg)
                return r_id, r_zh, top, fct, f"Gemini Fallback ({g_model})"
        except urllib.error.HTTPError as he:
            body = he.read().decode("utf-8", errors="ignore")
            print(f"[GEMINI HTTP {he.code} {g_model}] {body[:200]}", flush=True)
            last_err = he
            if he.code in (400, 404, 429, 500, 503):
                continue
            raise
    if last_err is not None:
        raise last_err
    raise RuntimeError("Semua model Gemini gagal merespons")

def _is_rate_limit_error(exc):
    if isinstance(exc, urllib.error.HTTPError) and exc.code == 429:
        return True
    msg = str(exc).lower()
    return ("429" in msg) or ("rate limit" in msg) or ("resource_exhausted" in msg) or ("quota" in msg)

def ask_cloud_api_key(user_msg, sys_context):
    cache = refresh_active_models(force=False)
    refresh_active_models_bg(force=False)

    intent = classify_query_intent(user_msg)
    full_sys = SYSTEM_PERSONA + "\n\n" + sys_context

    groq_key = (os.environ.get("GROQ_API_KEY") or os.environ.get("LIHUA_API_KEY") or "").strip()
    if groq_key and not groq_key.startswith("gsk_"):
        groq_key = ""
    or_key = os.environ.get("OPENROUTER_API_KEY", "").strip()
    ollama_base = (os.environ.get("OLLAMA_URL") or "http://127.0.0.1:11434").rstrip("/")

    gemini_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not gemini_key:
        generic_key = os.environ.get("LIHUA_API_KEY", "").strip()
        if generic_key.startswith("AIza"):
            gemini_key = generic_key

    routes = []
    if groq_key:
        groq_pool = cache.get("groq") or ["qwen/qwen3.8-27b", "openai/gpt-oss-120b", "openai/gpt-oss-20b"]
        for m in _rank_available_models(groq_pool, intent, limit=2):
            routes.append(("Groq", "https://api.groq.com/openai/v1", groq_key, m))

    if or_key and cache.get("openrouter"):
        for m in _rank_available_models(cache["openrouter"], intent, limit=2):
            routes.append(("OpenRouter", "https://openrouter.ai/api/v1", or_key, m))

    if cache.get("ollama"):
        for m in _rank_available_models(cache["ollama"], intent, limit=2):
            routes.append(("Ollama Local", f"{ollama_base}/v1", "", m))

    if not routes and not gemini_key:
        raise RuntimeError("Tidak ada penyedia LLM aktif (Groq/OpenRouter/Ollama/Gemini belum dikonfigurasi)")

    rate_limited = False
    last_err = None

    for prov_label, base_url, api_key, model_name in routes:
        try:
            print(f"[SMART-ROUTE intent={intent}] -> {prov_label}: {model_name}", flush=True)
            return _call_openai_compat_chat(base_url, api_key, model_name, prov_label, full_sys, user_msg)
        except urllib.error.HTTPError as he:
            body = he.read().decode("utf-8", errors="ignore")
            print(f"[{prov_label.upper()} HTTP {he.code} {model_name}] {body[:200]}", flush=True)
            last_err = he
            if he.code == 429:
                rate_limited = True
                continue
            if he.code in (400, 404, 500, 502, 503):
                continue
            raise
        except Exception as err:
            print(f"[{prov_label.upper()} ERR {model_name}] {err}", flush=True)
            last_err = err
            if _is_rate_limit_error(err):
                rate_limited = True
            continue

    if gemini_key:
        reason = "rate limit" if rate_limited else f"jalur open-source ({last_err})"
        print(f"[FALLBACK -> GEMINI] Beralih ke GEMINI_API_KEY karena {reason}.", flush=True)
        return _call_gemini_chat(gemini_key, full_sys, user_msg)

    if last_err is not None:
        raise last_err
    raise RuntimeError("Semua rute model gagal merespons")


def extract_and_store_memory_bg(user_msg, reply_id):
    def _worker():
        try:
            key = (os.environ.get("GROQ_API_KEY") or os.environ.get("LIHUA_API_KEY") or "").strip()
            if not key or len(user_msg.strip()) < 4:
                return
            existing = load_persistent_facts()
            prompt = (
                "Ekstrak fakta baru, preferensi pengguna, nama, proyek, tech stack, atau kebiasaan dari pesan berikut. "
                "Kembalikan HANYA array JSON berisi string singkat bahasa Indonesia. "
                "Jika tidak ada fakta atau preferensi baru yang penting untuk diingat jangka panjang, kembalikan [].\n\n"
                f"Fakta tersimpan saat ini: {json.dumps(existing[-20:], ensure_ascii=False)}\n"
                f"Pesan User: {user_msg}\n"
                f"Balasan Asisten: {reply_id}"
            )
            payload = json.dumps({
                "model": "qwen/qwen3.8-27b",
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0.1
            }).encode("utf-8")
            req = urllib.request.Request(
                "https://api.groq.com/openai/v1/chat/completions",
                data=payload,
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {key}",
                    "User-Agent": "Mozilla/5.0"
                },
                method="POST"
            )
            with urllib.request.urlopen(req, timeout=20) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                raw = data["choices"][0]["message"]["content"].strip()
                raw = re.sub(r"<think>.*?</think>", "", raw, flags=re.S | re.I).strip()
                m = re.search(r"\[.*\]", raw, flags=re.S)
                if m:
                    new_facts = json.loads(m.group(0))
                    if isinstance(new_facts, list) and new_facts:
                        save_persistent_facts(existing + new_facts)
                        print(f"[AUTO-MEM] Tersimpan {len(new_facts)} fakta baru.", flush=True)
        except Exception as e:
            print(f"[AUTO-MEM WARN] {e}", flush=True)

    threading.Thread(target=_worker, daemon=True).start()

def upsert_env_credential(env_key, env_val):
    env_path = os.path.expanduser("~/lihua-rust/.env")
    lines = []
    if os.path.exists(env_path):
        with open(env_path, "r", encoding="utf-8") as f:
            lines = f.readlines()
    updated = False
    new_lines = []
    for line in lines:
        if line.strip().startswith(f"{env_key}="):
            new_lines.append(f"{env_key}={env_val}\n")
            updated = True
        else:
            new_lines.append(line)
    if not updated:
        if new_lines and not new_lines[-1].endswith("\n"):
            new_lines.append("\n")
        new_lines.append(f"{env_key}={env_val}\n")
    with open(env_path, "w", encoding="utf-8") as f:
        f.writelines(new_lines)
    os.environ[env_key] = env_val

def handle_credential_or_onboarding(user_msg):
    msg_low = user_msg.lower()
    m_explicit = re.search(r"(?:simpan|set|pasang)\s+(?:api\s*)?(?:key|token)\s+([A-Z0-9_]{3,40})\s*[=:\s]\s*([^\s\"']+)", user_msg)
    if m_explicit:
        k_name = m_explicit.group(1).strip()
        k_val = m_explicit.group(2).strip()
        upsert_env_credential(k_name, k_val)
        masked = k_val[:6] + "..." + k_val[-4:] if len(k_val) > 12 else "***"
        return (
            f"Siap Tuan, kredensial {k_name} ({masked}) sudah Lihua simpan ke ~/lihua-rust/.env dan langsung aktif di sesi ini.",
            "主人，密钥已经为您保存到环境配置中并立即生效了。",
            "Credential Vault",
            f"Menyimpan {k_name}"
        )

    m_plat_key = re.search(r"(?:simpan|set|pasang)\s+(?:api\s*)?(?:key|token)\s+(groq|gemini|openai|github|huggingface|elevenlabs)\s*[=:\s]\s*([^\s\"']+)", msg_low)
    if m_plat_key:
        plat = m_plat_key.group(1)
        orig_match = re.search(rf"{plat}\s*[=:\s]\s*([^\s\"']+)", user_msg, flags=re.I)
        k_val = orig_match.group(1).strip() if orig_match else m_plat_key.group(2).strip()
        label, _, env_var = PLATFORM_REGISTRY[plat]
        upsert_env_credential(env_var, k_val)
        masked = k_val[:6] + "..." + k_val[-4:] if len(k_val) > 12 else "***"
        return (
            f"Berhasil Tuan! Kunci API {label} ({masked}) sudah Lihua simpan ke {env_var} di .env.",
            "主人，您的接口密钥已经自动保存成功了。",
            "Credential Vault",
            f"Menyimpan {env_var}"
        )

    if any(w in msg_low for w in ("daftar akun", "registrasi", "buat akun", "bikin akun", "ambil api key", "buat api key")):
        for slug, (label, url, env_var) in PLATFORM_REGISTRY.items():
            if slug in msg_low:
                return (
                    f"Untuk keamanan CAPTCHA dan OTP, silakan Tuan buka halaman resmi {label} di {url} untuk membuat akun dan menyalin kuncinya. "
                    f"Setelah selesai, cukup kirim pesan: 'simpan key {env_var}=KODE_KUNCI_TUAN' maka Lihua akan langsung menyimpannya otomatis ke .env.",
                    "主人，请先在官方页面完成安全验证并获取密钥，然后发给我即可自动保存。",
                    "Guided Onboarding",
                    f"Panduan registrasi {label}"
                )
        avail = ", ".join(v[0] for v in PLATFORM_REGISTRY.values())
        return (
            f"Lihua bisa memandu registrasi dan menyimpan kunci API otomatis untuk: {avail}. "
            "Sebutkan layanan mana yang ingin Tuan daftarkan, atau kirim 'simpan key NAMA_VAR=NILAI_KUNCI' untuk menyimpannya langsung.",
            "主人，请告诉我您想注册哪一项服务，我可以为您提供入口并自动保存密钥。",
            "Guided Onboarding",
            ""
        )
    return None


if __name__ == "__main__":
    available_oss = list_ollama_models()
    print(f"🌸 LIHUA MULTI-TOPIC OPEN-SOURCE BRIDGE aktif di http://localhost:{PORT}", flush=True)
    print(f"🧠 Memori tersimpan: {len(MEMORY_STORE['facts'])} catatan di {MEMORY_FILE}", flush=True)
    print(f"📦 Model Ollama terdeteksi: {available_oss if available_oss else 'Tidak ada (akan memakai jalur OSS Cloud)'}", flush=True)
    server = ThreadingHTTPServer(("0.0.0.0", PORT), LihuaVoiceHandler)
    server.serve_forever()
