from django.contrib.auth.models import User
from django.test import SimpleTestCase, TestCase

from .models import Recording, Speaker, Utterance, VoiceProfile
from .pipeline import Utt, Word, capitalize_sentences, clean_punctuation, collapse_repeats, make_chunks
from .textnorm import find_matches, search_tokens


class NumberNormalizationTests(SimpleTestCase):
    def test_spoken_numbers(self):
        self.assertEqual(search_tokens("Soat o'n sakkiz o'ttizda u uyda edi"), ["soat", "18", "30", "u", "uyda", "edi"])
        self.assertEqual(search_tokens("в восемнадцать тридцать я был дома"), ["в", "18", "30", "я", "был", "дома"])
        self.assertEqual(search_tokens("ikki ming yigirma beshinchi yil"), ["2025", "yil"])
        self.assertEqual(search_tokens("bir yuz yigirma uch"), ["123"])
        self.assertEqual(search_tokens("восьми часов"), ["8", "часов"])
        self.assertEqual(search_tokens("семья"), ["семья"])  # "семь" emas


class SearchTests(SimpleTestCase):
    CASES = [
        ("men o‘sha kuni soat 1830 da uyda edim.", "18:30", True),
        ("примерно в 1830 я видела", "18:30", True),
        ("примерно в восемнадцать тридцать я видела", "18:30", True),
        ("soat o'n sakkiz o'ttizda", "1830", True),
        ("soat 18:30 da", "18.30", True),
        ("summa 183 ming", "18:30", False),
        ("buni qo‘shnim, semyon tasdiqlay oladi.", "Семён", True),
        ("javobga rahmov bahodir kelishdi", "Rahimov", True),
        ("javobga rahmov bahodir kelishdi", "Раҳимов Баходир", True),
        ("guvohning gapiga nima deysiz", "guvoh", True),
        ("keyingi majlis dekabr kuni", "декабрь", True),
        ("sud majlisi ochiq", "karimov", False),
    ]

    def test_cases(self):
        for text, q, expected in self.CASES:
            with self.subTest(q=q, text=text):
                self.assertEqual(bool(find_matches(text, q)), expected)

    def test_word_indices(self):
        self.assertEqual(find_matches("Soat o'n sakkiz o'ttizda u uyda edi", "18:30"), [(1, 3)])


class PipelineHelpersTests(SimpleTestCase):
    def test_overlapping_turns_split_in_middle(self):
        chunks = make_chunks([(36.7, 44.24, 2), (43.77, 45.45, 3), (47.15, 54.4, 3), (50, 51, 2)], 80)
        self.assertEqual(chunks, [(36.7, 44.005, 2), (44.005, 45.45, 3), (47.15, 54.4, 3)])

    def test_capitalize(self):
        u = Utt(speaker=0, start=0, end=1, words=[Word(w=x, s=0, e=0) for x in [" sud", " ochiq.", " guvoh", " keldimi?", " ha"]])
        capitalize_sentences([u])
        self.assertEqual(u.text, "Sud ochiq. Guvoh keldimi? Ha")

    def test_clean_punctuation(self):
        u = Utt(speaker=0, start=0, end=1, words=[Word(w=x, s=0, e=0) for x in [" mumkin.", " .", " ha", " ?", " yo'q"]])
        clean_punctuation([u])
        self.assertEqual(u.text, "mumkin. ha? yo'q")

    def test_collapse_repeats(self):
        class W:
            def __init__(self, w):
                self.word = w

        words = [W(x) for x in " qo'lga ko'p qo'lga ko'p qo'lga ko'p qo'yilgan".split(" ")[1:]]
        self.assertEqual([w.word for w in collapse_repeats(words)], ["qo'lga", "ko'p", "qo'yilgan"])


class SpeakerMergeTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("kotib", password="x" * 12)
        self.client.force_login(self.user)
        self.rec = Recording.objects.create(owner=self.user, title="t", original_file="x.wav", status="done")
        self.s1 = Speaker.objects.create(recording=self.rec, label="Gapiruvchi 1", name="Raislik qiluvchi", order=0)
        self.s2 = Speaker.objects.create(recording=self.rec, label="Gapiruvchi 2", order=1)
        for i, spk in enumerate([self.s1, self.s2, self.s1]):
            Utterance.objects.create(recording=self.rec, speaker=spk, index=i, start=i, end=i + 1, text="a", original_text="a")

    def test_merge(self):
        r = self.client.post(f"/api/speakers/{self.s2.pk}/merge/", {"into": self.s1.pk}, content_type="application/json")
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Speaker.objects.filter(pk=self.s2.pk).exists())
        self.assertEqual(self.rec.utterances.filter(speaker=self.s1).count(), 3)

    def test_merge_other_recording_rejected(self):
        other = Recording.objects.create(owner=self.user, title="o", original_file="y.wav")
        s3 = Speaker.objects.create(recording=other, label="Gapiruvchi 1")
        r = self.client.post(f"/api/speakers/{self.s2.pk}/merge/", {"into": s3.pk}, content_type="application/json")
        self.assertEqual(r.status_code, 400)

    def test_other_user_cannot_access(self):
        other = User.objects.create_user("boshqa", password="y" * 12)
        self.client.force_login(other)
        self.assertEqual(self.client.get(f"/api/recordings/{self.rec.pk}/").status_code, 404)
        r = self.client.patch(f"/api/utterances/{self.rec.utterances.first().pk}/", {"text": "x"}, content_type="application/json")
        self.assertEqual(r.status_code, 404)


class ApiTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("kotib", password="Parol-12345", first_name="Salamat")
        self.client.force_login(self.user)
        self.rec = Recording.objects.create(owner=self.user, title="Majlis", case_number="2-123/2026",
                                            original_file="x.wav", status="done", duration=120)
        spk = Speaker.objects.create(recording=self.rec, label="Gapiruvchi 1", name="Guvoh")
        Utterance.objects.create(recording=self.rec, speaker=spk, index=0, start=5, end=9,
                                 text="Soat o'n sakkiz o'ttizda keldim", original_text="Soat o'n sakkiz o'ttizda keldim",
                                 words=[{"w": " Soat", "s": 5.0, "e": 5.3}, {"w": " o'n", "s": 5.4, "e": 5.6},
                                        {"w": " sakkiz", "s": 5.6, "e": 6.0}, {"w": " o'ttizda", "s": 6.0, "e": 6.5},
                                        {"w": " keldim", "s": 6.6, "e": 7.0}])

    def test_stats(self):
        r = self.client.get("/api/stats/").json()
        self.assertEqual(r["week"], {"recordings": 1, "minutes": 2, "protocols": 0})

    def test_global_search_seeks_to_word(self):
        r = self.client.get("/api/search/", {"q": "18:30"}).json()
        self.assertEqual(r["total"], 1)
        self.assertEqual(r["results"][0]["seek"], 5.4)
        self.assertEqual(r["results"][0]["speaker"], "Guvoh")

    def test_export_cyrillic_filename_and_counter(self):
        Recording.objects.filter(pk=self.rec.pk).update(case_number="Иш-5")
        r = self.client.get(f"/api/recordings/{self.rec.pk}/export/", {"type": "txt"})
        self.assertEqual(r.status_code, 200)
        self.assertIn("filename*=UTF-8''", r["Content-Disposition"])
        self.rec.refresh_from_db()
        self.assertEqual(self.rec.export_count, 1)
        self.assertEqual(self.client.get("/api/stats/").json()["week"]["protocols"], 1)

    def test_cannot_delete_while_processing(self):
        Recording.objects.filter(pk=self.rec.pk).update(status="processing")
        self.assertEqual(self.client.delete(f"/api/recordings/{self.rec.pk}/").status_code, 409)

    def test_reprocess_validates(self):
        r = self.client.post(f"/api/recordings/{self.rec.pk}/reprocess/", {"language": "xx"}, content_type="application/json")
        self.assertEqual(r.status_code, 400)
        r = self.client.post(f"/api/recordings/{self.rec.pk}/reprocess/", {"num_speakers": 40}, content_type="application/json")
        self.assertEqual(r.status_code, 400)

    def test_profile_and_password(self):
        r = self.client.patch("/api/auth/me/", {"first_name": "Azamat"}, content_type="application/json")
        self.assertEqual(r.json()["first_name"], "Azamat")
        r = self.client.post("/api/auth/password/", {"old_password": "xato", "new_password": "Yangi-parol-2026"},
                             content_type="application/json")
        self.assertEqual(r.status_code, 400)
        r = self.client.post("/api/auth/password/", {"old_password": "Parol-12345", "new_password": "Yangi-parol-2026"},
                             content_type="application/json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.client.get("/api/auth/me/").status_code, 200)  # sessiya saqlanadi

    def test_list_has_counts(self):
        item = self.client.get("/api/recordings/").json()[0]
        self.assertEqual((item["utterance_count"], item["verified_count"], item["speaker_count"]), (1, 0, 1))

    def test_rejects_non_audio_upload(self):
        from django.core.files.uploadedfile import SimpleUploadedFile
        f = SimpleUploadedFile("majlis.mp3", b"bu audio emas", content_type="audio/mpeg")
        r = self.client.post("/api/recordings/", {"file": f})
        self.assertEqual(r.status_code, 400)


class FactsTests(SimpleTestCase):
    def test_extract(self):
        from .facts import extract
        val = lambda t: [(f["type"], f["value"]) for f in extract(t)]
        self.assertEqual(val("Да конечно 20 октября примерно в 1830 я видела"), [("date", "20-oktabr"), ("time", "18:30")])
        self.assertEqual(val("Keyingi majlis beshinchi dekabr kuni soat 11 da"), [("date", "5-dekabr"), ("time", "11:00")])
        self.assertEqual(val("177-moddasi bilan, zarar 5 million so‘m"), [("article", "177-modda"), ("money", "5 000 000 so'm")])
        self.assertEqual(val("согласно статье 158 ущерб 300 долларов"), [("article", "158-modda"), ("money", "300 AQSh dollari")])
        self.assertEqual(val("u 2020 yilda tug‘ilgan, 18 yoshda"), [])


class AuditVoiceTests(TestCase):
    def setUp(self):
        import tempfile
        from django.core.files.base import ContentFile
        self.tmp = tempfile.TemporaryDirectory()
        self.settings_override = self.settings(MEDIA_ROOT=self.tmp.name)
        self.settings_override.enable()
        self.user = User.objects.create_user("kotib", password="Parol-12345")
        self.client.force_login(self.user)
        self.rec = Recording(owner=self.user, title="Majlis", status="done", duration=30)
        self.rec.original_file.save("a.wav", ContentFile(b"RIFF-test-audio"), save=False)
        from .audit import file_sha256
        self.rec.sha256 = file_sha256(self.rec.original_file.path)
        self.rec.save()
        self.spk = Speaker.objects.create(recording=self.rec, label="Gapiruvchi 1", order=0,
                                          embedding=[1.0, 0.0, 0.0], voice_seconds=20)
        self.utt = Utterance.objects.create(recording=self.rec, speaker=self.spk, index=0, start=1, end=4,
                                            text="Soat 18:30 da keldim", original_text="Soat 18:30 da keldim")

    def tearDown(self):
        self.settings_override.disable()
        self.tmp.cleanup()

    def test_edit_and_verify_are_logged(self):
        self.client.patch(f"/api/utterances/{self.utt.pk}/", {"text": "Soat 18:30 da keldim."}, content_type="application/json")
        self.client.patch(f"/api/utterances/{self.utt.pk}/", {"verified": True}, content_type="application/json")
        hist = self.client.get(f"/api/recordings/{self.rec.pk}/history/").json()
        self.assertEqual([h["action"] for h in hist], ["verify", "edit_text"])
        self.assertEqual(hist[1]["before"], {"text": "Soat 18:30 da keldim"})
        self.assertEqual(hist[1]["user_name"], "kotib")

    def test_integrity(self):
        r = self.client.post(f"/api/recordings/{self.rec.pk}/integrity/").json()
        self.assertTrue(r["ok"])
        with open(self.rec.original_file.path, "ab") as f:
            f.write(b"o'zgartirildi")
        r = self.client.post(f"/api/recordings/{self.rec.pk}/integrity/").json()
        self.assertFalse(r["ok"])

    def test_facts_endpoint(self):
        r = self.client.get(f"/api/recordings/{self.rec.pk}/facts/").json()
        self.assertEqual([(f["type"], f["value"]) for f in r], [("time", "18:30")])

    def test_remember_and_match(self):
        from .services import match_voices
        r = self.client.post(f"/api/speakers/{self.spk.pk}/remember/", {"name": "Raislik qiluvchi"}, content_type="application/json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.client.get("/api/voices/").json()[0]["name"], "Raislik qiluvchi")
        VoiceProfile.objects.create(owner=self.user, name="Kotib", embedding=[0.0, 1.0, 0.0])
        voices = {0: ([0.98, 0.2, 0.0], 30), 1: ([0.95, 0.31, 0.0], 25), 2: ([0.0, 0.0, 1.0], 25)}
        m = match_voices(self.rec, voices)
        self.assertEqual(m[0][0].name, "Raislik qiluvchi")  # eng mosi oladi
        self.assertNotIn(1, m)                               # bitta profil — bitta kishi
        self.assertNotIn(2, m)                               # o'xshamagan ovoz nomlanmaydi

    def test_remember_requires_name(self):
        r = self.client.post(f"/api/speakers/{self.spk.pk}/remember/", {}, content_type="application/json")
        self.assertEqual(r.status_code, 400)


# ------------------------------------------------------------------ til aniqlash va marshrutlash

class _W:
    def __init__(self, word, start, end, probability):
        self.word, self.start, self.end, self.probability = word, start, end, probability


class _Seg:
    def __init__(self, words):
        self.words, self.no_speech_prob, self.avg_logprob = words, 0.0, -0.2


class FakeModel:
    """Whisper o'rnini bosuvchi: til ehtimoli va har bir til uchun tayyor natija."""

    def __init__(self, probs, outputs):
        self.probs, self.outputs, self.calls = probs, outputs, []

    def detect_language(self, audio=None, **kw):
        return None, None, list(self.probs.items())

    def transcribe(self, clip, language=None, hotwords=None, **kw):
        self.calls.append((language, hotwords))
        text, p = self.outputs[language]
        words = [_W(" " + t, i * 0.4, i * 0.4 + 0.3, p) for i, t in enumerate(text.split())]
        return [_Seg(words)], None


def _engine(lid=None, uz=None, ru=None, hot=None):
    from .stt import Engine
    return Engine(uz_model=uz, ru_model=ru or uz, lid_model=lid, hotwords=hot or {})


CLIP = __import__("numpy").zeros(16000 * 3, dtype="float32")


class LanguageRoutingTests(SimpleTestCase):
    def test_script_fit(self):
        from .stt import script_fit
        self.assertGreater(script_fit("Меня зовут Семён, я свидетель", "ru"), 0.9)
        self.assertLess(script_fit("Меня зовут Семён, я свидетель", "uz"), 0.2)
        self.assertEqual(script_fit("Men o'sha kuni uyda edim", "uz"), 1.0)
        self.assertLess(script_fit("Men o'sha kuni uyda edim", "ru"), 0.1)
        self.assertGreater(script_fit("Мен ўша куни уйда эдим", "uz"), 0.7)   # o'zbek kirill
        self.assertLess(script_fit("Мен ўша куни уйда эдим", "ru"), 0.7)

    def test_russian_goes_to_russian_model(self):
        """'зовут' → 'зовод' muammosi: ruscha nutq o'zbek modeliga emas, ko'p tilli modelga borishi kerak."""
        from .stt import LangContext, transcribe_clip
        uz = FakeModel({"uz": 0.6, "ru": 0.4}, {"uz": ("Меня зовод Семён", 0.55), "ru": ("Меня зовод Семён", 0.5)})
        ru = FakeModel({"uz": 0.05, "ru": 0.95}, {"ru": ("Меня зовут Семён", 0.93), "uz": ("Menya zovut semyon", 0.3)})
        res = transcribe_clip(_engine(lid=ru, uz=uz, ru=ru), CLIP, LangContext())
        self.assertEqual(res.lang, "ru")
        self.assertEqual(res.text, "Меня зовут Семён")
        self.assertEqual(uz.calls, [])   # o'zbek modeli umuman ishlatilmadi

    def test_ambiguous_decodes_both_and_picks_best(self):
        from .stt import LangContext, transcribe_clip
        uz = FakeModel({"uz": 0.5, "ru": 0.5}, {"uz": ("Guvoh o'sha kuni soat sakkizda keldi", 0.9)})
        ru = FakeModel({"uz": 0.45, "ru": 0.55}, {"ru": ("Гувох уша куни соат саккизда келди", 0.35)})
        res = transcribe_clip(_engine(lid=ru, uz=uz, ru=ru), CLIP, LangContext())
        self.assertEqual(res.lang, "uz")
        self.assertEqual(res.tried, ("ru", "uz"))

    def test_script_mismatch_triggers_second_try(self):
        """LID ishonchli 'uz' desa ham, o'zbek modeli kirillcha ruscha matn chiqarsa — rus tili sinab ko'riladi."""
        from .stt import LangContext, transcribe_clip
        uz = FakeModel({"uz": 0.97, "ru": 0.03}, {"uz": ("Я был дома в восемь часов", 0.6)})
        ru = FakeModel({"uz": 0.9, "ru": 0.1}, {"ru": ("Я был дома в восемь часов", 0.92)})
        res = transcribe_clip(_engine(lid=ru, uz=uz, ru=ru), CLIP, LangContext())
        self.assertEqual(res.lang, "ru")

    def test_forced_language(self):
        from .stt import LangContext, transcribe_clip
        uz = FakeModel({"uz": 0.1, "ru": 0.9}, {"uz": ("Sud majlisi ochiq", 0.9)})
        res = transcribe_clip(_engine(uz=uz), CLIP, LangContext(forced="uz"))
        self.assertEqual((res.lang, res.text), ("uz", "Sud majlisi ochiq"))

    def test_speaker_prior_decides_short_ambiguous_clip(self):
        from .stt import LangContext, transcribe_clip
        short = CLIP[: 16000]
        both = {"uz": ("Ha", 0.8), "ru": ("Да", 0.8)}
        m = FakeModel({"uz": 0.5, "ru": 0.5}, both)
        ctx = LangContext()
        ctx.remember(1, 0, 5, "ru", 0.95)
        res = transcribe_clip(_engine(uz=m), short, ctx, spk=1, start=5.5)
        self.assertEqual(res.lang, "ru")

    def test_hotwords_passed_per_language(self):
        from .stt import LangContext, build_vocab, transcribe_clip
        hot, _ = build_vocab(["Raximov Bahodir", "Toshkent shahar sudi"])
        self.assertIn("Raximov", hot["uz"])
        self.assertIn("подсудимый", hot["ru"])
        uz = FakeModel({"uz": 0.99, "ru": 0.01}, {"uz": ("Raximov keldi", 0.95)})
        transcribe_clip(_engine(uz=uz, hot=hot), CLIP, LangContext())
        # O'zbekchaga fine-tune qilingan model hotwords bilan bo'sh natija beradi — unga berilmaydi
        self.assertIsNone(uz.calls[0][1])


class LiveSegmentationTests(SimpleTestCase):
    def test_plan_cut(self):
        from .live import SR, plan_cut
        self.assertIsNone(plan_cut([], SR * 3))
        self.assertIsNone(plan_cut([(0, int(2.8 * SR))], 3 * SR))              # gap tugamagan
        self.assertEqual(plan_cut([(0, 2 * SR)], 3 * SR), 2 * SR + int(0.15 * SR))  # 1 s sukunat
        spans = [(0, 5 * SR), (int(5.5 * SR), 12 * SR), (int(13.2 * SR), 19 * SR)]
        cut = plan_cut(spans, 19 * SR + 100)                                    # uzun — eng katta pauzadan
        self.assertEqual(cut, (12 * SR + int(13.2 * SR)) // 2)
        self.assertEqual(plan_cut([(0, SR)], int(1.2 * SR), final=True), int(1.2 * SR))


class LiveApiTests(TestCase):
    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.override = self.settings(MEDIA_ROOT=self.tmp.name)
        self.override.enable()
        self.user = User.objects.create_user("kotib", password="Parol-12345")
        self.client.force_login(self.user)

    def tearDown(self):
        self.override.disable()
        self.tmp.cleanup()

    def _post_audio(self, sid, data, offset):
        return self.client.post(f"/api/live/{sid}/audio/?offset={offset}", data, content_type="application/octet-stream")

    def test_flow_and_offsets(self):
        s = self.client.post("/api/live/", {"language": "auto"}, content_type="application/json").json()
        sid = s["id"]
        self.assertEqual(self._post_audio(sid, b"\x01\x00" * 100, 0).json()["size"], 200)
        self.assertEqual(self._post_audio(sid, b"\x01\x00" * 100, 0).json()["size"], 200)  # takror — e'tiborsiz
        r = self._post_audio(sid, b"\x01\x00" * 10, 500)
        self.assertEqual((r.status_code, r.json()["size"]), (409, 200))          # tartib buzildi
        self.assertEqual(self._post_audio(sid, b"\x02\x00" * 50, 200).json()["size"], 300)
        from .models import LiveSession
        sess = LiveSession.objects.get(pk=sid)
        self.assertEqual(sess.pcm_path.stat().st_size, 300)
        self.assertEqual(self.client.post(f"/api/live/{sid}/finish/").json()["status"], "finishing")
        self.assertEqual(self._post_audio(sid, b"\x01\x00", 300).status_code, 409)

    def test_other_user_cannot_access(self):
        sid = self.client.post("/api/live/", {}, content_type="application/json").json()["id"]
        other = User.objects.create_user("boshqa", password="Parol-12345")
        self.client.force_login(other)
        self.assertEqual(self.client.get(f"/api/live/{sid}/").status_code, 404)
        self.assertEqual(self._post_audio(sid, b"\x00\x00", 0).status_code, 404)


class LiveProcessorTests(TestCase):
    """Jonli qayta ishlash: VAD soxtalashtiriladi, model — FakeModel."""

    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.override = self.settings(MEDIA_ROOT=self.tmp.name)
        self.override.enable()
        from .models import LiveSession
        user = User.objects.create_user("kotib", password="Parol-12345")
        self.sess = LiveSession.objects.create(owner=user)
        self.sess.work_dir.mkdir(parents=True)

    def tearDown(self):
        self.override.disable()
        self.tmp.cleanup()

    def _append(self, seconds):
        import numpy as np
        data = (np.ones(int(seconds * 16000)) * 1000).astype("<i2").tobytes()
        with open(self.sess.pcm_path, "ab") as f:
            f.write(data)
        self.sess.audio_bytes += len(data)

    def test_partial_then_final(self):
        from unittest import mock
        from . import live
        m = FakeModel({"uz": 0.95, "ru": 0.05}, {"uz": ("Sud majlisi ochiq", 0.9)})
        proc = live.LiveProcessor(_engine(uz=m))
        self._append(2.0)
        with mock.patch.object(live, "speech_spans", return_value=[(0, int(1.9 * 16000))]):
            self.assertTrue(proc.step(self.sess))                 # sukunat hali yo'q → qoralama
        self.assertEqual(self.sess.partial, "Sud majlisi ochiq")
        self.assertEqual(self.sess.segments, [])
        self._append(1.0)
        with mock.patch.object(live, "speech_spans", return_value=[(0, int(1.9 * 16000))]):
            self.assertTrue(proc.step(self.sess))                 # 1.1 s sukunat → yakuniy jumla
        self.assertEqual([s["text"] for s in self.sess.segments], ["Sud majlisi ochiq"])
        self.assertEqual(self.sess.partial, "")
        self.assertAlmostEqual(self.sess.cursor, 2.05, places=2)

    def test_finish_flushes_rest(self):
        from unittest import mock
        from . import live
        m = FakeModel({"uz": 0.95, "ru": 0.05}, {"uz": ("Tanaffus", 0.9)})
        proc = live.LiveProcessor(_engine(uz=m))
        self._append(1.0)
        self.sess.status = self.sess.Status.FINISHING
        with mock.patch.object(live, "speech_spans", return_value=[(0, 16000)]):
            proc.step(self.sess)
        self.assertEqual(self.sess.segments[-1]["text"], "Tanaffus")
        self.assertAlmostEqual(self.sess.cursor, 1.0)


class HotwordsRoutingTests(SimpleTestCase):
    """O'zbek modeli hotwords bilan bo'sh natija berardi — hotwords unga berilmasligi kerak."""

    def test_uz_model_gets_no_hotwords_and_empty_result_is_retried(self):
        from types import SimpleNamespace
        import numpy as np
        from . import stt

        calls = []

        class FakeModel:
            def __init__(self, empty_with_hotwords):
                self.empty = empty_with_hotwords

            def transcribe(self, clip, **kw):
                calls.append((self, kw.get("hotwords")))
                if kw.get("hotwords") and self.empty:
                    return iter([]), None
                w = SimpleNamespace(word=" salom", start=0.0, end=0.5, probability=0.9)
                return iter([SimpleNamespace(no_speech_prob=0.0, avg_logprob=-0.1, words=[w])]), None

        uz, ru = FakeModel(True), FakeModel(True)
        eng = stt.Engine(uz_model=uz, ru_model=ru, hotwords={"uz": "Karimov", "ru": "Karimov"})
        clip = np.zeros(16000, np.float32)
        self.assertEqual([w.w for w in stt.decode(eng, clip, "uz")], [" salom"])
        self.assertEqual(calls[-1], (uz, None))           # o'zbek modeliga hotwords berilmadi
        calls.clear()
        self.assertEqual([w.w for w in stt.decode(eng, clip, "ru")], [" salom"])
        self.assertEqual([c[1] for c in calls], ["Karimov", None])  # bo'sh natijadan keyin hotwordsiz qayta


class LiveAudioCsrfTests(TestCase):
    """Haqiqiy brauzerdagi kabi CSRF tekshiruvi yoqilgan holda: octet-stream bo'lagi 415 bermasligi kerak."""

    def test_audio_chunk_with_csrf(self):
        import tempfile
        from django.test import Client
        with tempfile.TemporaryDirectory() as tmp, self.settings(MEDIA_ROOT=tmp):
            user = User.objects.create_user("kotib", password="Parol-12345")
            c = Client(enforce_csrf_checks=True)
            c.force_login(user)
            c.get("/api/auth/csrf/")
            token = c.cookies["csrftoken"].value
            sess = c.post("/api/live/", {"language": "uz"}, content_type="application/json", HTTP_X_CSRFTOKEN=token)
            self.assertEqual(sess.status_code, 201)
            sid = sess.json()["id"]
            r = c.post(f"/api/live/{sid}/audio/?offset=0", b"\x00\x01" * 1600,
                       content_type="application/octet-stream", HTTP_X_CSRFTOKEN=token)
            self.assertEqual(r.status_code, 200, r.content)
            self.assertEqual(r.json()["size"], 3200)
            r = c.post(f"/api/live/{sid}/audio/?offset=0", b"\x00\x01" * 1600,
                       content_type="application/octet-stream")  # tokensiz — rad etiladi
            self.assertEqual(r.status_code, 403)


class GeminiSttTests(SimpleTestCase):
    def test_helpers_and_annotations(self):
        from types import SimpleNamespace
        import numpy as np
        from . import gemini_stt, pipeline

        wav = gemini_stt.float32_to_wav_bytes(np.zeros(1600, np.float32))
        self.assertTrue(wav.startswith(b"RIFF"))
        self.assertAlmostEqual(gemini_stt.parse_offset("1.600s"), 1.6)
        self.assertAlmostEqual(gemini_stt.parse_offset("5s"), 5.0)
        self.assertEqual(gemini_stt.detect_script_lang("Assalomu alaykum"), "uz")
        self.assertEqual(gemini_stt.detect_script_lang("Ассалому алайкум ўзбек"), "uz")
        self.assertEqual(gemini_stt.detect_script_lang("Здравствуйте, меня зовут"), "ru")
        self.assertEqual(gemini_stt.detect_script_lang("Здравствуйте", forced="uz"), "uz")

        resp = SimpleNamespace(
            output_text="Salom dunyo",
            steps=[SimpleNamespace(content=[SimpleNamespace(annotations=[
                SimpleNamespace(type="word_info", text="Salom", start_offset="0.1s", end_offset="0.5s"),
                SimpleNamespace(type="word_info", text="dunyo", start_offset="0.6s", end_offset="1.1s"),
            ])])],
        )
        words = gemini_stt.extract_word_annotations(resp)
        self.assertEqual([(w.w, w.s, w.e) for w in words], [(" Salom", 0.1, 0.5), (" dunyo", 0.6, 1.1)])
        prop = gemini_stt.proportional_words("Bir ikki", 2.0)
        self.assertEqual(len(prop), 2)
        self.assertAlmostEqual(prop[-1].e, 2.0)

        calls = []

        class FakeInteractions:
            def create(self, **kw):
                calls.append(kw)
                return resp

        fake_client = SimpleNamespace(interactions=FakeInteractions())
        audio = np.zeros(16000 * 5, np.float32)
        resp2 = SimpleNamespace(
            output_text="Salom dunyo Yaxshi",
            steps=[SimpleNamespace(content=[SimpleNamespace(annotations=[
                SimpleNamespace(type="word_info", text="Salom", start_offset="0.5s", end_offset="0.9s"),
                SimpleNamespace(type="word_info", text="dunyo", start_offset="1.0s", end_offset="1.4s"),
                SimpleNamespace(type="word_info", text="Αυτός", start_offset="1.5s", end_offset="1.7s"),
                SimpleNamespace(type="word_info", text="Yaxshi", start_offset="3.2s", end_offset="3.7s"),
            ])])],
        )

        class FakeInteractions2:
            def create(self, **kw):
                calls.append(kw)
                return resp2

        wlist, langs, main_lang = pipeline.transcribe_chunks(
            audio,
            [(0.4, 1.8, 0), (3.0, 4.0, 1)],
            {"stt_engine": "gemini", "gemini_client": SimpleNamespace(interactions=FakeInteractions2()),
             "gemini_mode": "verbatim", "gemini_lang": "uz"},
            lambda *a: None,
        )
        self.assertEqual(len(calls), 1)  # butun audio 1 ta so'rovda
        self.assertEqual(calls[0]["generation_config"]["transcription_config"]["language_codes"], ["uz-UZ"])
        self.assertEqual([(w.w.strip(), w.speaker) for w in wlist], [("Salom", 0), ("dunyo", 0), ("Yaxshi", 1)])
        self.assertEqual(langs, [(0.4, 1.8, "uz"), (3.0, 4.0, "uz")])
        self.assertEqual(main_lang, "uz")

    def test_uzbek_sanitizers_windowing_and_refine(self):
        from types import SimpleNamespace
        import numpy as np
        from . import gemini_stt, pipeline

        self.assertEqual(gemini_stt.cyrillic_to_uzbek_latin("Ўзбекистон Республикаси, Қорақалпоғистон"),
                         "O'zbekiston Respublikasi, Qoraqalpog'iston")
        self.assertTrue(gemini_stt.has_foreign_script("আর"))
        self.assertTrue(gemini_stt.has_foreign_script("Αυτός"))
        self.assertFalse(gemini_stt.has_foreign_script("O'zbekiston 18:30"))
        self.assertEqual(gemini_stt.fix_punctuation_spacing("tayyormisiz?yaxshi. 18:30"), "tayyormisiz? Yaxshi. 18:30")
        self.assertEqual(gemini_stt.sanitize_text("Salom আরকি? Tayyor?ha.", uz_only=True), "Salom Tayyor? Ha.")
        self.assertEqual(gemini_stt.sanitize_text("Салом дунё", uz_only=True), "Salom dunyo")

        # Windowing: <= 24m -> 1 oyna; > 24m -> gapiruvchi chegarasidan bo'linadi
        self.assertEqual(gemini_stt.plan_windows([(0, 10, 0)], 120.0), [(0.0, 120.0)])
        wins = gemini_stt.plan_windows([(0, 1000, 0), (1000, 2000, 1)], 2000.0, max_window=1440.0)
        self.assertEqual(wins, [(0.0, 1000.0), (1000.0, 2000.0)])

        # Stage 2 refine_utterances + fallback
        utts = [
            pipeline.Utt(speaker=0, start=0.0, end=2.0, words=[pipeline.Word(" Xosh", 0.1, 0.5, 0), pipeline.Word(" asman", 0.6, 1.5, 0)], language="uz"),
        ]
        refine_calls = []

        def _fake_refine_create(**kw):
            refine_calls.append(kw)
            return SimpleNamespace(output_text='{"items": [{"idx": 0, "text": "Xo\'sh, ismim Dono TV."}]}')

        refine_client = SimpleNamespace(interactions=SimpleNamespace(create=_fake_refine_create))
        gemini_stt.refine_utterances(
            np.zeros(16000 * 2, np.float32),
            utts,
            {"gemini_lang": "uz", "gemini_refine_client": refine_client},
            lambda *a: None,
        )
        self.assertEqual(refine_calls[0]["generation_config"], {"thinking_level": "low"})
        self.assertEqual(utts[0].text, "Xo'sh, ismim Dono TV.")
        self.assertGreaterEqual(utts[0].words[0].s, 0.0)
        self.assertLessEqual(utts[0].words[-1].e, 2.01)

        # Fallback when refine raises
        bad_client = SimpleNamespace(interactions=SimpleNamespace(create=lambda **kw: (_ for _ in ()).throw(RuntimeError("boom"))))
        gemini_stt.refine_utterances(
            np.zeros(16000 * 2, np.float32),
            utts,
            {"gemini_lang": "uz", "gemini_refine_client": bad_client},
            lambda *a: None,
        )
        self.assertEqual(utts[0].text, "Xo'sh, ismim Dono TV.")

    def test_source_passthrough_and_speaker_merging_and_lang_fallback(self):
        import base64
        import tempfile
        from pathlib import Path
        import numpy as np
        from . import gemini_stt, pipeline

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "orig.mp3"
            p.write_bytes(b"ID3-FAKE-MP3")
            b64, mime = gemini_stt.encode_source_or_clip(np.zeros(16000, np.float32), audio_path=p)
            self.assertEqual(mime, "audio/mp3")
            self.assertEqual(base64.b64decode(b64), b"ID3-FAKE-MP3")

        # group_utterances fallback language when word falls outside +/-0.5s
        utts = pipeline.group_utterances(
            [pipeline.Word(" A", 10.0, 10.2, speaker=0)],
            [(1.0, 2.0, "uz")],
            default_lang="uz",
        )
        self.assertEqual(utts[0].language, "uz")

        # merge_similar_speakers: 0 & 2 similar (sim=1.0), 1 distinct (orth), 3 ghost (<1.8s) similar to 1
        vec_a = [1.0, 0.0, 0.0]
        vec_b = [0.0, 1.0, 0.0]
        vec_b_ghost = [0.2, 0.98, 0.0]  # sim to vec_b ~ 0.98 >= 0.40

        def fake_embed(spans):
            total = sum(e - s for s, e in spans)
            s0 = spans[0][0]
            if s0 < 5.0 or (10.0 <= s0 < 15.0):
                return vec_a
            if total < 1.8:
                return vec_b_ghost
            return vec_b

        turns = [
            (0.0, 6.0, 0),    # A (6s)
            (20.0, 25.0, 1),  # B (5s)
            (10.0, 13.0, 2),  # A split (3s) -> merges into 0
            (30.0, 31.2, 3),  # B ghost (1.2s) -> merges into 1
        ]
        audio40 = np.zeros(16000 * 40, np.float32)
        merged = pipeline.merge_similar_speakers(turns, audio40, {"emb_model": "x", "embed_fn": fake_embed})
        self.assertEqual([t[2] for t in merged], [0, 1, 0, 1])

        # Explicit num_speakers disables auto-merge
        untouched = pipeline.merge_similar_speakers(turns, audio40, {"emb_model": "x", "num_speakers": 4, "embed_fn": fake_embed})
        self.assertEqual([t[2] for t in untouched], [0, 1, 2, 3])

    def test_native_diarization_smoothing_and_windowed_refine(self):
        import json
        from types import SimpleNamespace
        import numpy as np
        from . import gemini_stt, pipeline

        self.assertEqual(gemini_stt.parse_speaker_id("spk:0"), 0)
        self.assertEqual(gemini_stt.parse_speaker_id("spk_2"), 2)
        self.assertIsNone(gemini_stt.parse_speaker_id(None))

        # smooth_speaker_glitches: 1-word tight island smoothed; pause-separated short reply kept
        gwords = [
            gemini_stt.GWord(" Sud", 0.0, 0.5, 1.0, 0),
            gemini_stt.GWord(" majlisi", 0.55, 0.75, 1.0, 1),  # glitch: dur=0.20 < 0.35, gaps 0.05 & 0.05
            gemini_stt.GWord(" ochiq.", 0.80, 1.3, 1.0, 0),
            gemini_stt.GWord(" Yo'q.", 2.50, 2.75, 1.0, 1),    # pause gap=1.20 >= 0.15 -> kept!
            gemini_stt.GWord(" Marhamat.", 3.50, 4.1, 1.0, 0),
        ]
        gemini_stt.smooth_speaker_glitches(gwords)
        self.assertEqual([w.speaker for w in gwords], [0, 0, 0, 1, 0])

        # transcribe_with_diarization returns speaker-tagged Words directly
        resp = SimpleNamespace(
            output_text="Marhamat bering. Hurmatli sud.",
            steps=[SimpleNamespace(content=[SimpleNamespace(annotations=[
                SimpleNamespace(type="word_info", text="Marhamat", start_offset="0.5s", end_offset="1.0s", speaker="spk:0"),
                SimpleNamespace(type="word_info", text="bering.", start_offset="1.1s", end_offset="1.5s", speaker="spk:0"),
                SimpleNamespace(type="word_info", text="Hurmatli", start_offset="2.0s", end_offset="2.5s", speaker="spk:1"),
                SimpleNamespace(type="word_info", text="sud.", start_offset="2.6s", end_offset="3.0s", speaker="spk:1"),
            ])])],
        )
        seen_tcfg = []

        def fake_create(**kw):
            seen_tcfg.append(kw["generation_config"]["transcription_config"])
            return resp

        fake_client = SimpleNamespace(interactions=SimpleNamespace(create=fake_create))
        res = gemini_stt.transcribe_with_diarization(
            np.zeros(16000 * 4, np.float32),
            {"gemini_client": fake_client, "gemini_lang": "uz"},
            lambda *a: None,
        )
        self.assertIsNotNone(res)
        words, seg_langs, main_lang = res
        self.assertEqual(seen_tcfg[0]["mode"]["diarization_mode"], "speaker")
        self.assertEqual([(w.w.strip(), w.speaker) for w in words],
                         [("Marhamat", 0), ("bering.", 0), ("Hurmatli", 1), ("sud.", 1)])
        self.assertEqual(main_lang, "uz")

        # plan_refine_batches splits >360s and passes opening context + relative timestamps
        u0 = pipeline.Utt(0, 10.0, 15.0, [pipeline.Word(" Ashurov", 10.0, 12.0, 0), pipeline.Word(" Azamat", 12.0, 15.0, 0)], "uz")
        u1 = pipeline.Utt(0, 400.0, 410.0, [pipeline.Word(" A.", 400.0, 402.0, 0), pipeline.Word(" Murodova", 402.0, 410.0, 0)], "uz")
        batches = gemini_stt.plan_refine_batches([u0, u1], max_seconds=360.0, max_utts=45)
        self.assertEqual(len(batches), 2)

        refine_prompts = []

        def fake_refine(**kw):
            prompt_text = kw["input"][0]["text"]
            refine_prompts.append(prompt_text)
            if '"idx": 0' in prompt_text:
                return SimpleNamespace(output_text=json.dumps({"items": [{"idx": 0, "text": "Ashurov Azamat"}]}))
            return SimpleNamespace(output_text=json.dumps({"items": [{"idx": 1, "text": "Ashurov Azamat"}]}))

        gemini_stt.refine_utterances(
            np.zeros(16000 * 420, np.float32),
            [u0, u1],
            {"gemini_lang": "uz", "gemini_refine_client": SimpleNamespace(interactions=SimpleNamespace(create=fake_refine))},
            lambda *a: None,
        )
        self.assertEqual(len(refine_prompts), 2)
        self.assertIn("Ashurov Azamat", refine_prompts[1])  # opening context injected into batch 2
        self.assertIn('"start": 1.0', refine_prompts[1])     # relative timestamp (400 - 399 = 1.0)
        self.assertEqual(u1.text, "Ashurov Azamat")


class GeminiLiveTests(TestCase):
    def test_apply_transcription_event_uz_and_auto(self):
        from . import gemini_live
        from .models import LiveSession

        user = User.objects.create_user("kotib2", password="Parol-12345")
        with self.settings(AIP_GEMINI_LANG="uz"):
            sess = LiveSession.objects.create(owner=user, language="auto", audio_bytes=32000 * 2)
            self.assertTrue(gemini_live.apply_transcription_event(sess, interim="tayyormisiz?yaxshi"))
            self.assertEqual(sess.partial, "tayyormisiz? Yaxshi")
            self.assertTrue(gemini_live.apply_transcription_event(sess, final="Салом আর болажонлар.", seg_start=0.0, seg_end=2.0))
            self.assertEqual(sess.partial, "")
            self.assertEqual(sess.segments[-1]["text"], "Salom bolajonlar.")
            self.assertEqual(sess.segments[-1]["lang"], "uz")
            self.assertAlmostEqual(sess.cursor, 2.0)

        with self.settings(AIP_GEMINI_LANG="auto"):
            sess2 = LiveSession.objects.create(owner=user, language="auto", audio_bytes=32000 * 2)
            self.assertTrue(gemini_live.apply_transcription_event(sess2, final="Здравствуйте, меня зовут Азамат.", seg_start=0.0, seg_end=2.0))
            self.assertEqual(sess2.segments[-1]["text"], "Здравствуйте, меня зовут Азамат.")
            self.assertEqual(sess2.segments[-1]["lang"], "ru")
            self.assertTrue(gemini_live.apply_transcription_event(sess2, final="Ассалому алайкум, муҳтарам судья.", seg_start=2.0, seg_end=4.0))
            self.assertEqual(sess2.segments[-1]["lang"], "uz")
            self.assertNotIn("ҳ", sess2.segments[-1]["text"])

    def test_bilingual_lang_codes_sanitize_and_refine(self):
        import json
        from types import SimpleNamespace
        import numpy as np
        from . import gemini_stt, pipeline

        self.assertEqual(gemini_stt.effective_lang_codes({"gemini_lang": "auto", "language": "auto"}), (["uz-UZ", "ru-RU"], None))
        self.assertEqual(gemini_stt.effective_lang_codes({"gemini_lang": "auto", "language": "ru"}), (["ru-RU"], "ru"))
        self.assertEqual(gemini_stt.effective_lang_codes({"gemini_lang": "auto", "language": "uz"}), (["uz-UZ"], "uz"))

        self.assertEqual(
            gemini_stt.sanitize_bilingual_text("Судебное заседание открыто. বাংলা", forced_lang=None),
            "Судебное заседание открыто.",
        )
        self.assertEqual(
            gemini_stt.sanitize_bilingual_text("Муҳтарам раис", forced_lang=None),
            "Muhtaram rais",
        )
        self.assertEqual(
            gemini_stt.sanitize_bilingual_text("Определение суда", forced_lang="ru"),
            "Определение суда",
        )

        u_uz = pipeline.Utt(0, 0.0, 4.0, [pipeline.Word(" Davogar", 0.0, 2.0, 0), pipeline.Word(" keldi.", 2.0, 4.0, 0)], "uz")
        u_ru = pipeline.Utt(1, 5.0, 9.0, [pipeline.Word(" Истец", 5.0, 7.0, 1), pipeline.Word(" явился.", 7.0, 9.0, 1)], "ru")

        def fake_refine(**kw):
            return SimpleNamespace(output_text=json.dumps({
                "items": [
                    {"idx": 0, "text": "Da'vogar keldi."},
                    {"idx": 1, "text": "Истец явился на заседание."},
                ]
            }))

        gemini_stt.refine_utterances(
            np.zeros(16000 * 10, np.float32),
            [u_uz, u_ru],
            {"gemini_lang": "auto", "language": "auto", "gemini_refine_client": SimpleNamespace(interactions=SimpleNamespace(create=fake_refine))},
            lambda *a: None,
        )
        self.assertEqual(u_uz.text, "Da'vogar keldi.")
        self.assertEqual(u_uz.language, "uz")
        self.assertEqual(u_ru.text, "Истец явился на заседание.")
        self.assertEqual(u_ru.language, "ru")


class BenchmarkMetricsTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("bench_user", password="Parol-12345")
        self.client.force_login(self.user)

    def test_format_duration_exact_and_zero_guards(self):
        from . import metrics

        self.assertEqual(metrics.format_duration_exact(None), "—")
        self.assertEqual(metrics.format_duration_exact(0), "—")
        self.assertEqual(metrics.format_duration_exact(19.9), "19.9 s")
        self.assertEqual(metrics.format_duration_exact(134.3), "2 daq 14 s")
        self.assertEqual(metrics.format_duration_exact(5280), "1 soat 28 daq")

        empty_rec = Recording(owner=self.user, title="Bo'sh", original_file="e.wav", status="done", duration=0, processing_seconds=0)
        bm = metrics.recording_benchmark(empty_rec, word_count=0)
        self.assertIsNone(bm["human_speedup_x"])
        self.assertIsNone(bm["realtime_x"])
        self.assertEqual(bm["time_saved_seconds"], 0.0)

        # So'zlar ko'p bo'lganda inson vaqti 80 so'z/daq bo'yicha hisoblanadi; kam bo'lsa audio uzunligiga tenglashadi
        self.assertEqual(metrics.estimate_human_seconds(600.0, 1200, wpm=80), 900.0)
        self.assertEqual(metrics.estimate_human_seconds(120.0, 40, wpm=80), 120.0)

    def test_stats_detail_status_and_admin_columns(self):
        from datetime import timedelta
        from django.contrib.admin.sites import AdminSite
        from django.utils import timezone
        from .admin import RecordingAdmin

        rec = Recording.objects.create(
            owner=self.user,
            title="Katta sud majlisi",
            original_file="big.wav",
            status="done",
            duration=600.0,
            processing_seconds=60.0,
            stage_timings={"playback": 2.0, "transcribe_diarize": 40.0, "refine": 15.0, "total": 60.0},
        )
        spk = Speaker.objects.create(recording=rec, label="Gapiruvchi 1", name="Sudya")
        dense_text = " ".join(["sud"] * 1200)
        Utterance.objects.create(
            recording=rec,
            speaker=spk,
            index=0,
            start=0.0,
            end=5.0,
            text=dense_text,
            original_text=dense_text,
        )

        # /api/stats/ eski maydonlarni saqlagan holda yangi 80 so'z/daq benchmark qaytaradi
        st = self.client.get("/api/stats/").json()
        self.assertEqual(st["week"]["recordings"], 1)
        self.assertEqual(st["week"]["minutes"], 10)
        b = st["benchmark"]
        self.assertEqual(b["completed_count"], 1)
        self.assertEqual(b["human_wpm"], 80)
        self.assertEqual(b["total_words"], 1200)
        self.assertEqual(b["avg_realtime_x"], 10.0)
        self.assertEqual(b["total_human_seconds"], 900.0)
        self.assertEqual(b["avg_human_speedup_x"], 15.0)
        self.assertEqual(b["total_time_saved_seconds"], 840.0)
        self.assertEqual(b["avg_ai_wpm"], 1200.0)
        self.assertEqual(len(st["recordings"]), 1)
        self.assertEqual(st["recordings"][0]["stage_timings"]["transcribe_diarize"], 40.0)

        # /api/recordings/ ro'yxati ham bir xil 15.0x qiymatni beradi
        listed = self.client.get("/api/recordings/").json()
        self.assertEqual(listed[0]["human_speedup_x"], 15.0)

        # /api/recordings/{id}/
        detail = self.client.get(f"/api/recordings/{rec.pk}/").json()
        self.assertEqual(detail["stats"]["words"], 1200)
        self.assertEqual(detail["stats"]["benchmark"]["human_speedup_x"], 15.0)

        # Jarayondagi yozuv statusida elapsed_seconds chiqadi
        live_rec = Recording.objects.create(
            owner=self.user,
            title="Jonli ishlanmoqda",
            original_file="live.wav",
            status="processing",
            progress=40,
            duration=300.0,
            processing_started_at=timezone.now() - timedelta(seconds=15),
        )
        live_st = self.client.get(f"/api/recordings/{live_rec.pk}/status/").json()
        self.assertGreaterEqual(live_st["elapsed_seconds"], 14.0)

        # Django Admin ustunlari va xulosasi
        adm = RecordingAdmin(Recording, AdminSite())
        qs_rec = adm.get_queryset(None).get(pk=rec.pk)
        self.assertEqual(adm.audio_duration_col(qs_rec), "10 daq")
        self.assertEqual(adm.ai_time_col(qs_rec), "1 daq")
        self.assertEqual(adm.human_speedup_col(qs_rec), "15.0× tezroq")
        self.assertIn("14 daq", adm.time_saved_col(qs_rec))
        summary = adm.benchmark_summary(qs_rec)
        self.assertIn("Odamdan tezlik: 15.0× tezroq", summary)
        self.assertIn("Kotib bahosi (80 so'z/daq)", summary)
        self.assertIn("Nutq va gapiruvchilar", summary)
        self.assertNotIn("AI", summary)
        self.assertNotIn("Gemini", summary)

    def test_admin_without_trailing_slash_redirects(self):
        r = self.client.get("/admin")
        self.assertEqual(r.status_code, 302)
        self.assertEqual(r["Location"], "/admin/")


class ExportProtocolTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user("kotib_exp", password="Parol-12345")
        self.client.force_login(self.user)

    def test_uz_docx_official_template_and_no_ai_or_meta_traces(self):
        import io
        from datetime import date
        from docx import Document

        rec = Recording.objects.create(
            owner=self.user,
            title="Yerni qaytarish to'g'risidagi da'vo ishi",
            case_number="2-445/2026",
            court_name="Kattaqo'rg'on tumanlararo fuqarolik ishlari sudi",
            hearing_date=date(2026, 12, 15),
            presiding_judge="Tursunov S.",
            secretary="Omonov S.",
            original_file="majlis.wav",
            status="done",
            language="uz",
            duration=600.0,
        )
        judge = Speaker.objects.create(recording=rec, label="Gapiruvchi 1", name="Raislik qiluvchi", order=0)
        plaintiff = Speaker.objects.create(recording=rec, label="Gapiruvchi 2", name="Da'vogar", order=1)
        Utterance.objects.create(
            recording=rec, speaker=judge, index=0, start=15.0, end=30.0,
            text="Bugungi sud majlisini ochiq deb e'lon qilaman.",
            original_text="Bugungi sud majlisini ochiq deb e'lon qilaman.",
            verified=False,
        )
        long_speech = " ".join(
            [f"Mazkur holat yuzasidan dalil va hujjatlar taqdim etilgan bo'lib, {i}-bandda ko'rsatilgan talab qanoatlantirilishini so'rayman." for i in range(1, 8)]
        )
        Utterance.objects.create(
            recording=rec, speaker=plaintiff, index=1, start=31.0, end=90.0,
            text=long_speech,
            original_text=long_speech,
            verified=True,
        )

        res = self.client.get(f"/api/recordings/{rec.pk}/export/", {"type": "docx"})
        self.assertEqual(res.status_code, 200)
        doc = Document(io.BytesIO(res.content))

        # A4 va sud hoshiyalari (chap 3 sm, o'ng 1.5 sm)
        sec = doc.sections[0]
        self.assertAlmostEqual(sec.page_width.cm, 21.0, places=1)
        self.assertAlmostEqual(sec.page_height.cm, 29.7, places=1)
        self.assertAlmostEqual(sec.left_margin.cm, 3.0, places=1)
        self.assertAlmostEqual(sec.right_margin.cm, 1.5, places=1)
        self.assertTrue(sec.different_first_page_header_footer)

        # Normal uslub: Times New Roman 14 pt, 1.5 qator oralig'i
        normal = doc.styles["Normal"]
        self.assertEqual(normal.font.name, "Times New Roman")
        self.assertEqual(normal.font.size.pt, 14)
        self.assertEqual(normal.paragraph_format.line_spacing, 1.5)

        # python-docx izlari yo'q
        self.assertEqual(doc.core_properties.author, "Omonov S.")
        self.assertEqual(doc.core_properties.comments, "")

        full_text = "\n".join(p.text for p in doc.paragraphs)
        for t in doc.tables:
            for row in t.rows:
                full_text += "\n" + " ".join(c.text for c in row.cells)

        self.assertIn("SUD MAJLISI BAYONNOMASI", full_text)
        self.assertIn("Ish № 2-445/2026", full_text)
        self.assertIn("2026-yil 15-dekabr kuni", full_text)
        self.assertIn("Raislik qiluvchi:", full_text)
        self.assertIn("— Bugungi sud majlisini ochiq deb e'lon qilaman.", full_text)
        self.assertIn("Raislik etuvchi sudya", full_text)
        self.assertIn("Sud majlisi kotibi", full_text)

        # Gapiruvchi sarlavhasi qalin va tagiga chizilgan, nutq esa 14 pt
        spk_p = next(p for p in doc.paragraphs if p.text == "Raislik qiluvchi:")
        self.assertTrue(spk_p.runs[0].bold)
        self.assertTrue(spk_p.runs[0].underline)
        self.assertEqual(spk_p.runs[0].font.size.pt, 14)

        # Uzun nutq bir nechta ravon xatboshiga bo'lingan
        speech_paras = [p for p in doc.paragraphs if "dalil va hujjatlar" in p.text]
        self.assertGreaterEqual(len(speech_paras), 2)

        # Hech qanday vaqt belgisi, AI izi yoki ortiqcha metadata yo'q
        for forbidden in (
            "[00:", "tekshirilmagan", "MUHIM MA'LUMOTLAR", "SHA-256",
            "Tayyorlangan vaqt", "LOYIHA", "dasturiy", "AI", "Gemini", "python-docx",
        ):
            self.assertNotIn(forbidden, full_text)

        # TXT eksport ham toza
        txt_res = self.client.get(f"/api/recordings/{rec.pk}/export/", {"type": "txt"})
        txt = txt_res.content.decode("utf-8")
        self.assertIn("SUD MAJLISI BAYONNOMASI", txt)
        self.assertIn("Raislik etuvchi sudya:", txt)
        self.assertNotIn("MUHIM MA'LUMOTLAR", txt)
        self.assertNotIn("[00:", txt)
        self.assertNotIn("tekshirilmagan", txt)

    def test_ru_docx_uses_russian_template(self):
        import io
        from docx import Document

        rec = Recording.objects.create(
            owner=self.user,
            title="Дело о взыскании долга",
            case_number="А-12/2026",
            presiding_judge="Иванов И.И.",
            secretary="Петрова А.С.",
            original_file="ru.wav",
            status="done",
            language="ru",
            detected_language="ru",
        )
        spk = Speaker.objects.create(recording=rec, label="Gapiruvchi 1", name="Судья")
        Utterance.objects.create(
            recording=rec, speaker=spk, index=0, start=0.0, end=5.0,
            text="Судебное заседание объявляется открытым.",
            original_text="Судебное заседание объявляется открытым.",
            language="ru",
        )

        res = self.client.get(f"/api/recordings/{rec.pk}/export/", {"type": "docx"})
        doc = Document(io.BytesIO(res.content))
        full_text = "\n".join(p.text for p in doc.paragraphs)
        for t in doc.tables:
            for row in t.rows:
                full_text += "\n" + " ".join(c.text for c in row.cells)
        self.assertIn("ПРОТОКОЛ СУДЕБНОГО ЗАСЕДАНИЯ", full_text)
        self.assertIn("Дело № А-12/2026", full_text)
        self.assertIn("Председательствующий судья", full_text)
        self.assertIn("Секретарь судебного заседания", full_text)


class PlaybackSeekTests(TestCase):
    def test_make_playback_faststart_m4a_and_range_85_percent(self):
        import tempfile
        import wave
        from pathlib import Path
        from django.conf import settings
        from . import pipeline

        user = User.objects.create_user("seek_user", password="Parol-12345")
        self.client.force_login(user)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            src = tmp_dir / "src.wav"
            with wave.open(str(src), "wb") as wf:
                wf.setnchannels(1)
                wf.setsampwidth(2)
                wf.setframerate(16000)
                wf.writeframes(b"\x00\x00" * (16000 * 6))

            rec = Recording.objects.create(
                owner=user,
                title="Seek test",
                original_file="src.wav",
                status="done",
                duration=6.0,
            )
            dst = rec.work_dir / "playback.m4a"
            dst.parent.mkdir(parents=True, exist_ok=True)
            try:
                pipeline.make_playback(src, dst)
                data = dst.read_bytes()
                self.assertIn(b"ftyp", data[:32])
                moov_idx = data.find(b"moov")
                mdat_idx = data.find(b"mdat")
                self.assertGreater(moov_idx, 0)
                self.assertLess(moov_idx, mdat_idx)
                self.assertAlmostEqual(pipeline.probe_duration(dst), 6.0, delta=0.4)

                rec.playback_file = str(dst.relative_to(settings.MEDIA_ROOT))
                rec.save(update_fields=["playback_file"])

                detail = self.client.get(f"/api/recordings/{rec.pk}/").json()
                self.assertIn(f"/api/recordings/{rec.pk}/audio/?v=", detail["audio_url"])

                start_byte = int(len(data) * 0.85)
                resp = self.client.get(
                    f"/api/recordings/{rec.pk}/audio/",
                    HTTP_RANGE=f"bytes={start_byte}-{len(data) - 1}",
                )
                self.assertEqual(resp.status_code, 206)
                self.assertEqual(resp["Content-Type"], "audio/mp4")
                self.assertEqual(resp["Accept-Ranges"], "bytes")
                self.assertEqual(resp["Content-Range"], f"bytes {start_byte}-{len(data) - 1}/{len(data)}")
            finally:
                if dst.exists():
                    dst.unlink()
                if rec.work_dir.exists():
                    try:
                        rec.work_dir.rmdir()
                    except OSError:
                        pass


class OpeningAndSpeakerBoundaryTests(TestCase):
    def test_detect_audio_language_and_opening_recovery(self):
        import json
        from types import SimpleNamespace
        import numpy as np
        from . import gemini_stt

        for expected in ("uz", "ru", "mixed"):
            cli = SimpleNamespace(
                interactions=SimpleNamespace(
                    create=lambda **kw: SimpleNamespace(output_text=json.dumps({"lang": expected})),
                ),
            )
            got = gemini_stt.detect_audio_language(np.ones(16000 * 6, np.float32) * 0.1, {"gemini_refine_client": cli})
            self.assertEqual(got, expected)

        # Error gracefully falls back to "mixed"
        bad_cli = SimpleNamespace(interactions=SimpleNamespace(create=lambda **kw: (_ for _ in ()).throw(RuntimeError("net"))))
        self.assertEqual(
            gemini_stt.detect_audio_language(np.ones(16000 * 6, np.float32) * 0.1, {"gemini_refine_client": bad_cli}),
            "mixed",
        )

        # _recover_opening_speech recovers speech before first_s >= 5.0 when prefix has energy
        audio = np.zeros(16000 * 25, np.float32)
        audio[16000 * 3 : 16000 * 5] = 0.25  # active opening speech at 3-5s

        calls = []

        def fake_transcribe(**kw):
            calls.append(kw)
            return SimpleNamespace(
                output_text="Marhamat, turing.",
                steps=[SimpleNamespace(content=[SimpleNamespace(annotations=[
                    SimpleNamespace(type="word_info", text="Marhamat,", start_offset="3.1s", end_offset="4.0s", speaker="spk:0"),
                    SimpleNamespace(type="word_info", text="turing.", start_offset="4.1s", end_offset="4.9s", speaker="spk:0"),
                    SimpleNamespace(type="word_info", text="Ochiq.", start_offset="16.0s", end_offset="16.5s", speaker="spk:1"),
                ])])],
            )

        vec_head = [1.0, 0.0, 0.0]
        vec_main = [0.0, 1.0, 0.0]

        def fake_embed(spans):
            return vec_head if spans[0][0] < 10.0 else vec_main

        main_words = [
            gemini_stt.GWord(" Bugun", 15.9, 16.5, 1.0, speaker=0),
            gemini_stt.GWord(" ochiq.", 16.6, 17.5, 1.0, speaker=0),
        ]
        res = gemini_stt._recover_opening_speech(
            audio,
            main_words,
            SimpleNamespace(interactions=SimpleNamespace(create=fake_transcribe)),
            model="gemini-3.5-transcribe",
            mode="verbatim",
            lang_codes=["uz-UZ"],
            forced_lang="uz",
            vocab=None,
            emb_model="dummy",
            embed_fn=fake_embed,
        )
        self.assertEqual(len(calls), 1)
        self.assertEqual([w.w.strip() for w in res], ["Marhamat,", "turing.", "Bugun", "ochiq."])
        self.assertEqual(res[0].speaker, 1)  # distinct speaker from main speaker 0

    def test_verify_speaker_boundaries_splits_qa_and_merges_neighbor(self):
        import numpy as np
        from . import pipeline

        vec_judge = [1.0, 0.0, 0.0]
        vec_def = [0.0, 1.0, 0.0]
        vec_other = [0.4, 0.916, 0.0]  # sim with def ~0.916 >= 0.74 -> cluster merge, sim with judge=0.4 < 0.74

        def fake_embed(spans):
            s0, e0 = spans[0]
            if len(spans) >= 2:
                # prototype for speaker
                if s0 < 10.0:
                    return vec_judge
                if s0 < 30.0:
                    return vec_def
                return vec_other
            # sentence-level checks
            if abs(s0 - 236.6) < 0.2:
                return [0.781, 0.311, 0.0]  # matches Judge strongly
            if abs(s0 - 240.0) < 0.5:
                return [0.342, 0.971, 0.0]  # matches Defendant strongly
            if s0 < 236.0:
                return vec_judge
            if s0 < 270.0:
                return vec_def
            return vec_other

        utts = [
            pipeline.Utt(0, 0.0, 5.0, [pipeline.Word(" Birinchi", 0.0, 2.5, 0), pipeline.Word(" gap.", 2.5, 5.0, 0)], "uz"),
            pipeline.Utt(1, 20.0, 25.0, [pipeline.Word(" Javob", 20.0, 22.5, 1), pipeline.Word(" berdi.", 22.5, 25.0, 1)], "uz"),
            pipeline.Utt(2, 40.0, 45.0, [pipeline.Word(" Yana", 40.0, 42.5, 2), pipeline.Word(" gap.", 42.5, 45.0, 2)], "uz"),
            pipeline.Utt(0, 232.6, 235.7, [pipeline.Word(" Holat", 232.6, 234.0, 0), pipeline.Word(" bo'yicha", 234.0, 235.0, 0), pipeline.Word(" ayting.", 235.0, 235.7, 0)], "uz"),
            pipeline.Utt(1, 236.6, 250.7, [
                pipeline.Word(" 2023-yil", 236.6, 238.0, 1),
                pipeline.Word(" nima", 238.0, 238.8, 1),
                pipeline.Word(" bo'ldi?", 238.8, 239.5, 1),
                pipeline.Word(" 2023-yil", 240.0, 244.0, 1),
                pipeline.Word(" Matiz", 244.0, 247.0, 1),
                pipeline.Word(" to'xtatildi.", 247.0, 250.7, 1),
            ], "uz"),
        ]
        audio = np.zeros(16000 * 260, np.float32)
        fixed = pipeline.verify_speaker_boundaries(audio, utts, {"embed_fn": fake_embed})

        # Duplicate cluster 2 merged into 1; Q&A split & Judge's question merged into 232.6 utterance
        self.assertEqual(len({u.speaker for u in fixed}), 2)
        q_utt = next(u for u in fixed if "nima bo'ldi?" in u.text)
        a_utt = next(u for u in fixed if "Matiz to'xtatildi." in u.text)
        self.assertEqual(q_utt.speaker, 0)
        self.assertIn("Holat bo'yicha ayting.", q_utt.text)
        self.assertEqual(a_utt.speaker, 1)
        self.assertNotIn("nima bo'ldi?", a_utt.text)
