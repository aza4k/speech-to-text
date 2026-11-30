"""Sahnalashtirilgan sud majlisi audiosini TTS bilan yaratish (demo uchun)."""
import sys, subprocess, numpy as np, soundfile as sf, torch
from piper import PiperVoice
from transformers import VitsModel, AutoTokenizer
OUT, TTSDIR = sys.argv[1], sys.argv[2]
SR = 22050

uz_tok = AutoTokenizer.from_pretrained("facebook/mms-tts-uzb-script_cyrillic")
uz_model = VitsModel.from_pretrained("facebook/mms-tts-uzb-script_cyrillic")
def uz(text, seed):
    torch.manual_seed(seed)
    with torch.no_grad():
        wav = uz_model(**uz_tok(text, return_tensors="pt")).waveform[0].numpy()
    return wav, uz_model.config.sampling_rate

ru_models = {}
def ru(text, voice):
    if voice not in ru_models:
        d = f"{TTSDIR}/vits-piper-ru_RU-{voice}-medium/ru_RU-{voice}-medium.onnx"
        ru_models[voice] = PiperVoice.load(d, config_path=d + ".json")
    v = ru_models[voice]
    return np.concatenate([c.audio_float_array for c in v.synthesize(text)]).astype(np.float32), v.config.sample_rate

def to_sr(wav, sr, pitch=1.0):
    """Resample + ovoz balandligini o'zgartirish (bitta o'zbek ovozidan bir necha 'odam')."""
    flt = f"asetrate={int(sr*pitch)},aresample={SR},atempo={1/pitch:.4f}" if pitch != 1.0 else f"aresample={SR}"
    p = subprocess.run(["ffmpeg","-v","error","-f","f32le","-ar",str(sr),"-ac","1","-i","-","-af",flt,"-f","f32le","-"],
                       input=wav.astype(np.float32).tobytes(), capture_output=True, check=True)
    return np.frombuffer(p.stdout, np.float32)

SCRIPT = [
 ("Raislik qiluvchi", "uz", 0.88, "Суд мажлиси очиқ деб эълон қилинади. Бугун Нукус шаҳар судида фуқаролик иши кўриб чиқилади."),
 ("Kotib", "uz", 1.18, "Ҳурматли раислик қилувчи, мажлисга даъвогар Каримов Азамат ва жавобгар Раҳимов Баходир келишди. Гувоҳ ҳам ҳозир."),
 ("Raislik qiluvchi", "uz", 0.88, "Гувоҳ, сиз воқеа куни нимани кўрдингиз? Рус тилида гапиришингиз мумкин."),
 ("Guvoh", "ru:irina", None, "Да, конечно. Двадцатого октября, примерно в восемнадцать тридцать, я видела, как ответчик вышел из магазина с двумя коробками. Машина была белого цвета."),
 ("Raislik qiluvchi", "uz", 0.88, "Жавобгар, гувоҳнинг гапига нима дейсиз?"),
 ("Javobgar", "uz", 1.0, "Ҳурматли суд, мен ўша куни соат ўн саккиз ўттизда уйда эдим. Буни қўшним Семён тасдиқлай олади."),
 ("Advokat", "ru:dmitri", None, "Уважаемый суд, прошу приобщить к делу справку с работы ответчика и вызвать свидетеля Семёна на следующее заседание."),
 ("Raislik qiluvchi", "uz", 0.88, "Илтимос қаноатлантирилади. Кейинги суд мажлиси бешинчи декабрь куни соат ўн бирда бўлади. Мажлис ёпилди."),
]
parts, t = [], 0.0
gap = np.zeros(int(SR * 0.8), np.float32)
lines = []
for i, (who, lang, pitch, text) in enumerate(SCRIPT):
    if lang == "uz":
        w, sr = uz(text, seed=7); w = to_sr(w, sr, pitch)
    else:
        w, sr = ru(text, lang.split(":")[1]); w = to_sr(w, sr)
    w = 0.9 * w / (np.abs(w).max() + 1e-6)
    lines.append(f"{t:6.1f}s  {who}: {text}")
    parts += [w, gap]; t += (len(w) + len(gap)) / SR
audio = np.concatenate(parts)
audio = audio + np.random.default_rng(0).normal(0, 0.003, len(audio)).astype(np.float32)  # yengil zal shovqini
sf.write(OUT, audio, SR)
print(f"{len(audio)/SR:.1f}s ->", OUT); print("\n".join(lines))
