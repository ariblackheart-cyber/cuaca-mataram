"""Rekam prakiraan cuaca BMKG untuk 10 lokasi Lombok.

Sumber: API publik BMKG, https://www.bmkg.go.id/publik/cuaca/{kode_adm4}
(alamat lama api.bmkg.go.id/publik/prakiraan-cuaca dialihkan ke sini).

- data/bmkg/lokasi_bmkg.json    : kode adm4 (desa/kelurahan) BMKG per lokasi.
                                  Kalau belum ada, dicari otomatis dari API BMKG
                                  dengan mencocokkan nama desa.
- data/bmkg/bmkg-YYYY-MM.csv    : arsip bulanan, data mentah BMKG per prakiraan
                                  (suhu, kelembapan, angin, awan, jarak pandang, kondisi).
                                  Satu baris per (waktu ambil, lokasi, jam prakiraan).
- data/bmkg/terakhir/<kode>.json: jawaban mentah terakhir per lokasi.

Pengambilan yang isinya sama persis dengan sebelumnya tidak ditulis ulang.
Suhu terasa tidak disimpan; dihitung saat ditampilkan.

Hanya memakai pustaka standar Python.
"""
import csv
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

WITA = timezone(timedelta(hours=8))
API = "https://www.bmkg.go.id/publik/cuaca/"
UA = "cuaca-mataram/1.0 (+https://github.com/ariblackheart-cyber/cuaca-mataram)"

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIR = os.path.join(ROOT, "data", "bmkg")
LOKASI_JSON = os.path.join(DIR, "lokasi_bmkg.json")
JEJAK = os.path.join(DIR, "_jejak.json")

# Lokasi yang direkam: kode lokasi repo, nama, kabupaten (adm2), nama desa yang dicari (urutan prioritas),
# dan kode adm4 yang sudah diketahui (kalau ada, tidak perlu dicari).
TARGET = [
    ("mataram",     "Mataram",     "52.71", ["Mataram Timur"],                    "52.71.02.1002"),
    ("praya",       "Praya",       "52.02", ["Praya"],                            "52.02.01.1001"),
    ("kuta",        "Kuta",        "52.02", ["Kuta"],                             None),
    ("selong",      "Selong",      "52.03", ["Selong", "Selong Kota"],            None),
    ("pringgabaya", "Pringgabaya", "52.03", ["Pringgabaya"],                      None),
    ("sembalun",    "Sembalun",    "52.03", ["Sembalun Lawang", "Sembalun"],      None),
    ("sambelia",    "Sambelia",    "52.03", ["Sambalia", "Sambelia"],             "52.03.10.2003"),  # BMKG menulis "Sambalia"
    ("bayan",       "Bayan",       "52.08", ["Bayan"],                            None),
    ("tanjung",     "Tanjung",     "52.08", ["Tanjung"],                          None),
    ("sekotong",    "Sekotong",    "52.01", ["Sekotong Tengah", "Sekotong"],      None),
]
# kecamatan tempat desa itu berada (nama kecamatan BMKG), untuk mempersempit pencarian
KECAMATAN = {
    "kuta": ["Pujut"], "selong": ["Selong"], "pringgabaya": ["Pringgabaya"],
    "sembalun": ["Sembalun"], "sambelia": ["Sambelia"], "bayan": ["Bayan"],
    "tanjung": ["Tanjung"], "sekotong": ["Sekotong", "Sekotong Tengah"],
}

KOLOM = [
    "waktu_ambil_wita", "lokasi", "kode_adm4", "desa", "kecamatan",
    "analysis_date", "local_datetime", "utc_datetime",
    "t", "hu", "ws", "wd_deg", "wd", "wd_to", "tcc", "vs", "vs_text",
    "weather", "weather_desc", "weather_desc_en", "time_index",
]


def get(kode, quiet=False):
    """Ambil prakiraan satu kode adm4. Hasil dict JSON, atau None kalau kode tidak ada."""
    req = urllib.request.Request(API + kode, headers={"Accept": "application/json", "User-Agent": UA})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=40) as r:
                txt = r.read().decode("utf-8", "replace")
            d = json.loads(txt)
            if isinstance(d, dict) and d.get("data"):
                return d, txt
            return None, txt
        except urllib.error.HTTPError as e:
            if e.code in (400, 404):
                return None, ""
            if not quiet:
                print(f"::warning::HTTP {e.code} untuk {kode} (percobaan {attempt + 1})", flush=True)
            time.sleep(10 * (attempt + 1))
        except Exception as e:  # timeout, koneksi, JSON rusak
            if not quiet:
                print(f"::warning::{type(e).__name__} untuk {kode}: {e} (percobaan {attempt + 1})", flush=True)
            time.sleep(10 * (attempt + 1))
    return None, ""


def lokasi_of(d):
    return d.get("lokasi") or (d.get("data") or [{}])[0].get("lokasi") or {}


def norm(s):
    return " ".join(str(s or "").lower().replace("kelurahan", "").replace("desa", "").split())


_KEC = {}


def daftar_kecamatan(kab):
    """Peta kode kecamatan -> nama (dinormalkan) untuk satu kabupaten, dipindai sekali saja."""
    if kab in _KEC:
        return _KEC[kab]
    hasil, kosong = {}, 0
    for k in range(1, 31):
        kec = f"{kab}.{k:02d}"
        for desa in ("2001", "1001", "2002"):
            d, _ = get(f"{kec}.{desa}", quiet=True)
            time.sleep(1.2)
            if d:
                hasil[kec] = norm(lokasi_of(d).get("kecamatan"))
                break
        kosong = 0 if kec in hasil else kosong + 1
        if kosong >= 6 and k > 12:
            break
    print(f"  {kab}: {len(hasil)} kecamatan ditemukan", flush=True)
    _KEC[kab] = hasil
    return hasil


