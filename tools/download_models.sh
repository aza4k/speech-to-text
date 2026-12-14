#!/usr/bin/env bash
# Nutq va gapiruvchi modellarini models/ papkasiga yuklab oladi (~2,7 GB: o'zbek STT, ruscha STT, til aniqlovchi, diarizatsiya).
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p models/stt models/diar

# O'zbek/rus/ingliz tillariga moslangan Whisper Small (OvozifyLabs/whisper-small-uz-v1, Apache-2.0), CTranslate2 formatida
HF=https://huggingface.co/yuldashev222/whisper-small-uz-v1-ct2/resolve/main
for f in config.json model.bin preprocessor_config.json tokenizer.json vocabulary.json; do
  [ -s "models/stt/$f" ] || curl -fL --retry 3 -o "models/stt/$f" "$HF/$f"
done

# Ruscha nutq uchun kuchli ko'p tilli model: Whisper large-v3-turbo (MIT), CTranslate2.
# O'zbekchaga fine-tune qilingan kichik model ruschani buzadi ("зовут" → "зовод"), shuning uchun
# ruscha bo'laklar shu modelga yuboriladi. Kerak bo'lmasa: SKIP_RU=1 ./tools/download_models.sh
if [ "${SKIP_RU:-0}" != "1" ]; then
  mkdir -p models/stt-ru
  HF_RU=https://huggingface.co/deepdml/faster-whisper-large-v3-turbo-ct2/resolve/main
  for f in config.json model.bin preprocessor_config.json tokenizer.json vocabulary.json; do
    [ -s "models/stt-ru/$f" ] || curl -fL --retry 3 -o "models/stt-ru/$f" "$HF_RU/$f"
  done
fi

# Neytral til aniqlovchi: asl ko'p tilli Whisper base (MIT, ~145 MB) — tez va o'zbekchaga og'maydi
mkdir -p models/lid
HF_LID=https://huggingface.co/Systran/faster-whisper-base/resolve/main
for f in config.json model.bin tokenizer.json vocabulary.txt; do
  [ -s "models/lid/$f" ] || curl -fL --retry 3 -o "models/lid/$f" "$HF_LID/$f"
done

# Gapiruvchilarni ajratish: pyannote segmentation 3.0 (ONNX) + 3D-Speaker ERes2Net ovoz izi
GH=https://github.com/k2-fsa/sherpa-onnx/releases/download
if [ ! -s models/diar/sherpa-onnx-pyannote-segmentation-3-0/model.onnx ]; then
  curl -fL --retry 3 "$GH/speaker-segmentation-models/sherpa-onnx-pyannote-segmentation-3-0.tar.bz2" | tar xj -C models/diar
fi
[ -s models/diar/embedding.onnx ] || curl -fL --retry 3 -o models/diar/embedding.onnx \
  "$GH/speaker-recongition-models/3dspeaker_speech_eres2net_base_sv_zh-cn_3dspeaker_16k.onnx"
echo "Modellar tayyor: models/"
