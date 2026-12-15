# Yangilanishlar va o'zgarishlar hisoboti (CHANGELOG)

Ushbu hujjat **Protokol** platformasining avvalgi versiyasi (`origin/main` `6786d7a` / `origin/test` `c6f406d`) bilan solishtirganda hozirgi versiyada qilingan barcha yangilanishlar, innovatsiyalar va tuzatilgan muammolarni jamlagan.

---

## 1. Avvalgi versiya va Yangi versiya taqqoslanishi

| Yo'nalish | Avvalgi versiya | Yangi versiya |
|---|---|---|
| **Nutqni tanish (STT)** | Faqat lokal CPU modellari (`faster-whisper`), imlo va ismlarda xatoliklar ko'p, rus/o'zbek tillari almashib ketishi | **Ikki bosqichli kontekstli tizim** (`gemini_stt.py` + `stt.py` zaxira): xom nutq + audioni qayta eshitib yuridik imlo va F.I.Sh. tuzatish |
| **O'zbek va rus tillari** | O'zbekcha audioga ruscha/bengalcha so'zlar aralashishi, ruscha/o'zbekcha alifbo buzilishi | `auto` / `uz` / `ru` rejimida sof o'zbek (lotin) va sof rus (kirill) yozuvi, begona alifbolarni tozalash (`sanitize_bilingual_text`) |
| **Gapiruvchilarni ajratish** | Bitta gapiruvchini 2–3 kishiga bo'lib yuborish, 1 so'zlik sakrashlar | `diarization_mode="speaker"` + `ERes2Net` ovoz izi klasterlash (`merge_similar_speakers`) + sakrashlarni tekislash (`smooth_speaker_glitches`) |
| **Jonli rejim (Live)** | Yangi qo'shilgan, `application/octet-stream` da 415 xato, til almashuvi | `RawAudioParser` tuzatilgan, o'zbek/rus yuridik lug'at (`custom_vocabulary`), real vaqtda `UZ`/`RU` teglari bilan chiqarish |
| **Audio pleyer** | MPEG-2 `24 kHz` MP3 (`-write_xing 0`), 80% dan keyin sakraganda oxiriga tushib ketish | **Fast-start M4A (`AAC-LC`, `moov` jadvali boshida)**, `audio/mp4`, `?v=` kesh yangilash, `pendingSeekRef` va chegara himoyasi |
| **Word (DOCX) bayonnoma** | Texnik jadval, `(loyiha)`, `[00:01:23]` vaqtlar, `[tekshirilmagan]`, `MUHIM MA'LUMOTLAR`, dasturiy eslatma | **Rasmiy sud shabloni**: Times New Roman **14 pt**, 1.5 qator oralig'i, A4 (`3.0 / 1.5 sm`), kirish prozasi, imzo bloki, **0 ta AI/texnik iz** |
| **Samaradorlik statistikasi** | Faqat umumiy sonlar (`haftalik yozuv/daqiqa`), ishlov tezligi o'lchanmasdi | Alohida **`/stats`** sahifasi va **Django `/admin/`**: bosqichlar vaqti, jonli taymer, **80 so'z/daq** kotib mezoni bo'yicha aniq tezlik |
| **Avtomatik testlar** | Boshlang'ich API testlar | **50 ta unit test** (`manage.py test protocol` — barchasi `OK`) |

---

## 2. Asosiy yangilanishlar va innovatsiyalar

### 2.1 Ikki bosqichli yuqori aniqlikdagi nutq tanish va yuridik tahrir
- **1-bosqich — Asl audioni yo'qotishsiz tanish va gapiruvchilarni birga ajratish** ([backend/protocol/gemini_stt.py](backend/protocol/gemini_stt.py), [pipeline.py](backend/protocol/pipeline.py)):
  - 15 MB gacha bo'lgan asl audio fayl to'g'ridan-to'g'ri, 15 MB dan katta fayllar esa **Files API** (`prepare_audio_input`) orqali qayta siqmasdan (16 kHz ga tushirmasdan) yuboriladi va ishlovdan keyin avtomatik tozalanadi.
  - 24 daqiqagacha bo'lgan majlislar bitta yaxlit oynada (`plan_windows`) so'zma-so'z vaqt belgilari va gapiruvchi ID lari bilan olinadi; undan uzunlari esa oynalararo ovoz izi bo'yicha (`_reconcile_window_speakers`) birlashtiriladi.
