"""Regenerate the SigLIP 2, text-only prompt bank. No images or labels are read.

Development utility, excluded from program imports. Usage: python build_text.py <assets>.
Assets directory must contain the verified quantized text encoder and tokenizer.
"""
from pathlib import Path
import hashlib
import sys
import json
import numpy as np
import onnxruntime as ort

ASSETS = {
    "text_model_quantized.onnx": "3a0603d3a00c05a80a6ded4743c16aaac7b1e62cdcc7e362e7ce418659b96400",
    "tokenizer.model": "61a7b147390c64585d6c3543dd6fc636906c9af3865a5548f27f31aee1d4c8e2",
}
# Literal physical objects and actions only, no identity or clothing-style labels.
PROMPTS = {
    "full": [
        "a person wearing a rigid full face mask with eye holes covering the whole face.",
        "a close up of an opaque mask completely covering a person's face.",
        "a person wearing a smooth blank full face mask with two eye holes.",
        "a person wearing a plastic mask that covers their entire face.",
    ],
    "hood": [
        "a person wearing a balaclava with only the eyes showing.",
        "a person wearing a full head ski mask with holes for the eyes.",
        "a hood pulled over the entire head and face with a slit for the eyes.",
        "a person with their entire face covered by an opaque fabric mask.",
    ],
    "partial": [
        "a person wearing a disposable medical mask over their nose and mouth.",
        "a person with a surgical mask and an uncovered forehead and eyes.",
        "a person with a hat and a medical face mask.",
    ],
    "open": [
        "a person with their face clearly visible.",
        "an uncovered face with visible eyes nose and mouth.",
        "a person wearing glasses.",
        "a person wearing a hat.",
    ],
    "rear": [
        "the back of a person's head.",
        "a person seen from behind.",
        "a person turned away from the camera.",
    ],
    "unclear": [
        "a blurry close up.",
        "a shadowy silhouette in bright backlight.",
        "a person wearing a motorcycle helmet with a visor.",
        "a person wearing a hard hat and safety goggles.",
    ],
    "stage": [
        "people performing on a theater stage with props.",
        "a stage performance with theatrical scenery and props.",
        "a parade with performers posing for photographs.",
        "people at a festival posing with decorative props.",
    ],
    "plain": [
        "a person standing alone outdoors on a street.",
        "a person standing still by a wall.",
        "a person standing in a public space.",
        "a pedestrian in a public building.",
    ],
    "carry": [
        "a person holding a large cardboard shipping box in both arms.",
        "a person carrying a big package in front of their body.",
        "a person carrying a large cardboard carton with packing tape.",
        "a person holding an oversized wrapped parcel.",
        "a person carrying a huge package on their shoulder.",
    ],
    "box": [
        "a cardboard box.",
        "a shipping carton sealed with tape.",
        "a large package wrapped in paper.",
        "a large parcel wrapped in plastic.",
    ],
    "normal": [
        "a person standing empty handed.",
        "a person walking with their hands at their sides.",
        "a person posing for a photo with empty hands.",
        "a person standing with hands in their pockets.",
    ],
    "bag": [
        "a person with an ordinary backpack.",
        "a person carrying a handbag.",
        "a person holding a shopping bag.",
        "a person pulling wheeled luggage.",
    ],
    "ground": [
        "a cardboard box on the ground.",
        "a person standing next to a cardboard box on the floor.",
        "a box sitting on the ground by someone's feet.",
    ],
}

def build(directory):
    import sentencepiece as spm
    for name, expected in ASSETS.items():
        if hashlib.sha256((directory / name).read_bytes()).hexdigest() != expected:
            raise RuntimeError(f"asset mismatch {name}")
    tokenizer = spm.SentencePieceProcessor(model_proto=(directory / "tokenizer.model").read_bytes())
    records = [(k, p) for k, values in PROMPTS.items() for p in values]
    ids = np.zeros((len(records), 64), dtype=np.int64)
    for i, (key, text) in enumerate(records):
        seq = tokenizer.encode(text.lower()) + [tokenizer.eos_id()]
        ids[i, :len(seq)] = seq
    opt = ort.SessionOptions()
    opt.intra_op_num_threads = 4
    ort.disable_telemetry_events()
    model = ort.InferenceSession(str(directory / "text_model_quantized.onnx"), opt, providers=["CPUExecutionProvider"])
    feats = model.run(["pooler_output"], {"input_ids": ids})[0]
    feats /= np.linalg.norm(feats, axis=1, keepdims=True)
    weights = Path(__file__).resolve().parents[1] / "weights"
    weights.mkdir(exist_ok=True, parents=True)
    np.save(weights / "prompt_bank.npy", feats, allow_pickle=False)
    (weights / "prompts.json").write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8", newline="\r\n")
    print(f"{len(records)} prompts, shape {feats.shape}")

if __name__ == "__main__":
    build(Path(sys.argv[1]).resolve())