def cari_kode(kab, nama_desa, nama_kec):
    """Cari kode adm4 di kabupaten `kab` yang nama desanya cocok. Memindai kecamatan dulu, lalu desa."""
    print(f"Mencari {nama_desa[0]} di {kab} ...", flush=True)
    kec_cocok = [kec for kec, nk in daftar_kecamatan(kab).items() if any(norm(x) == nk for x in nama_kec)]
    if not kec_cocok:
        print(f"::warning::Kecamatan {nama_kec} tidak ditemukan di {kab}", flush=True)
        return None
    terbaca = []
    for kec in kec_cocok:
        kosong = 0
        for awal in (1000, 2000):
            for n in range(1, 41):
                kode = f"{kec}.{awal + n}"
                d, _ = get(kode, quiet=True)
                time.sleep(1.2)
                if not d:
                    kosong += 1
                    if kosong >= 10:
                        break
                    continue
                kosong = 0
                nd = norm(lokasi_of(d).get("desa"))
                terbaca.append(f"{kode}={lokasi_of(d).get('desa')}")
                for target in nama_desa:
                    if nd == norm(target):
                        print(f"  ketemu: {kode} = {lokasi_of(d).get('desa')}, {lokasi_of(d).get('kecamatan')}", flush=True)
                        return kode
            kosong = 0
    print(f"::warning::Desa {nama_desa} tidak ditemukan. Yang terbaca: {', '.join(terbaca) or '-'}", flush=True)
    return None


def muat_lokasi():
    data = {}
    if os.path.exists(LOKASI_JSON):
        with open(LOKASI_JSON, encoding="utf-8") as f:
            data = {x["lokasi"]: x for x in json.load(f).get("lokasi", [])}
    berubah = False
    for kode_lok, nama, kab, desa, kode in TARGET:
        if kode_lok in data and data[kode_lok].get("kode_adm4"):
            continue
        if not kode:
            kode = cari_kode(kab, desa, KECAMATAN.get(kode_lok, []))
        if kode:
            data[kode_lok] = {"lokasi": kode_lok, "nama": nama, "kode_adm4": kode}
            berubah = True
    if berubah:
        os.makedirs(DIR, exist_ok=True)
        urut = [data[t[0]] for t in TARGET if t[0] in data]
        with open(LOKASI_JSON, "w", encoding="utf-8") as f:
            json.dump({"sumber": API + "{kode_adm4}", "lokasi": urut}, f, ensure_ascii=False, indent=2)
    return [data[t[0]] for t in TARGET if t[0] in data]


def main():
    os.makedirs(os.path.join(DIR, "terakhir"), exist_ok=True)
    lokasi = muat_lokasi()
    jejak = {}
    if os.path.exists(JEJAK):
        with open(JEJAK, encoding="utf-8") as f:
            jejak = json.load(f)

    now = datetime.now(WITA)
    waktu = now.strftime("%Y-%m-%d %H:%M")
    arsip = os.path.join(DIR, f"bmkg-{now:%Y-%m}.csv")
    baru, sama, gagal, total = 0, 0, [], 0
    rows = []

    for i, lok in enumerate(lokasi):
        if i:
            time.sleep(3)
        d, txt = get(lok["kode_adm4"])
        if not d:
            gagal.append(lok["nama"])
            print(f"::warning::Gagal mengambil {lok['nama']} ({lok['kode_adm4']})", flush=True)
            continue
        info = lokasi_of(d)
        entri = [e for hari in (d["data"][0].get("cuaca") or []) for e in (hari or []) if isinstance(e, dict) and e.get("local_datetime")]
        if not entri:
            gagal.append(lok["nama"])
            continue
        with open(os.path.join(DIR, "terakhir", lok["kode_adm4"] + ".json"), "w", encoding="utf-8") as f:
            f.write(txt)
        sidik = hashlib.md5(json.dumps(entri, sort_keys=True).encode()).hexdigest()
        if jejak.get(lok["kode_adm4"]) == sidik:
            sama += 1
            continue
        for e in entri:
            r = {
                "waktu_ambil_wita": waktu, "lokasi": lok["lokasi"], "kode_adm4": lok["kode_adm4"],
                "desa": info.get("desa", ""), "kecamatan": info.get("kecamatan", ""),
            }
            for k in KOLOM[5:]:
                v = e.get(k)
                r[k] = "" if v is None else v
            rows.append(r)
        jejak[lok["kode_adm4"]] = sidik
        baru += 1
        total += len(entri)

    if rows:
        tulis_header = not os.path.exists(arsip) or os.path.getsize(arsip) == 0
        with open(arsip, "a", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=KOLOM)
            if tulis_header:
                w.writeheader()
            w.writerows(rows)
    with open(JEJAK, "w", encoding="utf-8") as f:
        json.dump(jejak, f, indent=2, sort_keys=True)

    msg = f"BMKG {waktu} WITA: {baru} lokasi baru ({total} baris), {sama} sama, {len(gagal)} gagal"
    if gagal:
        msg += " (" + ", ".join(gagal) + ")"
    print(f"::notice::{msg}", flush=True)
    if lokasi and len(gagal) == len(lokasi):
        sys.exit(1)


if __name__ == "__main__":
    main()
