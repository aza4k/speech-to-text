# AI Protokol — sud majlisi bayonnomasi yordamchisi

Kotib sud majlisi audiosini yuklaydi. Tizim:

1. audioni matnga aylantiradi (o'zbek va rus tillari, aralash bo'lsa ham);
2. gapiruvchilarni ajratadi;
3. har bir jumla va so'zni audiodagi vaqtiga bog'laydi.

Kotib matndan qidiradi (ism, raqam, "18:30"). Topilgan jumla yoki so'z ustiga bossa, audio aynan o'sha joydan boshlanadi. Kotib eshitib tekshiradi, matnni tuzatadi va bayonnoma loyihasini Word (DOCX) yoki TXT ko'rinishida yuklab oladi.

## Manzil

**https://protokol.fundev.uz**. Sertifikat Let's Encrypt'dan, certbot uni avtomatik yangilaydi. Eski `http://185.133.49.211:8090` manzili shu domenga 301 bilan yo'naltiriladi. DNS: Eskiz'da `protokol` A yozuvi → `185.133.49.211`.

## Innovatsion funksiyalar

- **Ovozdan rolni tanish.** Ishtirokchiga nom berib, ovoz tugmasini bosing: ovoz izi (ERes2Net) "Tanish ovozlar" ro'yxatiga saqlanadi. Keyingi majlislarda tizim o'sha odamni o'zi nomlaydi.
  - Moslik chegarasi 0,62, eng yaxshi profil keyingisidan kamida 0,08 ga ustun bo'lishi kerak.
  - Bitta profil bitta majlisda faqat bir kishiga beriladi.
  - Diarizatsiya bitta odamni ikkiga bo'lsa, tizim "… ovoziga o'xshaydi · birlashtirish" deb taklif qiladi.
- **Audio yaxlitligi.** Yuklashda faylning SHA-256 izi yoziladi. "Yaxlitlikni tekshirish" faylni qayta hisoblab solishtiradi. Iz bayonnoma hujjatiga ham yoziladi.
- **Audit jurnali.** Yuklash, tahrir (eski va yangi matn), tekshiruv, nom berish, birlashtirish, rekvizitlar, eksport va yaxlitlik tekshiruvi "kim, qachon" bilan saqlanadi. Ish oynasidagi "Tarix" tugmasi yoki "Tahrirlangan" belgisi orqali ko'riladi.
- **Muhim faktlar.** Vaqt, sana, summa va qonun moddalari avtomatik ajratiladi, so'z bilan aytilganlari ham. Har biri audiodagi joyiga bog'langan va DOCX ilovasida jadval sifatida chiqadi.

- **Jonli matn.** Brauzerda yozayotganda matn 1–3 soniya kechikish bilan ekranda chiqib boradi (o'zbek/rus belgisi bilan). Yozuv tugagach, to'liq audio odatdagidek diarizatsiya bilan aniq bayonnomaga aylantiriladi.
- **Ishonchli til aniqlash (uz/ru).** Bir nechta signal birlashtiriladi: neytral ko'p tilli model, gapiruvchining oldingi tili, matn alifbosi tekshiruvi. Shubhali bo'lakda ikkala tilda dekodlab, eng yaxshisi tanlanadi. Ruscha nutq o'zbekchaga moslangan modelga emas, kuchli ko'p tilli Whisper large-v3-turbo'ga yuboriladi ("зовут" endi "зовод" bo'lib chiqmaydi).
- **Ismlar lug'ati.** Rekvizitlardagi ismlar (sudya, kotib, sud), tanish ovozlar nomlari va yuridik atamalar modelga "hotwords" sifatida beriladi.

## Interfeys

