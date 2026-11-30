#!/usr/bin/env bash
# Nutq va gapiruvchi modellarini models/ papkasiga yuklab oladi (~1 GB).
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p models/stt models/diar

# O'zbek/rus/ingliz tillariga moslangan Whisper Small (OvozifyLabs/whisper-small-uz-v1, Apache-2.0), CTranslate2 formatida
HF=https://huggingface.co/yuldashev222/whisper-small-uz-v1-ct2/resolve/main
for f in config.json model.bin preprocessor_config.json tokenizer.json vocabulary.json; do
  [ -s "models/stt/$f" ] || curl -fL --retry 3 -o "models/stt/$f" "$HF/$f"
done

# Gapiruvchilarni ajratish: pyannote segmentation 3.0 (ONNX) + 3D-Speaker ERes2Net ovoz izi
GH=https://github.com/k2-fsa/sherpa-onnx/releases/download
if [ ! -s models/diar/sherpa-onnx-pyannote-segmentation-3-0/model.onnx ]; then
  curl -fL --retry 3 "$GH/speaker-segmentation-models/sherpa-onnx-pyannote-segmentation-3-0.tar.bz2" | tar xj -C models/diar
fi
[ -s models/diar/embedding.onnx ] || curl -fL --retry 3 -o models/diar/embedding.onnx \
  "$GH/speaker-recongition-models/3dspeaker_speech_eres2net_base_sv_zh-cn_3dspeaker_16k.onnx"
echo "Modellar tayyor: models/"
