<div align="center">

# 🛡️ Lihua Guard Sanctuary

**Modular Guard, Inference & Web Tester Console**

[![Rust](https://img.shields.io/badge/Core-Rust-0f172a?style=for-the-badge&logo=rust&logoColor=white)](Cargo.toml)
[![Python](https://img.shields.io/badge/ML%20%26%20Tools-Python-0f172a?style=for-the-badge&logo=python&logoColor=white)](tools)
[![Docker](https://img.shields.io/badge/Deploy-Docker-0f172a?style=for-the-badge&logo=docker&logoColor=white)](docker-compose.yml)
[![Status](https://img.shields.io/badge/Web%20Tester-Active-10b981?style=for-the-badge)](apps)

---

*Antarmuka terpadu untuk mengelola core engine, model, serta pengujian real-time melalui **Lihua Web Tester**.*

</div>

---

## ✨ Ringkasan Arsitektur

| Lapisan | Komponen | Peran |
| :--- | :--- | :--- |
| **Core Engine** | `crates/`, `src/`, `Cargo.toml` | Layanan utama berbasis Rust untuk performa tinggi & manajemen sistem. |
| **Web Tester** | `apps/` | Antarmuka web untuk *testing*, inspeksi respons, dan pemantauan status. |
| **Model & Lib** | `models/`, `lib/` | Penyimpanan bobot model serta pustaka pendukung. |
| **Automation** | `tools/`, `start_lihua.sh`, `stop_lihua.sh` | Skrip bantu untuk menjalankan, menghentikan, dan mengelola layanan. |
| **Container** | `Dockerfile`, `docker-compose.yml` | Konfigurasi *build* dan *deployment* terisolasi. |

---

## 📂 Struktur Proyek

```text
Lihua-Guard-Sanctuary/
├── apps/                 # Antarmuka web (Lihua Web Tester)
├── crates/               # Modul / crate Rust
├── lib/                  # Pustaka pendukung
├── models/               # Aset & bobot model
├── src/                  # Source code utama
├── tools/                # Utilitas & skrip tambahan
├── data/                 # Direktori data lokal
├── Cargo.toml            # Manifest workspace Rust
├── Dockerfile            # Image build
├── docker-compose.yml    # Orkestrasi container
├── start_lihua.sh        # Jalankan layanan Lihua
└── stop_lihua.sh         # Hentikan layanan Lihua
```

---

## 🚀 Quick Start

### 1. Clone & Siapkan Environment
```bash
git clone [https://github.com/yumel-kall/Lihua-Guard-Sanctuary.git](https://github.com/yumel-kall/Lihua-Guard-Sanctuary.git)
cd Lihua-Guard-Sanctuary
```

Pastikan file `.env` sudah disiapkan secara lokal dan **tidak** ikut di-commit ke Git (sudah diamankan di `.gitignore`).

### 2. Jalankan via Script
```bash
chmod +x start_lihua.sh stop_lihua.sh
./start_lihua.sh
```

Untuk menghentikan seluruh layanan:
```bash
./stop_lihua.sh
```

### 3. Jalankan via Docker
```bash
docker compose up -d --build
```

---

## 🧪 Lihua Web Tester

Setelah layanan aktif, buka antarmuka **Web Tester** lewat browser di port lokal yang dikonfigurasi pada `apps/` atau `docker-compose.yml` (`http://localhost:<PORT>`).

---

## 🔐 Keamanan & Catatan

- File sensitif seperti `.env`, folder *virtual environment* (`.venv`), dan artefak *build* (`target/`) dikecualikan melalui `.gitignore`.
- Jangan unggah API key, token, atau dataset lokal berukuran besar langsung ke repository.

<div align="center">

<sub><b>Lihua Guard Sanctuary</b> · Built by <a href="https://github.com/yumel-kall">yumel-kall</a></sub>

</div>
