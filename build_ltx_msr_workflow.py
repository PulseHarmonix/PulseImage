import json
import os

BASE = os.path.join("workflows", "ltx2_5_image_audio_to_video.json")
OUT = os.path.join("workflows", "ltx2_5_msr_image_audio_to_video.json")

with open(BASE, "r", encoding="utf-8") as handle:
    wf = json.load(handle)

for node_id in [
    "269",
    "340_305",
    "340_325",
    "340_296",
    "340_297",
    "340_350",
    "340_334",
]:
    wf.pop(node_id, None)

wf["276"]["inputs"]["audio"] = "retro_56_66.wav"
wf["340_331"]["inputs"]["value"] = 10
wf["340_330"]["inputs"]["value"] = 1920
wf["340_324"]["inputs"]["value"] = 1024
wf["340_319"]["inputs"]["value"] = (
    "10-second cinematic 1980s synthwave music-video shot. The full Pulse Harmonix band performs on the "
    "neon stage: White plays drums, Red plays her red electric guitar, Blue plays her blue bass, and Purp "
    "is the lead singer with no microphone. Use the four character references and the stage reference. "
    "High-energy performance, confident poses, hair and clothing moving, pink and blue spotlights, smoke, "
    "crowd silhouettes. Keep the PULSE HARMONIX neon sign exactly as in the stage reference. No dialogue, "
    "no extra text, no logos, only the song."
)
wf["341"]["inputs"]["filename_prefix"] = "video/retrograde_msr_test"

image_nodes = {
    "msr_img_purp": "retro_purp_band_ref_crop.png",
    "msr_img_white": "retro_white_band_ref_crop.png",
    "msr_img_red": "retro_red_band_ref_crop.png",
    "msr_img_blue": "retro_blue_band_ref_crop.png",
    "msr_img_stage": "retro_stage_neon_sign.png",
}
for node_id, filename in image_nodes.items():
    wf[node_id] = {
        "class_type": "LoadImage",
        "inputs": {"image": filename},
    }

wf["msr_loader"] = {
    "class_type": "ComfyUILTX25MSRICLoRALoader",
    "inputs": {
        "model": ["340_317", 0],
        "lora_name": "LTX-2.5-Licon-MSR-V2.safetensors",
        "strength_model": 1.0,
    },
}

base_guide_inputs = {
    "vae": ["340_360", 0],
    "pic1": ["msr_img_purp", 0],
    "pic2": ["msr_img_white", 0],
    "pic3": ["msr_img_red", 0],
    "pic4": ["msr_img_blue", 0],
    "background": ["msr_img_stage", 0],
    "msr_parameters": ["msr_loader", 1],
    "strength": 1.0,
    "reference_frames": "33",
    "use_tiled_encode": False,
    "tile_size": 256,
    "tile_overlap": 64,
}

wf["msr_guide_1"] = {
    "class_type": "ComfyUILTX25MSRMultiReferenceGuide",
    "inputs": {
        **base_guide_inputs,
        "positive": ["340_307", 0],
        "negative": ["340_307", 1],
        "latent": ["340_302", 0],
    },
}

wf["msr_guide_2"] = {
    "class_type": "ComfyUILTX25MSRMultiReferenceGuide",
    "inputs": {
        **base_guide_inputs,
        "positive": ["340_307", 0],
        "negative": ["340_307", 1],
        "latent": ["340_295", 0],
    },
}

wf["msr_crop_2"] = {
    "class_type": "LTXVCropGuides",
    "inputs": {
        "positive": ["msr_guide_2", 0],
        "negative": ["msr_guide_2", 1],
        "latent": ["340_311", 0],
    },
}

wf["340_315"]["inputs"]["model"] = ["msr_loader", 0]
wf["340_315"]["inputs"]["positive"] = ["msr_guide_1", 0]
wf["340_315"]["inputs"]["negative"] = ["msr_guide_1", 1]
wf["340_326"]["inputs"]["video_latent"] = ["msr_guide_1", 2]

wf["340_292"]["inputs"]["positive"] = ["msr_guide_1", 0]
wf["340_292"]["inputs"]["negative"] = ["msr_guide_1", 1]

wf["340_290"]["inputs"]["model"] = ["msr_loader", 0]
wf["340_290"]["inputs"]["positive"] = ["msr_guide_2", 0]
wf["340_290"]["inputs"]["negative"] = ["msr_guide_2", 1]
wf["340_287"]["inputs"]["video_latent"] = ["msr_guide_2", 2]
wf["340_287"]["inputs"]["audio_latent"] = ["340_309", 1]
wf["340_316"]["inputs"]["samples"] = ["msr_crop_2", 2]

with open(OUT, "w", encoding="utf-8") as handle:
    json.dump(wf, handle, indent=2)

print(OUT)
print("nodes", len(wf))