- **Bosh sahifa:** salomlashish, yozib olish tugmasi, haftalik faollik (yozuvlar, daqiqalar, bayonnomalar) va so'nggi yozuvlar.
- **Yozib olish** (`/record`): mikrofon tanlash, taymer, jonli to'lqin, pauza va to'xtatish, keyin «Yozuvni nomlang» oynasi. Brauzer mikrofonga faqat HTTPS'da ruxsat beradi. HTTP'da telefon diktofoni yoki fayl tanlash taklif qilinadi.
- **Yozuvlar:** qidiruv, holat bo'yicha filtr, tekshiruv progressi, o'chirish va qayta ishlash.
- **Ish oynasi:** to'lqin shaklidagi pleyer, gapiruvchilar chizig'i, qidiruv, tahrirlash, tekshirish, ishtirokchilarni nomlash va birlashtirish, DOCX/TXT eksport.
- **Qidiruv** (`/search`): barcha majlislar bo'yicha qidiradi. Natija bosilganda ish oynasi aynan o'sha so'zdan ochiladi.
- **Sozlamalar:** profil, parolni o'zgartirish, standart til va gapiruvchilar soni, sessiya.
- **Bildirishnomalar:** qayta ishlash tugagani yoki xato bergani haqida.

## Arxitektura

```
Brauzer ──► nginx :8090 ──► gunicorn 127.0.0.1:18090 (Django + DRF + React build)
                                   │  SQLite (WAL)
                                   ▼
                         worker (manage.py run_worker)
                         ├─ sherpa-onnx: gapiruvchilarni ajratish (pyannote seg 3.0 + ERes2Net)
                         ├─ faster-whisper uz: OvozifyLabs/whisper-small-uz-v1, CPU int8
                         ├─ faster-whisper ru: whisper-large-v3-turbo (ruscha bo'laklar)
                         └─ til aniqlovchi: whisper-base (neytral LID)

Brauzer (jonli) ──PCM 16 kHz, ~1 s bo'laklar──► /api/live/ ──► live (manage.py run_live)
                                                                  └─ Silero VAD → jumlalar → stt.py
```