- **2-bosqich — Audioni qayta eshitib imlo, F.I.Sh. va yuridik atamalarni tuzatish** (`refine_utterances`):
  - Har bir ~6 daqiqalik (45 jumlalik) bo'lak parallel oqimda (`ThreadPoolExecutor`) asl audio bilan birga qayta tekshiriladi.
  - Majlis boshidagi kirish qismidan (`opening_context`, masalan, raislik etuvchi e'lon qilgan da'vogar, javobgar, advokat va prokuror F.I.Sh. lari) barcha keyingi bo'laklarda ismlar imlosi uchun tayanch sifatida foydalaniladi.
  - Yuridik atamalar (masalan, *«xalq tili qarori» → «hal qiluv qarori»*, *«davogar» → «da'vogar»* yoki ruscha *истец, ответчик, ходатайство, постановление*) to'g'rilanadi.
- **O'zbek + rus ikki tilli boshqaruv (`auto` / `uz` / `ru`)**:
  - `effective_lang_codes` foydalanuvchi tanlagan tilga qarab (`["uz-UZ"]`, `["ru-RU"]` yoki `["uz-UZ", "ru-RU"]`) ishlaydi.
  - `sanitize_bilingual_text` ruscha nutqni kirillda, o'zbekcha nutqni esa lotinda (`o', g', sh, ch`) saqlaydi, begona alifbolarni olib tashlaydi va tinish belgilaridan keyingi bo'shliqlarni tuzatadi.

### 2.2 Jonli rejim (Real-time stenogramma)
- [backend/protocol/gemini_live.py](backend/protocol/gemini_live.py), [live.py](backend/protocol/live.py), [run_live.py](backend/protocol/management/commands/run_live.py), [frontend/src/live.js](frontend/src/live.js), [Record.jsx](frontend/src/pages/Record.jsx):
  - Yozib olish paytida 16 kHz PCM audio oqimi bo'laklab uzatiladi va matn darhol ekranda (`UZ` / `RU` teglari bilan) paydo bo'ladi.
  - O'zbek va rus yuridik atamalari hamda ish rekvizitlaridagi ismlar jonli lug'at (`custom_vocabulary`) sifatida ulanadi.

### 2.3 Gapiruvchilarni ajratish optimizatsiyasi
- [backend/protocol/pipeline.py](backend/protocol/pipeline.py), [voice.py](backend/protocol/voice.py):
  - `merge_similar_speakers`: diarizatsiya bitta odamni ikki klasterga ajratib yuborgan holatlarda `ERes2Net` ovoz izi bo'yicha avtomatik birlashtiradi va 30 s dan uzun audiolarda qisqa (ghost) klasterlarni yaqin gapiruvchiga qo'shadi.
  - `smooth_speaker_glitches`: pauzasiz kelgan 0.35 s dan qisqa tasodifiy 1 so'zlik sakrashlarni qo'shni gapiruvchiga tekislaydi.

### 2.4 Samaradorlik va tezlik statistikasi tizimi
- [backend/protocol/metrics.py](backend/protocol/metrics.py), [models.py](backend/protocol/models.py), migratsiya [0005_processing_metrics.py](backend/protocol/migrations/0005_processing_metrics.py), [services.py](backend/protocol/services.py):
  - Har bir yozuv uchun `processing_started_at` va bosqichlar kesimidagi aniq soniyalar (`stage_timings`: audio tayyorlash, o'qish, nutq va gapiruvchilar, imlo va tahrir, ovoz izlari, bazaga saqlash) bazaga yoziladi.
  - **Haqiqiy kotib mezoni (`AIP_HUMAN_WPM = 80` so'z/daq):** sun'iy koeffitsientlar o'rniga kotibning o'rtacha `80 so'z/daqiqa` yozish tezligi (kamida audio davomiyligicha tinglash vaqti bilan: `max(duration, word_count * 60 / 80)`) asosida solishtiriladi.
- **Alohida statistika sahifasi (`/stats`) va Django Admin (`/admin/`):**
  - [frontend/src/pages/Stats.jsx](frontend/src/pages/Stats.jsx): jarayondagi yozuvlar uchun jonli soniyamer, umumiy tezlik KPI lari, vizual solishtirish shkalasi va har bir audio bo'yicha to'liq jadval.
  - [backend/protocol/admin.py](backend/protocol/admin.py): `/admin/` ro'yxatida audio uzunligi, ishlov vaqti, gapiruvchilar, jumlalar, real vaqtdan tezlik, kotibdan necha baravar tezligi va tejalgan vaqt ustunlari qo'shildi.

### 2.5 Rasmiy sud bayonnomasi shabloni (DOCX va TXT eksport)
- [backend/protocol/export.py](backend/protocol/export.py):
  - Butun hujjat **Times New Roman, 14 pt** shrifti (`w:rFonts` bilan), **1.5 qator oralig'i**, `1.25 sm` xatboshi, ikki chetidan tekislangan (`JUSTIFY`) va **A4** (`3.0 sm` chap / `1.5 sm` o'ng / `2.0 sm` yuqori-pastki hoshiya) standartida shakllantiriladi.
  - 2-betdan boshlab pastki o'rtada sahifa raqami (`PAGE` maydoni) chiqadi.
  - O'zbekcha (`SUD MAJLISI BAYONNOMASI`) va ruscha (`ПРОТОКОЛ СУДЕБНОГО ЗАСЕДАНИЯ`) shablonlar: tepada tabiiy kirish matni, qalin va tagiga chizilgan gapiruvchi sarlavhalari, `— ` bilan boshlanadigan ravon xatboshilar (uzun nutqlar gap chegarasidan xatboshiga bo'linadi) va oxirida rasmiy imzo bloki.
  - Barcha ortiqcha va dasturiy izlar (`(loyiha)`, `[00:01:23]` vaqtlar, `[tekshirilmagan]`, `MUHIM MA'LUMOTLAR`, `SHA-256`, `Tayyorlangan vaqt`, dasturiy eslatma va `python-docx` muallif metadatasi) olib tashlandi.

### 2.6 Toza va rasmiy interfeys
- Barcha foydalanuvchiga ko'rinadigan `AI` / `Gemini` / `Protokol.ai` yorliqlari va yulduzcha ikonkalari olib tashlanib, tizim **Protokol** brendi ostiga birlashtirildi ([ui.jsx](frontend/src/components/ui.jsx), [index.html](frontend/index.html), [manifest.webmanifest](frontend/public/manifest.webmanifest), [favicon.svg](frontend/public/favicon.svg)).
- Yozuv ichidagi sahifa (`/r/:id`) ortiqcha statistikalardan tozalandi — barcha samaradorlik raqamlari faqat `/stats` va `/admin/` bo'limlarida ko'rsatiladi ([RecordingView.jsx](frontend/src/pages/RecordingView.jsx), [RecordingCard.jsx](frontend/src/components/RecordingCard.jsx), [Home.jsx](frontend/src/pages/Home.jsx)).

---

## 3. Tuzatilgan muammolar (Bug Fixes)

1. **80% dan keyin pleyer oxiriga tushib ketishi** ([pipeline.py](backend/protocol/pipeline.py), [services.py](backend/protocol/services.py), [views.py](backend/protocol/views.py), [serializers.py](backend/protocol/serializers.py), [Player.jsx](frontend/src/components/Player.jsx), [RecordingView.jsx](frontend/src/pages/RecordingView.jsx)):
   - Eski headerless MPEG-2 `24 kHz` MP3 (`-write_xing 0`) o'rniga `-movflags +faststart` bilan **`playback.m4a` (`audio/mp4`)** va `?v=<timestamp>` kesh yangilash joriy qilindi;
   - `Player.jsx` da `durationchange`, `ended`, `pendingSeekRef` va `maxDur - 0.05` chegara himoyasi qo'shildi.
2. **Fine-tuned o'zbek Whisper modelida 0 so'z qaytish xatosi** ([stt.py](backend/protocol/stt.py)):
   - `hotwords` berilganda o'zbek modeli bo'sh natija qaytargani aniqlandi — `uz_model` uchun `hotwords` o'chirildi va bo'sh natijada `hotwords`siz zaxira dekodlash qo'shildi.
3. **Jonli audio yuklashda HTTP 415 xatosi** ([views.py](backend/protocol/views.py)):
   - `application/octet-stream` turidagi xom PCM bo'laklari uchun `RawAudioParser` qo'shildi.
4. **Til almashuvi va begona alifbolar** ([gemini_stt.py](backend/protocol/gemini_stt.py)):
   - Bo'sh `language_codes` bengal/telugu/grek yozuvlari chiqarishi muammosi aniq BCP-47 ro'yxatlari va `has_foreign_script` filtri bilan bartaraf etildi.
5. **`/admin` yo'li bosh sahifaga qaytib ketishi** ([urls.py](backend/config/urls.py)):
   - Oxirida `/` bo'lmagan `/admin` so'rovini React SPA ushlab qolmasligi uchun `RedirectView` (`/admin` → `/admin/`) va qat'iy SPA regex qo'shildi.

---

## 4. Tekshiruv va real ko'rsatkichlar

- **Avtomatik testlar:** `manage.py test protocol` — **50 ta testdan 50 tasi muvaffaqiyatli (`OK`)**.
- **Real sud majlisi yozuvlarida o'lchangan natijalar (80 so'z/daq mezoni bo'yicha):**
  - ~22 daqiqalik (6 ishtirokchili, 2 243 so'zli) sud majlisi: **2 daq 14 s – 2 daq 29 s** da tayyorlandi → kotibga nisbatan **11.3× – 12.5× tezroq** (**91–92% vaqt tejaldi**).
  - ~15 daqiqalik (6 ishtirokchili, 1 423 so'zli) sud majlisi: **1 daq 48 s** da tayyorlandi → **9.9× tezroq** (**89.9% vaqt tejaldi**).
  - 85% pozitsiyada HTTP Range tekshiruvi: `HTTP 206 Partial Content`, `Content-Type: audio/mp4`.

---

## 5. Yangilangan va qo'shilgan asosiy fayllar

- **Backend:** [gemini_stt.py](backend/protocol/gemini_stt.py), [gemini_live.py](backend/protocol/gemini_live.py), [pipeline.py](backend/protocol/pipeline.py), [services.py](backend/protocol/services.py), [stt.py](backend/protocol/stt.py), [voice.py](backend/protocol/voice.py), [metrics.py](backend/protocol/metrics.py), [export.py](backend/protocol/export.py), [admin.py](backend/protocol/admin.py), [models.py](backend/protocol/models.py), [serializers.py](backend/protocol/serializers.py), [views.py](backend/protocol/views.py), [0005_processing_metrics.py](backend/protocol/migrations/0005_processing_metrics.py), [settings.py](backend/config/settings.py), [urls.py](backend/config/urls.py), [requirements.txt](backend/requirements.txt), [tests.py](backend/protocol/tests.py).
- **Frontend:** [Stats.jsx](frontend/src/pages/Stats.jsx), [RecordingView.jsx](frontend/src/pages/RecordingView.jsx), [Player.jsx](frontend/src/components/Player.jsx), [Home.jsx](frontend/src/pages/Home.jsx), [Record.jsx](frontend/src/pages/Record.jsx), [Shell.jsx](frontend/src/components/Shell.jsx), [Insights.jsx](frontend/src/components/Insights.jsx), [ui.jsx](frontend/src/components/ui.jsx), [api.js](frontend/src/api.js), [App.jsx](frontend/src/App.jsx), [styles.css](frontend/src/styles.css), [index.html](frontend/index.html), [favicon.svg](frontend/public/favicon.svg), [manifest.webmanifest](frontend/public/manifest.webmanifest).
