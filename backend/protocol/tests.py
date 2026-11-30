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