- `backend/`: Django loyihasi (`config`) va `protocol` ilovasi.
  - `pipeline.py`: audio → diarizatsiya → bo'laklar → `stt.py` → jumlalar.
  - `stt.py`: modellar, til aniqlash (ko'p signal + ikki tilda dekodlash), til bo'yicha model marshruti, hotwords.
  - `live.py` + `run_live`: jonli rejim (VAD bilan jumlalarga ajratish, qoralama va yakuniy matn).
  - `textnorm.py`: qidiruv uchun normallashtirish. "o'n sakkiz o'ttiz" va "восемнадцать тридцать" `18 30` ga aylanadi, shuning uchun "18:30" so'rovi ularni ham topadi.
  - `export.py`: bayonnoma loyihasi (DOCX/TXT). Tekshirilmagan jumlalar shu hujjatda belgilanadi.
- `frontend/`: React (Vite). `npm run build` → `frontend/dist`, uni Django (WhiteNoise) beradi.
- `models/`: STT (uz, ru), til aniqlovchi va diarizatsiya modellari (~2,7 GB).
- `data/`: baza, yuklangan audio, loglar, `credentials.txt`.
- `deploy/`: nginx konfiguratsiyasi.

## O'rnatish (noldan)

Kerak bo'ladi: Linux, Python 3.12+, Node.js 20+, ffmpeg. GPU shart emas, hammasi CPU'da ishlaydi.

```bash
git clone https://github.com/aza4k/speech-to-text.git ai-protokol && cd ai-protokol
python3 -m venv venv && ./venv/bin/pip install -r backend/requirements.txt
./tools/download_models.sh                     # ~1 GB modellar
cp .env.example .env                            # kerak bo'lsa tahrirlang
(cd frontend && npm ci && npx vite build)
./venv/bin/python backend/manage.py migrate
./venv/bin/python backend/manage.py collectstatic --noinput
./venv/bin/python backend/manage.py createsuperuser
./run.sh start                                  # http://127.0.0.1:18090
```

Testlar: `cd backend && ../venv/bin/python manage.py test protocol`

## Ishga tushirish (root kerak emas)

```bash
./run.sh start      # gunicorn (127.0.0.1:18090) + worker + jonli rejim
./run.sh status
./run.sh logs
./run.sh stop
```

Production'da (8090) systemd ishlatiladi: `systemctl restart ai-protokol-web ai-protokol-worker ai-protokol-live`.
Jonli rejim uchun yangi servis: `deploy/ai-protokol-live.service` ni `/etc/systemd/system/` ga ko'chirib, `systemctl enable --now ai-protokol-live` qiling. Yangi jadval uchun `manage.py migrate` ham kerak.
Frontend o'zgarsa: `cd frontend && npx vite build`, keyin **albatta** `ai-protokol-web` servisini qayta ishga tushiring. WhiteNoise yangi fayllarni faqat ishga tushganda ko'radi.

## Ochiq portga chiqarish (bir marta, root bilan)

`deploy/nginx-ai-protokol.conf` faylini `/etc/nginx/sites-available/ai-protokol` ga ko'chiring va `sites-enabled` ga symlink qiling. Keyin `nginx -t && systemctl reload nginx` bilan tekshirib yuklang va `ufw allow 8090/tcp` bilan portni oching. Server qayta yuklanganda ham ishlashi uchun `run.sh` o'rniga systemd servislaridan foydalaning (`User=cl_projects`, `EnvironmentFile=.env`).

## Sozlamalar (`.env`)

- `AIP_STT_THREADS=4`: bu serverda 8 oqim boshqa servislar bilan raqobatlashib sekinlashadi, 4 ta optimal.
- `AIP_STT_BEAM=1`: tezroq. 5 qilinsa biroz aniqroq, lekin ~2 baravar sekin.
- `AIP_DIAR_THRESHOLD=0.6`: kattaroq qiymat kamroq gapiruvchi beradi.
- `AIP_MAX_UPLOAD_MB=500`.

## O'lchangan natijalar (shu serverda, CPU)

- **STT aniqligi (FLEURS dev, 10 tadan gap):** o'zbek tilida WER ≈ 14%, rus tilida WER ≈ 17%.
- **Tezlik:** 81 soniyalik aralash uz/ru yozuv taxminan 95–105 soniyada tayyor bo'ladi (real vaqtga yaqin).
- **Diarizatsiya:** 4 gapiruvchili 57 soniyalik test faylida 4 gapiruvchini to'g'ri topdi.

## Qidiruv imkoniyatlari

- **Vaqt va raqamlar.** "18:30" so'rovi matnda "18:30", "1830", "18 30", "o'n sakkiz o'ttiz" yoki "восемнадцать тридцать" deb yozilgan jumlalarni topadi. Audiodagi 18:30 ga o'tish tugmasi ham chiqadi.
- **Kirill va lotin yozuvi.** "Семён" so'rovi `semyon` ni, "Раҳимов" so'rovi `rahimov` ni topadi.
- **STT xatolari.** Ismdagi 1–2 harf xatosiga chidaydi: "Rahimov" so'rovi `rahmov` ni topadi.
- **Qo'shimchalar.** "guvoh" so'rovi `guvohning` ni ham topadi.

## Demo

- `demo/sud_majlisi_demo.mp3` — 65 soniyalik sahnalashtirilgan majlis: 5 kishi, o'zbek va rus tillari, ichida "18:30", ismlar va sanalar bor. TTS bilan yaratilgan: o'zbekcha qism Meta MMS-TTS (CC-BY-NC, faqat notijorat), ruscha qism Piper. Skript: `tools/make_demo.py`.
- `demo/bayonnoma_demo.docx` — shu yozuvdan olingan bayonnoma loyihasi.
- Testlar: `cd backend && ../venv/bin/python manage.py test protocol`.

## Cheklovlar

- Natija bayonnoma emas, **loyiha**. Kotib audio bilan tekshirishi shart.
- Shovqinli zal yoki bir vaqtda gapirish aniqlikni pasaytiradi.
- Jonli matn — tezkor ko'rinish (gapiruvchilar ajratilmaydi). Rasmiy loyiha to'liq yozuvdan tayyorlanadi.
- CPU'da large-v3-turbo sekinroq: ruscha ko'p bo'lsa GPU tavsiya etiladi yoki jonli rejim uchun `AIP_LIVE_STT_MODEL_RU` ga kichikroq model bering.
