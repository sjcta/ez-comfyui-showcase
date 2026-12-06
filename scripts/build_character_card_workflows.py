#!/usr/bin/env python3
"""Build the multi-model character-card API workflows and quick-form configs."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
WORKFLOW_DIR = ROOT / "data" / "workflows" / "DGX Spark"
CONFIG_DIR = ROOT / "data" / "wf_configs"
LAYOUT_PATH = (
    ROOT
    / "deploy"
    / "comfyui"
    / "ComfyUI-EZ-Character-Card"
    / "ez_character_card"
    / "character_card_layout.json"
)
FAST_LAYOUT_PATH = LAYOUT_PATH
BASE_LAYOUT_PATH = LAYOUT_PATH.with_name("character_card_layout_base_2k.json")

MODEL_QWEN = "Qwen Image Edit 2511"

HERO_QWEN = "Qwen Image 2512"
HERO_OPTIONS = [
    "Qwen Image 2512",
    "Flux2 Klein 9B",
    "Flux2 Dev Turbo Q4_K_M",
    "Flux2 Dev Q5_K_M",
    "Flux2 Dev Q6_K",
    "Boogu-Image Base NVFP4",
    "Boogu-Image Turbo NVFP4",
    "Krea2 Base FP8 Scaled",
    "Krea2 Turbo MXFP8",
    "ERNIE-Image",
    "ERNIE-Image Turbo",
    "Z-Image Turbo NVFP4",
    "Z-Image Engineer V6 NVFP4",
    "Ideogram4 NVFP4",
    "Bernini-R Q4_K_M",
]

HERO_WIDTH = 576
HERO_HEIGHT = 1024
BODY_SHEET_WIDTH = 1296
BODY_SHEET_HEIGHT = 768
FACE_SHEET_WIDTH = 2304
FACE_SHEET_HEIGHT = 768
FAST_BODY_PAIR_WIDTH = 1728
FAST_BODY_PAIR_HEIGHT = 1024
FAST_FACE_GRID_WIDTH = 2304
FAST_FACE_GRID_HEIGHT = 1024
FAST_PROP_GRID_WIDTH = 1536
FAST_PROP_GRID_HEIGHT = 2048

VIEW_NAMES = ("body_45", "body_90", "face_front", "face_45", "face_90", "prop_1", "prop_2", "prop_3", "prop_4")
VIEW_GENERATION_ORDER = ("body_45", "body_90", "face_front", "face_45", "face_90", "prop_grid")
VIEW_PROMPT_OUTPUTS = {"body_45": 1, "body_90": 2, "face_front": 3, "face_45": 4, "face_90": 5}
PROMPT_NEGATIVE = 7
PROMPT_BODY_SHEET = 8
PROMPT_FACE_SHEET = 9
PROMPT_SHEET_NEGATIVE = 10
PROMPT_IDENTITY = 11
PROMPT_PROP_NEGATIVE = 15
QWEN_PROMPT_OUTPUTS = {"body_45": 0, "body_90": 1, "face_front": 2, "face_45": 3, "face_90": 4, "prop_grid": 5}


def link(node_id: str, output: int = 0) -> list[Any]:
    return [node_id, output]


class Graph:
    def __init__(self):
        self.nodes: dict[str, dict[str, Any]] = {}
        self.counter = 0

    def add(self, class_type: str, inputs: dict[str, Any], title: str = "") -> str:
        self.counter += 1
        node_id = str(self.counter)
        self.nodes[node_id] = {
            "inputs": inputs,
            "class_type": class_type,
            "_meta": {"title": title or class_type},
        }
        return node_id


def _common_header(graph: Graph) -> tuple[str, str, str]:
    prompt_builder = graph.add(
        "EZ_CharacterCardPromptBuilder",
        {
            "prompt": "A distinctive character with a clear silhouette, memorable facial features and a coherent outfit",
            "style": "realistic",
            "negative_prompt": (
                "low quality, blurry, cropped feet, cropped head, extra person, duplicate character, "
                "different outfit, inconsistent colors, inconsistent hairstyle, asymmetrical face, bad anatomy, "
                "different hair length, alternate hairstyle, new hair accessories, extra hair clips, "
                "extra limbs, missing limbs, malformed hands, extra fingers, split composition, inset image, "
                "picture in picture, collage, character sheet, gray background, colored background, "
                "gradient background, textured background, vignette, cast shadow, text, letters, labels, "
                "watermark, logo"
            ),
        },
        "Character brief and view prompts",
    )
    selector = graph.add(
        "EZ_CharacterModelSelector",
        {"model_family": MODEL_QWEN},
        "Character-card model adapter",
    )
    seed = graph.add("PrimitiveInt", {"value": 42}, "Locked character seed")
    return prompt_builder, selector, seed


def _pose_strip(graph: Graph) -> list[Any]:
    pose = graph.add(
        "EZ_CharacterPoseTemplates",
        {"width": BODY_SHEET_WIDTH // 3, "height": BODY_SHEET_HEIGHT},
        "OpenPose left / right / back guide",
    )
    return link(pose, 3)


def _split_sheet(graph: Graph, image: list[Any], title: str) -> tuple[list[Any], list[Any], list[Any]]:
    node = graph.add("EZ_CharacterStripSplitter", {"image": image}, title)
    return link(node, 0), link(node, 1), link(node, 2)


def _split_four_grid(
    graph: Graph,
    image: list[Any],
    width: int,
    height: int,
    title: str,
) -> tuple[list[Any], list[Any], list[Any], list[Any]]:
    """Split a 2x2 sheet with ComfyUI's built-in ImageCrop node.

    The character-card workflow must remain submit-compatible with the currently
    deployed DGX custom-node set.  ImageCrop is already present on every lane;
    the optional EZ four-grid helper is not a runtime prerequisite.
    """
    cell_width = width // 2
    cell_height = height // 2
    cells = []
    for index, (x, y) in enumerate(((0, 0), (cell_width, 0), (0, cell_height), (cell_width, cell_height)), start=1):
        cells.append(
            graph.add(
                "ImageCrop",
                {"image": image, "width": cell_width, "height": cell_height, "x": x, "y": y},
                f"{title} crop cell {index}",
            )
        )
    return tuple(link(node) for node in cells)


def _sheet_outputs(
    graph: Graph, body_sheet: list[Any], face_sheet: list[Any], family: str
) -> dict[str, list[Any]]:
    body_left, body_right, body_back = _split_sheet(graph, body_sheet, f"Split {family} turnaround strip")
    face_splitter = graph.add(
        "EZ_CharacterFourStripSplitter", {"image": face_sheet}, f"Split {family} four-view head strip"
    )
    return {
        "body_left": body_left,
        "body_right": body_right,
        "body_back": body_back,
        "face_front": link(face_splitter, 0),
        "face_back": link(face_splitter, 1),
        "face_left": link(face_splitter, 2),
        "face_right": link(face_splitter, 3),
    }


def _qwen_shared(graph: Graph, hero: list[Any], prompt_builder: str):
    clip = graph.add(
        "CLIPLoader",
        {"clip_name": "qwen_2.5_vl_7b_fp8_scaled.safetensors", "type": "qwen_image", "device": "default"},
        "Qwen image encoder",
    )
    vae = graph.add("VAELoader", {"vae_name": "qwen_image_vae.safetensors"}, "Qwen image VAE")
    scaled = graph.add("FluxKontextImageScale", {"image": hero}, "Normalize hero reference")
    latent = graph.add("VAEEncode", {"pixels": link(scaled), "vae": link(vae)}, "Encode hero latent")
    negative_text = graph.add(
        "TextEncodeQwenImageEditPlus",
        {"prompt": link(prompt_builder, PROMPT_NEGATIVE), "clip": link(clip)},
        "Qwen negative conditioning",
    )
    negative = graph.add(
        "FluxKontextMultiReferenceLatentMethod",
        {"reference_latents_method": "index_timestep_zero", "conditioning": link(negative_text)},
        "Qwen negative reference method",
    )
    return clip, vae, scaled, latent, negative


def _qwen_edit_views(
    graph: Graph,
    hero: list[Any],
    prompt_builder: str,
    seed: str,
    shared=None,
) -> tuple[dict[str, list[Any]], tuple[str, str]]:
    clip, vae, scaled, latent, negative = shared or _qwen_shared(graph, hero, prompt_builder)
    unet = graph.add(
        "UnetLoaderGGUF",
        {"unet_name": "gguf/qwen-image-edit-2511-Q8_0.gguf"},
        "Qwen Image Edit 2511",
    )
    sampled_model = graph.add("ModelSamplingAuraFlow", {"shift": 3.1, "model": link(unet)}, "Qwen AuraFlow")
    normalized_model = graph.add("CFGNorm", {"strength": 1.0, "model": link(sampled_model)}, "Qwen CFG norm")
    model = graph.add(
        "LoraLoaderModelOnly",
        {
            "lora_name": "Qwen-Image-Edit-2511-Lightning-4steps-V1.0-bf16.safetensors",
            "strength_model": 1.0,
            "model": link(normalized_model),
        },
        "Qwen 4-step LoRA",
    )
    outputs: dict[str, list[Any]] = {}
    for name in VIEW_GENERATION_ORDER[:-1]:
        positive_text = graph.add(
            "TextEncodeQwenImageEditPlus",
            {
                "prompt": link(prompt_builder, VIEW_PROMPT_OUTPUTS[name]),
                "clip": link(clip),
                "vae": link(vae),
                "image1": link(scaled),
            },
            f"Qwen {name} prompt",
        )
        positive = graph.add(
            "FluxKontextMultiReferenceLatentMethod",
            {"reference_latents_method": "index_timestep_zero", "conditioning": link(positive_text)},
            f"Qwen {name} reference method",
        )
        sampler = graph.add(
            "KSampler",
            {
                "seed": link(seed),
                "steps": 4,
                "cfg": 1.0,
                "sampler_name": "euler",
                "scheduler": "simple",
                "denoise": 1.0,
                "model": link(model),
                "positive": link(positive),
                "negative": link(negative),
                "latent_image": link(latent),
            },
            f"Qwen {name} sampler",
        )
        decoded = graph.add("VAEDecode", {"samples": link(sampler), "vae": link(vae)}, f"Qwen {name}")
        if name == "face_back":
            decoded = graph.add(
                "ImageCrop",
                {"image": link(decoded), "width": 576, "height": 768, "x": 96, "y": 0},
                "Tighten Qwen rear head portrait to crown and shoulders",
            )
        outputs[name] = link(decoded)
    return outputs, (clip, vae)


def _firered_views(
    graph: Graph,
    hero: list[Any],
    prompt_builder: str,
    seed: str,
    shared=None,
) -> dict[str, list[Any]]:
    clip, vae, scaled, latent, _ = shared or _qwen_shared(graph, hero, prompt_builder)
    unet = graph.add(
        "UNETLoader",
        {"unet_name": "FireRed-Image-Edit-1.1-transformer.safetensors", "weight_dtype": "default"},
        "FireRed Image Edit 1.1",
    )
    lora_model = graph.add(
        "LoraLoaderModelOnly",
        {
            "lora_name": "FireRed-Image-Edit-1.1-Lightning-8steps-v1.2.safetensors",
            "strength_model": 1.0,
            "model": link(unet),
        },
        "FireRed 8-step LoRA",
    )
    sampled_model = graph.add("ModelSamplingAuraFlow", {"shift": 3.1, "model": link(lora_model)}, "FireRed AuraFlow")
    model = graph.add("CFGNorm", {"strength": 1.0, "model": link(sampled_model)}, "FireRed CFG norm")
    negative = graph.add(
        "TextEncodeQwenImageEditPlus",
        {
            "prompt": link(prompt_builder, PROMPT_NEGATIVE),
            "clip": link(clip),
            "vae": link(vae),
            "image1": link(scaled),
        },
        "FireRed negative conditioning",
    )
    outputs: dict[str, list[Any]] = {}
    for name in VIEW_GENERATION_ORDER:
        positive = graph.add(
            "TextEncodeQwenImageEditPlus",
            {
                "prompt": link(prompt_builder, VIEW_PROMPT_OUTPUTS[name]),
                "clip": link(clip),
                "vae": link(vae),
                "image1": link(scaled),
            },
            f"FireRed {name} prompt",
        )
        sampler = graph.add(
            "KSampler",
            {
                "seed": link(seed),
                "steps": 8,
                "cfg": 1.0,
                "sampler_name": "euler",
                "scheduler": "simple",
                "denoise": 1.0,
                "model": link(model),
                "positive": link(positive),
                "negative": link(negative),
                "latent_image": link(latent),
            },
            f"FireRed {name} sampler",
        )
        decoded = graph.add("VAEDecode", {"samples": link(sampler), "vae": link(vae)}, f"FireRed {name}")
        outputs[name] = link(decoded)
    return outputs


def _qwen_multi_angle_views(
    graph: Graph,
    hero: list[Any],
    prompt_builder: str,
    seed: str,
) -> dict[str, list[Any]]:
    clip = graph.add(
        "CLIPLoader",
        {"clip_name": "qwen_2.5_vl_7b_fp8_scaled.safetensors", "type": "qwen_image", "device": "default"},
        "Qwen image encoder",
    )
    vae = graph.add("VAELoader", {"vae_name": "qwen_image_vae.safetensors"}, "Qwen image VAE")
    hero_scaled = graph.add("FluxKontextImageScale", {"image": hero}, "Normalize Qwen identity reference")
    unet = graph.add(
        "UnetLoaderGGUF",
        {"unet_name": "gguf/qwen-image-edit-2511-Q8_0.gguf"},
        "Qwen Image Edit 2511",
    )
    sampled_model = graph.add("ModelSamplingAuraFlow", {"shift": 3.1, "model": link(unet)}, "Qwen AuraFlow")
    normalized_model = graph.add("CFGNorm", {"strength": 1.0, "model": link(sampled_model)}, "Qwen CFG norm")
    lightning = graph.add(
        "LoraLoaderModelOnly",
        {
            "lora_name": "Qwen-Image-Edit-2511-Lightning-4steps-V1.0-bf16.safetensors",
            "strength_model": 1.0,
            "model": link(normalized_model),
        },
        "Qwen 4-step LoRA",
    )
    model = graph.add(
        "LoraLoaderModelOnly",
        {
            "lora_name": "Qwen-Image-Edit-2511-Multiple-Angles-LoRA.safetensors",
            "strength_model": 1.0,
            "model": link(lightning),
        },
        "Qwen Multiple Angles LoRA",
    )
    negative_text = graph.add(
        "TextEncodeQwenImageEditPlus",
        {"prompt": link(prompt_builder, PROMPT_NEGATIVE), "clip": link(clip)},
        "Qwen multi-angle negative conditioning",
    )
    negative = graph.add(
        "FluxKontextMultiReferenceLatentMethod",
        {"reference_latents_method": "index_timestep_zero", "conditioning": link(negative_text)},
        "Qwen multi-angle negative reference method",
    )
    prop_negative_text = graph.add(
        "TextEncodeQwenImageEditPlus",
        {"prompt": link(prompt_builder, PROMPT_PROP_NEGATIVE), "clip": link(clip)},
        "Qwen prop-only negative conditioning",
    )
    prop_negative = graph.add(
        "FluxKontextMultiReferenceLatentMethod",
        {"reference_latents_method": "index_timestep_zero", "conditioning": link(prop_negative_text)},
        "Qwen prop-only negative reference method",
    )
    angle_prompts = graph.add(
        "EZ_CharacterQwenAnglePromptBuilder",
        {"identity": link(prompt_builder, PROMPT_IDENTITY)},
        "Qwen exact front / 45 / 90 angle prompts",
    )
    outputs: dict[str, list[Any]] = {}
    matching_body_refs = {
        # Normalize uploaded references before the fixed 576x768 crop so text and image
        # workflows share the same spatial contract.
        "face_front": ("hero", link(hero_scaled)),
        "face_45": ("body_45", None),
        "face_90": ("body_90", None),
    }
    for name in VIEW_GENERATION_ORDER[:-1]:
        if name.startswith("body_"):
            width, height = HERO_WIDTH, HERO_HEIGHT
        else:
            width, height = 768, 1024
        latent = graph.add(
            "EmptySD3LatentImage",
            {"width": width, "height": height, "batch_size": 1},
            f"Qwen {name} {width}x{height} canvas",
        )
        conditioning_inputs = {
            "prompt": link(angle_prompts, QWEN_PROMPT_OUTPUTS[name]),
            "clip": link(clip),
            "vae": link(vae),
            "image1": link(hero_scaled),
        }
        matching_body_spec = matching_body_refs.get(name)
        if matching_body_spec:
            matching_body_name, source_override = matching_body_spec
            source_image = source_override or outputs[matching_body_name]
            upper_body_reference = graph.add(
                "ImageCrop",
                {"image": source_image, "width": HERO_WIDTH, "height": 768, "x": 0, "y": 0},
                f"Crop Qwen {matching_body_name} upper-body facial reference",
            )
            body_reference = graph.add(
                "FluxKontextImageScale",
                {"image": link(upper_body_reference)},
                f"Normalize Qwen {matching_body_name} facial detail reference",
            )
            conditioning_inputs["image1"] = link(body_reference)
            conditioning_inputs["image2"] = link(hero_scaled)
        positive_text = graph.add(
            "TextEncodeQwenImageEditPlus",
            conditioning_inputs,
            f"Qwen {name} angle conditioning",
        )
        positive = graph.add(
            "FluxKontextMultiReferenceLatentMethod",
            {"reference_latents_method": "index_timestep_zero", "conditioning": link(positive_text)},
            f"Qwen {name} reference method",
        )
        sampler = graph.add(
            "KSampler",
            {
                "seed": link(seed),
                "steps": 4,
                "cfg": 1.0,
                "sampler_name": "euler",
                "scheduler": "simple",
                "denoise": 1.0,
                "model": link(model),
                "positive": link(positive),
                "negative": link(negative),
                "latent_image": link(latent),
            },
            f"Qwen {name} sampler",
        )
        decoded = graph.add("VAEDecode", {"samples": link(sampler), "vae": link(vae)}, f"Qwen {name}")
        outputs[name] = link(decoded)

    prop_latent = graph.add(
        "EmptySD3LatentImage",
        {"width": FAST_PROP_GRID_WIDTH, "height": FAST_PROP_GRID_HEIGHT, "batch_size": 1},
        "Qwen four-panel prop detail canvas",
    )
    prop_text = graph.add(
        "TextEncodeQwenImageEditPlus",
        {
            "prompt": link(angle_prompts, QWEN_PROMPT_OUTPUTS["prop_grid"]),
            "clip": link(clip),
            "vae": link(vae),
            "image1": link(hero_scaled),
        },
        "Qwen prop detail conditioning",
    )
    prop_positive = graph.add(
        "FluxKontextMultiReferenceLatentMethod",
        {"reference_latents_method": "index_timestep_zero", "conditioning": link(prop_text)},
        "Qwen prop detail reference method",
    )
    prop_sampler = graph.add(
        "KSampler",
        {
            "seed": link(seed), "steps": 4, "cfg": 1.0, "sampler_name": "euler", "scheduler": "simple",
            "denoise": 1.0, "model": link(model), "positive": link(prop_positive), "negative": link(prop_negative),
            "latent_image": link(prop_latent),
        },
        "Qwen prop detail sampler",
    )
    prop_sheet = graph.add("VAEDecode", {"samples": link(prop_sampler), "vae": link(vae)}, "Qwen prop detail grid")
    prop_cells = _split_four_grid(graph, link(prop_sheet), FAST_PROP_GRID_WIDTH, FAST_PROP_GRID_HEIGHT, "Split Qwen prop detail grid")
    for name, cell in zip(("prop_1", "prop_2", "prop_3", "prop_4"), prop_cells):
        outputs[name] = cell
    return outputs


def _qwen_edit_stack(graph: Graph, title_prefix: str, prompt_builder: str):
    clip = graph.add(
        "CLIPLoader",
        {"clip_name": "qwen_2.5_vl_7b_fp8_scaled.safetensors", "type": "qwen_image", "device": "default"},
        f"{title_prefix} Qwen image encoder",
    )
    vae = graph.add("VAELoader", {"vae_name": "qwen_image_vae.safetensors"}, f"{title_prefix} Qwen image VAE")
    unet = graph.add(
        "UnetLoaderGGUF",
        {"unet_name": "gguf/qwen-image-edit-2511-Q8_0.gguf"},
        f"{title_prefix} Qwen Image Edit 2511",
    )
    sampled_model = graph.add("ModelSamplingAuraFlow", {"shift": 3.1, "model": link(unet)}, f"{title_prefix} AuraFlow")
    normalized_model = graph.add("CFGNorm", {"strength": 1.0, "model": link(sampled_model)}, f"{title_prefix} CFG norm")
    lightning = graph.add(
        "LoraLoaderModelOnly",
        {
            "lora_name": "Qwen-Image-Edit-2511-Lightning-4steps-V1.0-bf16.safetensors",
            "strength_model": 1.0,
            "model": link(normalized_model),
        },
        f"{title_prefix} Qwen 4-step LoRA",
    )
    model = graph.add(
        "LoraLoaderModelOnly",
        {
            "lora_name": "Qwen-Image-Edit-2511-Multiple-Angles-LoRA.safetensors",
            "strength_model": 1.0,
            "model": link(lightning),
        },
        f"{title_prefix} Qwen Multiple Angles LoRA",
    )
    negative_text = graph.add(
        "TextEncodeQwenImageEditPlus",
        {"prompt": link(prompt_builder, PROMPT_NEGATIVE), "clip": link(clip)},
        f"{title_prefix} negative conditioning",
    )
    negative = graph.add(
        "FluxKontextMultiReferenceLatentMethod",
        {"reference_latents_method": "index_timestep_zero", "conditioning": link(negative_text)},
        f"{title_prefix} negative reference method",
    )
    return clip, vae, model, negative


FAST_PROMPT_SUFFIXES = {
    "body_views": (
        "角色设定图，全身三视图横向条带，exactly THREE equal 9:16 cells from left to right: front 0 degree, "
        "three-quarter 45 degree turned toward the left edge, strict profile 90 degree facing the left edge. "
        "IMAGE 1 is the identity anchor. Same single standing character, identical hairstyle, outfit, materials, "
        "accessories, body proportions and color palette. One complete full-body figure per cell, relaxed A-pose, "
        "arms slightly away from torso, feet fully visible, same scale and ground line, centered in each cell, "
        "pure solid white studio background (#FFFFFF), uniform seamless lighting, no text or labels."
    ),
    "face_views": (
        "角色设定图，头像三视图横向条带，exactly THREE equal 3:4 cells from left to right: front 0 degree, "
        "three-quarter 45 degree turned toward the left edge, strict profile 90 degree facing the left edge. "
        "IMAGE 1 is the absolute identity truth. IMAGE 2 is the approved three-view body truth. HEAD-ONLY facial "
        "expression close-ups from crown to below chin and upper neck, face fills 70-85% of each cell, no shoulders "
        "below the neck, no chest, no torso, no arms, no hands, no full-body figure. Same facial geometry, hairline, "
        "hairstyle, eye color and skin tone, centered in each cell, pure solid white background (#FFFFFF), no text or labels."
    ),
    "prop_grid": (
        "角色设定图，道具与材质细节四宫格，exactly four separate isolated non-character detail panels in a 2x2 grid: "
        "jewelry/accessory, handheld prop, shoe/footwear, and garment fastener/trim/fabric/material. IMAGE 1 is the "
        "identity truth. Use only details visible in the identity reference. Macro product detail, clean white studio "
        "background (#FFFFFF), no face, head, portrait, person, torso, limbs or full-body figure, no text or labels."
    ),
}


def _fast_prompt_nodes(graph: Graph, prompt_builder: str, title_prefix: str) -> dict[str, list[Any]]:
    """Build Fast prompts from the shared identity output of the prompt node.

    StringConcatenate is a built-in ComfyUI node, so the same prompt contract is reused
    without duplicating the user's identity brief.
    """
    identity = link(prompt_builder, PROMPT_IDENTITY)
    return {
        name: graph.add(
            "StringConcatenate",
            {"string_a": identity, "string_b": suffix, "delimiter": "\n"},
            f"{title_prefix} {name.replace('_', ' ')} prompt",
        )
        for name, suffix in FAST_PROMPT_SUFFIXES.items()
    }


def _qwen_fast_followups(
    graph: Graph,
    *,
    fast_prompts: dict[str, list[Any]],
    prompt_builder: str,
    seed: str,
    body_front: list[Any],
    body_45: list[Any],
    body_90: list[Any],
    body_sheet: list[Any],
    edit_stack,
    title_prefix: str,
) -> dict[str, list[Any]]:
    """Generate the face strip and four-panel prop grid from the approved body strip."""
    front_reference = graph.add("FluxKontextImageScale", {"image": body_front}, f"{title_prefix} normalize front anchor")
    body_reference = graph.add("FluxKontextImageScale", {"image": body_sheet}, f"{title_prefix} normalize body truth")
    clip, vae, model, negative = edit_stack
    prop_negative_text = graph.add(
        "TextEncodeQwenImageEditPlus",
        {"prompt": link(prompt_builder, PROMPT_PROP_NEGATIVE), "clip": link(clip)},
        f"{title_prefix} prop-only negative conditioning",
    )
    prop_negative = graph.add(
        "FluxKontextMultiReferenceLatentMethod",
        {"reference_latents_method": "index_timestep_zero", "conditioning": link(prop_negative_text)},
        f"{title_prefix} prop-only negative reference method",
    )

    face_latent = graph.add(
        "EmptySD3LatentImage", {"width": FAST_FACE_GRID_WIDTH, "height": FAST_FACE_GRID_HEIGHT, "batch_size": 1},
        f"{title_prefix} three-view face strip canvas",
    )
    face_prompt = graph.add(
        "TextEncodeQwenImageEditPlus",
        {"prompt": link(fast_prompts["face_views"]), "clip": link(clip), "vae": link(vae), "image1": link(front_reference), "image2": link(body_reference)},
        f"{title_prefix} three-view face conditioning",
    )
    face_positive = graph.add("FluxKontextMultiReferenceLatentMethod", {"reference_latents_method": "index_timestep_zero", "conditioning": link(face_prompt)}, f"{title_prefix} face reference method")
    face_sampler = graph.add(
        "KSampler",
        {"seed": link(seed), "steps": 4, "cfg": 1.0, "sampler_name": "euler", "scheduler": "simple", "denoise": 1.0, "model": link(model), "positive": link(face_positive), "negative": link(negative), "latent_image": link(face_latent)},
        f"{title_prefix} three-view face sampler",
    )
    face_sheet = graph.add("VAEDecode", {"samples": link(face_sampler), "vae": link(vae)}, f"{title_prefix} three-view face strip")
    face_split = graph.add("EZ_CharacterStripSplitter", {"image": link(face_sheet)}, f"{title_prefix} split three-view face strip")

    prop_latent = graph.add("EmptySD3LatentImage", {"width": FAST_PROP_GRID_WIDTH, "height": FAST_PROP_GRID_HEIGHT, "batch_size": 1}, f"{title_prefix} prop grid canvas")
    prop_prompt = graph.add(
        "TextEncodeQwenImageEditPlus",
        {"prompt": link(fast_prompts["prop_grid"]), "clip": link(clip), "vae": link(vae), "image1": link(front_reference), "image2": link(body_reference)},
        f"{title_prefix} prop grid conditioning",
    )
    prop_positive = graph.add("FluxKontextMultiReferenceLatentMethod", {"reference_latents_method": "index_timestep_zero", "conditioning": link(prop_prompt)}, f"{title_prefix} prop grid reference method")
    prop_sampler = graph.add(
        "KSampler",
        {"seed": link(seed), "steps": 4, "cfg": 1.0, "sampler_name": "euler", "scheduler": "simple", "denoise": 1.0, "model": link(model), "positive": link(prop_positive), "negative": link(prop_negative), "latent_image": link(prop_latent)},
        f"{title_prefix} prop grid sampler",
    )
    prop_sheet = graph.add("VAEDecode", {"samples": link(prop_sampler), "vae": link(vae)}, f"{title_prefix} prop grid")
    prop_cells = _split_four_grid(graph, link(prop_sheet), FAST_PROP_GRID_WIDTH, FAST_PROP_GRID_HEIGHT, f"{title_prefix} split prop grid")
    return {
        "hero": body_front,
        "body_45": body_45,
        "body_90": body_90,
        "face_front": link(face_split, 0),
        "face_45": link(face_split, 1),
        "face_90": link(face_split, 2),
        "prop_1": prop_cells[0],
        "prop_2": prop_cells[1],
        "prop_3": prop_cells[2],
        "prop_4": prop_cells[3],
    }


def _qwen_fast_image_views(graph: Graph, hero: list[Any], prompt_builder: str, seed: str) -> dict[str, list[Any]]:
    clip, vae, model, negative = _qwen_edit_stack(graph, "Fast body three-view", prompt_builder)
    fast_prompts = _fast_prompt_nodes(graph, prompt_builder, "Fast Qwen image")
    hero_scaled = graph.add("FluxKontextImageScale", {"image": hero}, "Fast normalize uploaded identity reference")
    latent = graph.add(
        "EmptySD3LatentImage",
        {"width": FAST_BODY_PAIR_WIDTH, "height": FAST_BODY_PAIR_HEIGHT, "batch_size": 1},
        "Fast three-view body strip canvas",
    )
    prompt = graph.add(
        "TextEncodeQwenImageEditPlus",
        {
            "prompt": link(fast_prompts["body_views"]),
            "clip": link(clip), "vae": link(vae), "image1": link(hero_scaled),
        },
        "Fast three-view body conditioning",
    )
    positive = graph.add(
        "FluxKontextMultiReferenceLatentMethod",
        {"reference_latents_method": "index_timestep_zero", "conditioning": link(prompt)},
        "Fast three-view body reference method",
    )
    sampler = graph.add(
        "KSampler",
        {
            "seed": link(seed), "steps": 4, "cfg": 1.0, "sampler_name": "euler", "scheduler": "simple",
            "denoise": 1.0, "model": link(model), "positive": link(positive), "negative": link(negative),
            "latent_image": link(latent),
        },
        "Fast three-view body sampler",
    )
    sheet = graph.add("VAEDecode", {"samples": link(sampler), "vae": link(vae)}, "Fast three-view body strip")
    body_front, body_45, body_90 = _split_sheet(graph, link(sheet), "Fast split three-view body strip")
    return _qwen_fast_followups(graph, fast_prompts=fast_prompts, prompt_builder=prompt_builder, seed=seed, body_front=body_front, body_45=body_45, body_90=body_90, body_sheet=link(sheet), edit_stack=(clip, vae, model, negative), title_prefix="Fast Qwen image")


def _qwen_fast_text_views(graph: Graph, prompt_builder: str, seed: str) -> dict[str, list[Any]]:
    clip = graph.add(
        "CLIPLoader",
        {"clip_name": "qwen_2.5_vl_7b_fp8_scaled.safetensors", "type": "qwen_image", "device": "default"},
        "Fast text three-view Qwen encoder",
    )
    vae = graph.add("VAELoader", {"vae_name": "qwen_image_vae.safetensors"}, "Fast text three-view Qwen VAE")
    unet = graph.add(
        "UNETLoader",
        {"unet_name": "qwen_image_2512_fp8_e4m3fn.safetensors", "weight_dtype": "default"},
        "Fast text three-view Qwen Image 2512",
    )
    lora = graph.add(
        "LoraLoaderModelOnly",
        {
            "lora_name": "Qwen-Image-fp8-e4m3fn-Lightning-4steps-V1.0-bf16.safetensors",
            "strength_model": 1.0, "model": link(unet),
        },
        "Fast text Qwen 4-step LoRA",
    )
    model = graph.add("ModelSamplingAuraFlow", {"shift": 3.1, "model": link(lora)}, "Fast text Qwen AuraFlow")
    fast_prompts = _fast_prompt_nodes(graph, prompt_builder, "Fast Qwen text")
    positive = graph.add("CLIPTextEncode", {"text": link(fast_prompts["body_views"]), "clip": link(clip)}, "Fast text three-view body prompt")
    negative = graph.add("CLIPTextEncode", {"text": link(prompt_builder, PROMPT_NEGATIVE), "clip": link(clip)}, "Fast text negative prompt")
    latent = graph.add(
        "EmptySD3LatentImage",
        {"width": FAST_BODY_PAIR_WIDTH, "height": FAST_BODY_PAIR_HEIGHT, "batch_size": 1},
        "Fast text three-view body strip canvas",
    )
    sampler = graph.add(
        "KSampler",
        {
            "seed": link(seed), "steps": 4, "cfg": 1.0, "sampler_name": "euler", "scheduler": "simple",
            "denoise": 1.0, "model": link(model), "positive": link(positive), "negative": link(negative),
            "latent_image": link(latent),
        },
        "Fast text three-view body sampler",
    )
    sheet = graph.add("VAEDecode", {"samples": link(sampler), "vae": link(vae)}, "Fast text three-view body strip")
    body_front, body_45, body_90 = _split_sheet(graph, link(sheet), "Fast text split three-view body strip")
    edit_stack = _qwen_edit_stack(graph, "Fast Qwen text", prompt_builder)
    return _qwen_fast_followups(graph, fast_prompts=fast_prompts, prompt_builder=prompt_builder, seed=seed, body_front=body_front, body_45=body_45, body_90=body_90, body_sheet=link(sheet), edit_stack=edit_stack, title_prefix="Fast Qwen text")


def _firered_sheet_views(
    graph: Graph,
    hero: list[Any],
    pose_strip: list[Any],
    prompt_builder: str,
    seed: str,
) -> dict[str, list[Any]]:
    clip = graph.add(
        "CLIPLoader",
        {"clip_name": "qwen_2.5_vl_7b_fp8_scaled.safetensors", "type": "qwen_image", "device": "default"},
        "FireRed Qwen image encoder",
    )
    vae = graph.add("VAELoader", {"vae_name": "qwen_image_vae.safetensors"}, "FireRed image VAE")
    hero_scaled = graph.add("FluxKontextImageScale", {"image": hero}, "Normalize FireRed identity reference")
    unet = graph.add(
        "UNETLoader",
        {"unet_name": "FireRed-Image-Edit-1.1-transformer.safetensors", "weight_dtype": "default"},
        "FireRed Image Edit 1.1",
    )
    lightning = graph.add(
        "LoraLoaderModelOnly",
        {
            "lora_name": "FireRed-Image-Edit-1.1-Lightning-8steps-v1.2.safetensors",
            "strength_model": 1.0,
            "model": link(unet),
        },
        "FireRed 8-step LoRA",
    )
    sampled_model = graph.add("ModelSamplingAuraFlow", {"shift": 3.1, "model": link(lightning)}, "FireRed AuraFlow")
    model = graph.add("CFGNorm", {"strength": 1.0, "model": link(sampled_model)}, "FireRed CFG norm")
    body_latent = graph.add(
        "EmptySD3LatentImage",
        {"width": BODY_SHEET_WIDTH, "height": BODY_SHEET_HEIGHT, "batch_size": 1},
        "FireRed 3x9:16 body strip canvas",
    )
    face_latent = graph.add(
        "EmptySD3LatentImage",
        {"width": FACE_SHEET_WIDTH, "height": FACE_SHEET_HEIGHT, "batch_size": 1},
        "FireRed 4x3:4 head strip canvas",
    )
    body_conditioning = graph.add(
        "TextEncodeQwenImageEditPlus",
        {
            "prompt": link(prompt_builder, PROMPT_BODY_SHEET), "clip": link(clip), "vae": link(vae),
            "image1": link(hero_scaled), "image2": pose_strip,
        },
        "FireRed Hero + OpenPose turnaround conditioning",
    )
    body_negative = graph.add(
        "TextEncodeQwenImageEditPlus",
        {"prompt": link(prompt_builder, PROMPT_SHEET_NEGATIVE), "clip": link(clip), "vae": link(vae), "image1": link(hero_scaled)},
        "FireRed sheet negative conditioning",
    )
    body_sampler = graph.add(
        "KSampler",
        {
            "seed": link(seed), "steps": 8, "cfg": 1.0, "sampler_name": "euler", "scheduler": "simple",
            "denoise": 1.0, "model": link(model), "positive": link(body_conditioning),
            "negative": link(body_negative), "latent_image": link(body_latent),
        },
        "FireRed one-pass turnaround sampler",
    )
    body_sheet = graph.add("VAEDecode", {"samples": link(body_sampler), "vae": link(vae)}, "FireRed turnaround strip")
    face_conditioning = graph.add(
        "TextEncodeQwenImageEditPlus",
        {
            "prompt": link(prompt_builder, PROMPT_FACE_SHEET), "clip": link(clip), "vae": link(vae),
            "image1": link(hero_scaled), "image2": link(body_sheet),
        },
        "FireRed Hero + approved turnaround face conditioning",
    )
    face_sampler = graph.add(
        "KSampler",
        {
            "seed": link(seed), "steps": 8, "cfg": 1.0, "sampler_name": "euler", "scheduler": "simple",
            "denoise": 1.0, "model": link(model), "positive": link(face_conditioning),
            "negative": link(body_negative), "latent_image": link(face_latent),
        },
        "FireRed one-pass face sampler",
    )
    face_sheet = graph.add("VAEDecode", {"samples": link(face_sampler), "vae": link(vae)}, "FireRed face strip")
    return _sheet_outputs(graph, link(body_sheet), link(face_sheet), "FireRed")


def _boogu_sheet_views(
    graph: Graph,
    hero: list[Any],
    pose_strip: list[Any],
    prompt_builder: str,
    seed: str,
) -> dict[str, list[Any]]:
    model = graph.add(
        "UNETLoader",
        {"unet_name": "boogu_image_edit_fp8_scaled.safetensors", "weight_dtype": "default"},
        "Boogu-Image Edit FP8",
    )
    sampled_model = graph.add("ModelSamplingAuraFlow", {"shift": 3.16, "model": link(model)}, "Boogu AuraFlow")
    clip = graph.add(
        "CLIPLoader",
        {"clip_name": "qwen3vl_8b_fp8_scaled.safetensors", "type": "boogu", "device": "default"},
        "Boogu Qwen3-VL encoder",
    )
    vae = graph.add("VAELoader", {"vae_name": "flux1_vae_bf16.safetensors"}, "Boogu VAE")
    body_latent = graph.add(
        "EmptyLatentImage",
        {"width": BODY_SHEET_WIDTH, "height": BODY_SHEET_HEIGHT, "batch_size": 1},
        "Boogu 3x9:16 body strip canvas",
    )
    face_latent = graph.add(
        "EmptyLatentImage",
        {"width": FACE_SHEET_WIDTH, "height": FACE_SHEET_HEIGHT, "batch_size": 1},
        "Boogu 4x3:4 head strip canvas",
    )
    sampler_select = graph.add("KSamplerSelect", {"sampler_name": "dpmpp_2m"}, "Boogu sampler")
    sigmas = graph.add(
        "BasicScheduler",
        {"scheduler": "simple", "steps": 25, "denoise": 1.0, "model": link(sampled_model)},
        "Boogu 25-step schedule",
    )
    body_conditioning = graph.add(
        "TextEncodeBooguEdit",
        {
            "prompt": link(prompt_builder, PROMPT_BODY_SHEET), "negative_prompt": link(prompt_builder, PROMPT_SHEET_NEGATIVE),
            "clip": link(clip), "vae": link(vae), "images.image_1": hero, "images.image_2": pose_strip,
        },
        "Boogu Hero + OpenPose turnaround conditioning",
    )
    body_sampler = graph.add(
        "SamplerCustom",
        {
            "add_noise": True, "noise_seed": link(seed), "cfg": 3.5, "model": link(model),
            "positive": link(body_conditioning, 0), "negative": link(body_conditioning, 1),
            "sampler": link(sampler_select), "sigmas": link(sigmas), "latent_image": link(body_latent),
        },
        "Boogu one-pass turnaround sampler",
    )
    body_sheet = graph.add("VAEDecode", {"samples": link(body_sampler), "vae": link(vae)}, "Boogu turnaround strip")
    face_conditioning = graph.add(
        "TextEncodeBooguEdit",
        {
            "prompt": link(prompt_builder, PROMPT_FACE_SHEET), "negative_prompt": link(prompt_builder, PROMPT_SHEET_NEGATIVE),
            "clip": link(clip), "vae": link(vae), "images.image_1": hero, "images.image_2": link(body_sheet),
        },
        "Boogu Hero + approved turnaround face conditioning",
    )
    face_sampler = graph.add(
        "SamplerCustom",
        {
            "add_noise": True, "noise_seed": link(seed), "cfg": 3.5, "model": link(model),
            "positive": link(face_conditioning, 0), "negative": link(face_conditioning, 1),
            "sampler": link(sampler_select), "sigmas": link(sigmas), "latent_image": link(face_latent),
        },
        "Boogu one-pass face sampler",
    )
    face_sheet = graph.add("VAEDecode", {"samples": link(face_sampler), "vae": link(vae)}, "Boogu face strip")
    return _sheet_outputs(graph, link(body_sheet), link(face_sheet), "Boogu")


def _flux2_sheet_sample(
    graph: Graph,
    *,
    model: str,
    clip: str,
    vae: str,
    prompt: list[Any],
    references: list[list[Any]],
    seed: str,
    title: str,
    width: int,
    height: int,
) -> list[Any]:
    encoded = graph.add("CLIPTextEncode", {"text": prompt, "clip": link(clip)}, f"{title} prompt")
    guided = graph.add("FluxGuidance", {"guidance": 4.0, "conditioning": link(encoded)}, f"{title} guidance")
    conditioned = graph.add(
        "FluxKontextMultiReferenceLatentMethod",
        {"reference_latents_method": "index", "conditioning": link(guided)},
        f"{title} reference method",
    )
    for index, reference in enumerate(references, start=1):
        scaled = graph.add(
            "ImageScaleToTotalPixels",
            {"image": reference, "upscale_method": "lanczos", "megapixels": 1.0, "resolution_steps": 1},
            f"{title} reference {index} scale",
        )
        encoded_reference = graph.add(
            "VAEEncode", {"pixels": link(scaled), "vae": link(vae)}, f"{title} reference {index} latent"
        )
        conditioned = graph.add(
            "ReferenceLatent",
            {"conditioning": link(conditioned), "latent": link(encoded_reference)},
            f"{title} attach reference {index}",
        )
    latent = graph.add(
        "EmptyFlux2LatentImage",
        {"width": width, "height": height, "batch_size": 1},
        f"{title} canvas",
    )
    noise = graph.add("RandomNoise", {"noise_seed": link(seed)}, f"{title} noise")
    sampler = graph.add("KSamplerSelect", {"sampler_name": "euler"}, f"{title} sampler")
    sigmas = graph.add(
        "Flux2Scheduler", {"steps": 8, "width": width, "height": height}, f"{title} schedule"
    )
    guider = graph.add("BasicGuider", {"model": link(model), "conditioning": link(conditioned)}, f"{title} guider")
    sampled = graph.add(
        "SamplerCustomAdvanced",
        {
            "noise": link(noise), "guider": link(guider), "sampler": link(sampler), "sigmas": link(sigmas),
            "latent_image": link(latent),
        },
        f"{title} sample",
    )
    decoded = graph.add("VAEDecode", {"samples": link(sampled), "vae": link(vae)}, title)
    return link(decoded)


def _flux2_sheet_views(
    graph: Graph,
    hero: list[Any],
    pose_strip: list[Any],
    prompt_builder: str,
    seed: str,
) -> dict[str, list[Any]]:
    unet = graph.add(
        "UnetLoaderGGUF", {"unet_name": "gguf/flux2-dev-city96-Q4_K_M.gguf"}, "Flux2 Dev Turbo Q4"
    )
    turbo = graph.add(
        "LoraLoaderModelOnly",
        {"model": link(unet), "lora_name": "Flux_2-Turbo-LoRA_comfyui.safetensors", "strength_model": 1.0},
        "Flux2 Turbo LoRA",
    )
    model = graph.add("FluxKVCache", {"model": link(turbo)}, "Flux2 reference KV cache")
    clip = graph.add(
        "CLIPLoader",
        {"clip_name": "mistral_3_small_flux2_bf16.safetensors", "type": "flux2", "device": "default"},
        "Flux2 text encoder",
    )
    vae = graph.add("VAELoader", {"vae_name": "flux2-vae.safetensors"}, "Flux2 VAE")
    body_sheet = _flux2_sheet_sample(
        graph, model=model, clip=clip, vae=vae, prompt=link(prompt_builder, PROMPT_BODY_SHEET),
        references=[hero, pose_strip], seed=seed, title="Flux2 turnaround strip",
        width=BODY_SHEET_WIDTH, height=BODY_SHEET_HEIGHT,
    )
    face_sheet = _flux2_sheet_sample(
        graph, model=model, clip=clip, vae=vae, prompt=link(prompt_builder, PROMPT_FACE_SHEET),
        references=[hero, body_sheet], seed=seed, title="Flux2 face strip",
        width=FACE_SHEET_WIDTH, height=FACE_SHEET_HEIGHT,
    )
    return _sheet_outputs(graph, body_sheet, face_sheet, "Flux2")


def _ernie_shared(graph: Graph, prompt_builder: str):
    clip = graph.add(
        "CLIPLoader",
        {"clip_name": "ministral-3-3b.safetensors", "type": "flux2", "device": "default"},
        "ERNIE text encoder",
    )
    vae = graph.add("VAELoader", {"vae_name": "flux2-vae.safetensors"}, "ERNIE VAE")
    model = graph.add(
        "UNETLoader",
        {"unet_name": "ernie-image.safetensors", "weight_dtype": "default"},
        "ERNIE-Image",
    )
    negative = graph.add(
        "CLIPTextEncode",
        {"text": link(prompt_builder, PROMPT_NEGATIVE), "clip": link(clip)},
        "ERNIE negative conditioning",
    )
    return clip, vae, model, negative


def _ernie_views(
    graph: Graph,
    hero: list[Any],
    prompt_builder: str,
    seed: str,
    shared=None,
) -> dict[str, list[Any]]:
    clip, vae, model, negative = shared or _ernie_shared(graph, prompt_builder)
    outputs: dict[str, list[Any]] = {}
    for name in VIEW_NAMES:
        face = name.startswith("face_")
        width, height = (576, 768) if face else (HERO_WIDTH, HERO_HEIGHT)
        scaled = graph.add(
            "ImageScale",
            {
                "image": hero,
                "upscale_method": "lanczos",
                "width": width,
                "height": height,
                "crop": "center",
            },
            f"ERNIE {name} source geometry",
        )
        latent = graph.add("VAEEncode", {"pixels": link(scaled), "vae": link(vae)}, f"ERNIE {name} latent")
        positive = graph.add(
            "CLIPTextEncode",
            {"text": link(prompt_builder, VIEW_PROMPT_OUTPUTS[name]), "clip": link(clip)},
            f"ERNIE {name} prompt",
        )
        sampler = graph.add(
            "KSampler",
            {
                "seed": link(seed),
                "steps": 20,
                "cfg": 4.0,
                "sampler_name": "euler",
                "scheduler": "simple",
                "denoise": 0.72,
                "model": link(model),
                "positive": link(positive),
                "negative": link(negative),
                "latent_image": link(latent),
            },
            f"ERNIE {name} sampler",
        )
        decoded = graph.add("VAEDecode", {"samples": link(sampler), "vae": link(vae)}, f"ERNIE {name}")
        outputs[name] = link(decoded)
    return outputs


def _z_image_outputs(graph: Graph, prompt_builder: str, seed: str) -> dict[str, list[Any]]:
    clip = graph.add(
        "CLIPLoader",
        {"clip_name": "qwen_3_4b.safetensors", "type": "lumina2", "device": "default"},
        "Z-Image text encoder",
    )
    vae = graph.add("VAELoader", {"vae_name": "ae.safetensors"}, "Z-Image VAE")
    model = graph.add(
        "UNETLoader",
        {"unet_name": "z_image_turbo_nvfp4.safetensors", "weight_dtype": "default"},
        "Z-Image Turbo",
    )
    outputs: dict[str, list[Any]] = {}
    prompt_outputs = {"hero": 0, **VIEW_PROMPT_OUTPUTS}
    for name, prompt_output in prompt_outputs.items():
        face = name.startswith("face_")
        width, height = (576, 768) if face else (HERO_WIDTH, HERO_HEIGHT)
        positive = graph.add(
            "CLIPTextEncode",
            {"text": link(prompt_builder, prompt_output), "clip": link(clip)},
            f"Z-Image {name} prompt",
        )
        negative = graph.add("ConditioningZeroOut", {"conditioning": link(positive)}, f"Z-Image {name} negative")
        latent = graph.add(
            "EmptyLatentImage",
            {"width": width, "height": height, "batch_size": 1},
            f"Z-Image {name} canvas",
        )
        sampler = graph.add(
            "KSampler",
            {
                "seed": link(seed),
                "steps": 8,
                "cfg": 1.0,
                "sampler_name": "euler",
                "scheduler": "simple",
                "denoise": 1.0,
                "model": link(model),
                "positive": link(positive),
                "negative": link(negative),
                "latent_image": link(latent),
            },
            f"Z-Image {name} sampler",
        )
        decoded = graph.add("VAEDecode", {"samples": link(sampler), "vae": link(vae)}, f"Z-Image {name}")
        outputs[name] = link(decoded)
    return outputs


def _qwen_hero(graph: Graph, prompt_builder: str, seed: str, clip: str, vae: str) -> list[Any]:
    unet = graph.add(
        "UNETLoader",
        {"unet_name": "qwen_image_2512_fp8_e4m3fn.safetensors", "weight_dtype": "default"},
        "Qwen Image 2512 hero model",
    )
    lora_model = graph.add(
        "LoraLoaderModelOnly",
        {
            "lora_name": "Qwen-Image-fp8-e4m3fn-Lightning-4steps-V1.0-bf16.safetensors",
            "strength_model": 1.0,
            "model": link(unet),
        },
        "Qwen Image 4-step LoRA",
    )
    model = graph.add("ModelSamplingAuraFlow", {"shift": 3.1, "model": link(lora_model)}, "Qwen hero AuraFlow")
    positive = graph.add("CLIPTextEncode", {"text": link(prompt_builder, 0), "clip": link(clip)}, "Qwen hero prompt")
    negative = graph.add("CLIPTextEncode", {"text": link(prompt_builder, PROMPT_NEGATIVE), "clip": link(clip)}, "Qwen hero negative")
    latent = graph.add(
        "EmptySD3LatentImage",
        {"width": HERO_WIDTH, "height": HERO_HEIGHT, "batch_size": 1},
        "Qwen hero canvas",
    )
    sampler = graph.add(
        "KSampler",
        {
            "seed": link(seed),
            "steps": 4,
            "cfg": 1.0,
            "sampler_name": "euler",
            "scheduler": "simple",
            "denoise": 1.0,
            "model": link(model),
            "positive": link(positive),
            "negative": link(negative),
            "latent_image": link(latent),
        },
        "Qwen hero sampler",
    )
    decoded = graph.add("VAEDecode", {"samples": link(sampler), "vae": link(vae)}, "Qwen hero")
    return link(decoded)


def _flux2_hero(
    graph: Graph,
    prompt_builder: str,
    seed: str,
    *,
    model_name: str,
    clip_name: str,
    title: str,
    steps: int,
    use_kv_cache: bool = False,
    guidance: float = 4.0,
) -> list[Any]:
    clip = graph.add(
        "CLIPLoader",
        {"clip_name": clip_name, "type": "flux2", "device": "default"},
        f"{title} text encoder",
    )
    vae = graph.add("VAELoader", {"vae_name": "flux2-vae.safetensors"}, f"{title} VAE")
    unet = graph.add(
        "UnetLoaderGGUF", {"unet_name": model_name}, f"{title} model"
    )
    model = graph.add("FluxKVCache", {"model": link(unet)}, f"{title} KV cache") if use_kv_cache else unet
    encoded = graph.add("CLIPTextEncode", {"text": link(prompt_builder, 0), "clip": link(clip)}, f"{title} prompt")
    guided = graph.add("FluxGuidance", {"guidance": guidance, "conditioning": link(encoded)}, f"{title} guidance")
    guider = graph.add("BasicGuider", {"model": link(model), "conditioning": link(guided)}, f"{title} guider")
    noise = graph.add("RandomNoise", {"noise_seed": link(seed)}, f"{title} noise")
    sampler = graph.add("KSamplerSelect", {"sampler_name": "euler"}, f"{title} sampler")
    sigmas = graph.add("Flux2Scheduler", {"steps": steps, "width": HERO_WIDTH, "height": HERO_HEIGHT}, f"{title} schedule")
    latent = graph.add(
        "EmptyFlux2LatentImage", {"width": HERO_WIDTH, "height": HERO_HEIGHT, "batch_size": 1}, f"{title} canvas"
    )
    sampled = graph.add(
        "SamplerCustomAdvanced",
        {
            "noise": link(noise), "guider": link(guider), "sampler": link(sampler), "sigmas": link(sigmas),
            "latent_image": link(latent),
        },
        f"{title} sample",
    )
    decoded = graph.add("VAEDecode", {"samples": link(sampled), "vae": link(vae)}, title)
    return link(decoded)


def _boogu_hero(
    graph: Graph,
    prompt_builder: str,
    seed: str,
    *,
    model_name: str,
    title: str,
    steps: int,
) -> list[Any]:
    unet = graph.add(
        "UNETLoader", {"unet_name": model_name, "weight_dtype": "default"}, f"{title} model",
    )
    model = graph.add("ModelSamplingAuraFlow", {"shift": 3.16, "model": link(unet)}, f"{title} AuraFlow")
    clip = graph.add(
        "CLIPLoader",
        {"clip_name": "qwen3vl_8b_fp8_scaled.safetensors", "type": "boogu", "device": "default"},
        f"{title} text encoder",
    )
    vae = graph.add("VAELoader", {"vae_name": "flux1_vae_bf16.safetensors"}, f"{title} VAE")
    positive = graph.add("CLIPTextEncode", {"text": link(prompt_builder, 0), "clip": link(clip)}, f"{title} prompt")
    negative = graph.add("CLIPTextEncode", {"text": link(prompt_builder, PROMPT_NEGATIVE), "clip": link(clip)}, f"{title} negative")
    latent = graph.add("EmptySD3LatentImage", {"width": HERO_WIDTH, "height": HERO_HEIGHT, "batch_size": 1}, f"{title} canvas")
    sampler = graph.add(
        "KSampler",
        {
            "seed": link(seed), "steps": steps, "cfg": 4.0, "sampler_name": "euler", "scheduler": "simple",
            "denoise": 1.0, "model": link(model), "positive": link(positive), "negative": link(negative),
            "latent_image": link(latent),
        },
        f"{title} sampler",
    )
    decoded = graph.add("VAEDecode", {"samples": link(sampler), "vae": link(vae)}, title)
    return link(decoded)


def _krea2_hero(
    graph: Graph,
    prompt_builder: str,
    seed: str,
    *,
    model_name: str,
    title: str,
    steps: int,
    lora_name: str | None = None,
    cfg: float = 1.0,
) -> list[Any]:
    unet = graph.add(
        "UNETLoader", {"unet_name": model_name, "weight_dtype": "default"}, f"{title} model",
    )
    if lora_name:
        unet = graph.add(
            "LoraLoaderModelOnly",
            {"model": link(unet), "lora_name": lora_name, "strength_model": 1.0},
            f"{title} detail LoRA",
        )
    clip = graph.add(
        "CLIPLoader",
        {"clip_name": "qwen3vl_4b_fp8_scaled.safetensors", "type": "krea2", "device": "default"},
        f"{title} text encoder",
    )
    vae = graph.add("VAELoader", {"vae_name": "qwen_image_vae.safetensors"}, f"{title} VAE")
    positive = graph.add("CLIPTextEncode", {"text": link(prompt_builder, 0), "clip": link(clip)}, f"{title} prompt")
    negative = graph.add("CLIPTextEncode", {"text": "", "clip": link(clip)}, f"{title} empty negative")
    latent = graph.add("EmptyLatentImage", {"width": HERO_WIDTH, "height": HERO_HEIGHT, "batch_size": 1}, f"{title} canvas")
    sampler = graph.add(
        "KSampler",
        {
            "seed": link(seed), "steps": steps, "cfg": cfg, "sampler_name": "euler", "scheduler": "simple",
            "denoise": 1.0, "model": link(unet), "positive": link(positive), "negative": link(negative),
            "latent_image": link(latent),
        },
        f"{title} sampler",
    )
    decoded = graph.add("VAEDecode", {"samples": link(sampler), "vae": link(vae)}, title)
    return link(decoded)


def _standard_hero(
    graph: Graph,
    prompt_builder: str,
    seed: str,
    *,
    model_name: str,
    clip_name: str,
    clip_type: str,
    vae_name: str,
    title: str,
    steps: int,
    cfg: float,
    sampler_name: str = "euler",
    aura_shift: float | None = None,
    clip_class: str = "CLIPLoader",
    model_class: str = "UNETLoader",
) -> list[Any]:
    model = graph.add(
        model_class,
        {"unet_name": model_name, "weight_dtype": "default"},
        f"{title} model",
    )
    if aura_shift is not None:
        model = graph.add("ModelSamplingAuraFlow", {"shift": aura_shift, "model": link(model)}, f"{title} AuraFlow")
    clip_inputs = {"clip_name": clip_name, "type": clip_type, "device": "default"}
    if clip_class == "ZEngineerCLIPLoaderGGUF":
        clip_inputs = {"gguf_name": clip_name, "device": "default"}
    clip = graph.add(clip_class, clip_inputs, f"{title} text encoder")
    vae = graph.add("VAELoader", {"vae_name": vae_name}, f"{title} VAE")
    positive = graph.add("CLIPTextEncode", {"text": link(prompt_builder, 0), "clip": link(clip)}, f"{title} prompt")
    negative = graph.add(
        "CLIPTextEncode",
        {"text": link(prompt_builder, PROMPT_NEGATIVE), "clip": link(clip)},
        f"{title} negative",
    )
    latent = graph.add(
        "EmptySD3LatentImage",
        {"width": HERO_WIDTH, "height": HERO_HEIGHT, "batch_size": 1},
        f"{title} canvas",
    )
    sampler = graph.add(
        "KSampler",
        {
            "seed": link(seed),
            "steps": steps,
            "cfg": cfg,
            "sampler_name": sampler_name,
            "scheduler": "simple",
            "denoise": 1.0,
            "model": link(model),
            "positive": link(positive),
            "negative": link(negative),
            "latent_image": link(latent),
        },
        f"{title} sampler",
    )
    decoded = graph.add("VAEDecode", {"samples": link(sampler), "vae": link(vae)}, title)
    return link(decoded)


def _ideogram4_hero(graph: Graph, prompt_builder: str, seed: str) -> list[Any]:
    clip = graph.add(
        "CLIPLoader",
        {"clip_name": "qwen3vl_8b_nvfp4.safetensors", "type": "ideogram4", "device": "default"},
        "Ideogram4 text encoder",
    )
    vae = graph.add("VAELoader", {"vae_name": "flux2-vae.safetensors"}, "Ideogram4 VAE")
    positive = graph.add("CLIPTextEncode", {"text": link(prompt_builder, 0), "clip": link(clip)}, "Ideogram4 prompt")
    negative = graph.add("ConditioningZeroOut", {"conditioning": link(positive)}, "Ideogram4 negative")
    model = graph.add(
        "UNETLoader",
        {"unet_name": "ideogram4_nvfp4_mixed.safetensors", "weight_dtype": "default"},
        "Ideogram4 model",
    )
    model_negative = graph.add(
        "UNETLoader",
        {"unet_name": "ideogram4_unconditional_nvfp4_mixed.safetensors", "weight_dtype": "default"},
        "Ideogram4 unconditional model",
    )
    overridden = graph.add(
        "CFGOverride",
        {"model": link(model), "cfg": 3.0, "start_percent": 0.7, "end_percent": 1.0},
        "Ideogram4 CFG override",
    )
    guider = graph.add(
        "DualModelGuider",
        {
            "model": link(overridden),
            "positive": link(positive),
            "model_negative": link(model_negative),
            "negative": link(negative),
            "cfg": 7.0,
        },
        "Ideogram4 dual model guider",
    )
    noise = graph.add("RandomNoise", {"noise_seed": link(seed)}, "Ideogram4 noise")
    sampler = graph.add("KSamplerSelect", {"sampler_name": "euler"}, "Ideogram4 sampler")
    sigmas = graph.add(
        "Ideogram4Scheduler",
        {"steps": 20, "width": HERO_WIDTH, "height": HERO_HEIGHT, "mu": 0.0, "std": 1.75},
        "Ideogram4 schedule",
    )
    latent = graph.add(
        "EmptyFlux2LatentImage",
        {"width": HERO_WIDTH, "height": HERO_HEIGHT, "batch_size": 1},
        "Ideogram4 canvas",
    )
    sampled = graph.add(
        "SamplerCustomAdvanced",
        {
            "noise": link(noise), "guider": link(guider), "sampler": link(sampler), "sigmas": link(sigmas),
            "latent_image": link(latent),
        },
        "Ideogram4 sample",
    )
    decoded = graph.add("VAEDecode", {"samples": link(sampled), "vae": link(vae)}, "Ideogram4 hero")
    return link(decoded)


def _bernini_hero(graph: Graph, prompt_builder: str, seed: str) -> list[Any]:
    node = graph.add(
        "RHBerniniFullTextToImage",
        {
            "prompt": link(prompt_builder, 0),
            "negative_prompt": link(prompt_builder, PROMPT_NEGATIVE),
            "width": HERO_WIDTH,
            "height": HERO_HEIGHT,
            "steps": 4,
            "quality_preset": "standard",
            "acceleration": "none",
            "memory_mode": "low_vram_unload",
            "seed": link(seed),
        },
        "Bernini-R hero",
    )
    return link(node)


def _ernie_hero(graph: Graph, prompt_builder: str, seed: str, shared) -> list[Any]:
    clip, vae, model, negative = shared
    positive = graph.add("CLIPTextEncode", {"text": link(prompt_builder, 0), "clip": link(clip)}, "ERNIE hero prompt")
    latent = graph.add(
        "EmptyFlux2LatentImage",
        {"width": HERO_WIDTH, "height": HERO_HEIGHT, "batch_size": 1},
        "ERNIE hero canvas",
    )
    sampler = graph.add(
        "KSampler",
        {
            "seed": link(seed),
            "steps": 20,
            "cfg": 4.0,
            "sampler_name": "euler",
            "scheduler": "simple",
            "denoise": 1.0,
            "model": link(model),
            "positive": link(positive),
            "negative": link(negative),
            "latent_image": link(latent),
        },
        "ERNIE hero sampler",
    )
    decoded = graph.add("VAEDecode", {"samples": link(sampler), "vae": link(vae)}, "ERNIE hero")
    return link(decoded)


def _lazy_switch(graph: Graph, selector: str, title: str, **branches) -> list[Any]:
    inputs = {"model_family": link(selector)}
    inputs.update({key: value for key, value in branches.items() if value is not None})
    node = graph.add("EZ_CharacterLazyImageSwitch", inputs, title)
    return link(node)


def _lazy_hero_switch(graph: Graph, selector: str, **branches) -> list[Any]:
    inputs = {"hero_model": link(selector)}
    inputs.update({key: value for key, value in branches.items() if value is not None})
    node = graph.add("EZ_CharacterLazyHeroSwitch", inputs, "Select Hero generation model")
    return link(node)


def _finish(
    graph: Graph,
    prompt_builder: str,
    selector: str,
    hero: list[Any],
    families: dict[str, dict[str, list[Any]]],
    *,
    filename_prefix: str,
    layout_path: Path = LAYOUT_PATH,
    composer_image_overrides: dict[str, list[Any]] | None = None,
    seed: str | None = None,
    upscale: bool = False,
) -> tuple[str, str]:
    selected_views: dict[str, list[Any]] = {}
    for name in VIEW_NAMES:
        selected_views[name] = _lazy_switch(
            graph,
            selector,
            f"Select {name} adapter output",
            qwen=families.get("qwen", {}).get(name),
            firered=families.get("firered", {}).get(name),
            boogu=families.get("boogu", {}).get(name),
            flux2=families.get("flux2", {}).get(name),
            ernie=families.get("ernie", {}).get(name),
            z_image=families.get("z_image", {}).get(name),
            sd15_faceid=families.get("sd15_faceid", {}).get(name),
        )
    gate = graph.add(
        "EZ_CharacterGeometryGate",
        {
            "hero": hero,
            **selected_views,
            "strict": True,
            "body_height_tolerance": 0.15,
        },
        "Fail closed on cropped or mis-scaled views",
    )
    gated_views = {
        "body_45": link(gate, 1),
        "body_90": link(gate, 2),
        "face_front": link(gate, 3),
        "face_45": link(gate, 4),
        "face_90": link(gate, 5),
        "prop_1": link(gate, 6),
        "prop_2": link(gate, 7),
        "prop_3": link(gate, 8),
        "prop_4": link(gate, 9),
    }
    layout_json = layout_path.read_text(encoding="utf-8")
    composer_images = {
        "hero": link(gate, 0),
        **gated_views,
    }
    if composer_image_overrides:
        composer_images.update(composer_image_overrides)
    composer = graph.add(
        "EZ_CharacterCardComposer",
        {
            **composer_images,
            "title": "",
            "notes": "Generated from one identity anchor. Review unseen back-side details before production use.",
            "layout_json": layout_json,
        },
        "Compose final character card",
    )
    final_image = link(composer)
    if upscale:
        if not seed:
            raise ValueError("SeedVR2 final upscale requires the shared character seed")
        dit = graph.add(
            "SeedVR2LoadDiTModel",
            {
                "model": "seedvr2_ema_7b_sharp-Q4_K_M.gguf",
                "device": "cuda:0",
                "blocks_to_swap": 0,
                "swap_io_components": False,
                "offload_device": "cpu",
                "cache_model": True,
                "attention_mode": "sageattn_3",
            },
            "SeedVR2 sharp DiT",
        )
        vae = graph.add(
            "SeedVR2LoadVAEModel",
            {
                "model": "ema_vae_fp16.safetensors",
                "device": "cuda:0",
                "encode_tiled": False,
                "encode_tile_size": 1024,
                "encode_tile_overlap": 128,
                "decode_tiled": False,
                "decode_tile_size": 1024,
                "decode_tile_overlap": 128,
                "tile_debug": "false",
                "offload_device": "cpu",
                "cache_model": True,
            },
            "SeedVR2 VAE",
        )
        final_image = link(
            graph.add(
                "SeedVR2VideoUpscaler",
                {
                    "seed": link(seed),
                    "resolution": 4096,
                    "max_resolution": 4096,
                    "batch_size": 1,
                    "uniform_batch_size": False,
                    "color_correction": "lab",
                    "temporal_overlap": 0,
                    "prepend_frames": 0,
                    "input_noise_scale": 0,
                    "latent_noise_scale": 0,
                    "offload_device": "cpu",
                    "enable_debug": False,
                    "image": link(composer),
                    "dit": link(dit),
                    "vae": link(vae),
                },
                "SeedVR2 4K final detail refinement",
            )
        )
    save = graph.add(
        "SaveImage",
        {"images": final_image, "filename_prefix": filename_prefix},
        "Save final character card",
    )
    return composer, save


def build_fast_image_workflow() -> tuple[dict[str, Any], dict[str, Any]]:
    graph = Graph()
    prompt_builder, selector, seed = _common_header(graph)
    reference = graph.add("LoadImage", {"image": "example.png"}, "Character reference image")
    qwen = _qwen_fast_image_views(graph, link(reference), prompt_builder, seed)
    hero = qwen.pop("hero")
    _finish(
        graph,
        prompt_builder,
        selector,
        hero,
        {"qwen": qwen},
        filename_prefix="character-card/fast-image",
        layout_path=FAST_LAYOUT_PATH,
    )
    config = build_config(
        "character_card_fast_3shot_image.json",
        graph.nodes,
        prompt_builder,
        selector,
        seed,
        image_node=reference,
        model_options=[MODEL_QWEN],
    )
    return graph.nodes, config


def build_fast_text_workflow() -> tuple[dict[str, Any], dict[str, Any]]:
    graph = Graph()
    prompt_builder, selector, seed = _common_header(graph)
    qwen = _qwen_fast_text_views(graph, prompt_builder, seed)
    hero = qwen.pop("hero")
    _finish(
        graph,
        prompt_builder,
        selector,
        hero,
        {"qwen": qwen},
        filename_prefix="character-card/fast-text",
        layout_path=FAST_LAYOUT_PATH,
    )
    config = build_config(
        "character_card_fast_3shot_text.json",
        graph.nodes,
        prompt_builder,
        selector,
        seed,
        image_node=None,
        model_options=[MODEL_QWEN],
    )
    return graph.nodes, config


def build_image_workflow() -> tuple[dict[str, Any], dict[str, Any]]:
    graph = Graph()
    prompt_builder, selector, seed = _common_header(graph)
    reference = graph.add("LoadImage", {"image": "example.png"}, "Character reference image")
    hero = link(reference)
    qwen = _qwen_multi_angle_views(graph, hero, prompt_builder, seed)
    _finish(
        graph,
        prompt_builder,
        selector,
        hero,
        {"qwen": qwen},
        filename_prefix="character-card/image",
        layout_path=BASE_LAYOUT_PATH,
        seed=seed,
        upscale=True,
    )
    config = build_config(
        "character_card_multi_model_image.json",
        graph.nodes,
        prompt_builder,
        selector,
        seed,
        image_node=reference,
        model_options=[MODEL_QWEN],
    )
    return graph.nodes, config


def build_text_workflow() -> tuple[dict[str, Any], dict[str, Any]]:
    graph = Graph()
    prompt_builder, selector, seed = _common_header(graph)
    hero_selector = graph.add(
        "EZ_CharacterHeroModelSelector", {"hero_model": HERO_QWEN}, "Hero generation model"
    )

    q_clip = graph.add(
        "CLIPLoader",
        {"clip_name": "qwen_2.5_vl_7b_fp8_scaled.safetensors", "type": "qwen_image", "device": "default"},
        "Qwen image encoder",
    )
    q_vae = graph.add("VAELoader", {"vae_name": "qwen_image_vae.safetensors"}, "Qwen image VAE")
    qwen_hero = _qwen_hero(graph, prompt_builder, seed, q_clip, q_vae)
    hero_branches = {
        "qwen": qwen_hero,
        "flux2_klein": _flux2_hero(
            graph, prompt_builder, seed,
            model_name="gguf/Flux-2-Klein-9B-KV-Q4_K_M.gguf",
            clip_name="qwen_3_8b_fp8mixed.safetensors",
            title="Flux2 Klein 9B", steps=4, use_kv_cache=True,
        ),
        "flux2_dev_q4": _flux2_hero(
            graph, prompt_builder, seed,
            model_name="gguf/flux2-dev-city96-Q4_K_M.gguf",
            clip_name="mistral_3_small_flux2_bf16.safetensors",
            title="Flux2 Dev Turbo Q4_K_M", steps=8, guidance=1.2,
        ),
        "flux2_dev_q5": _flux2_hero(
            graph, prompt_builder, seed,
            model_name="gguf/flux2-dev-Q5_K_M.gguf",
            clip_name="mistral_3_small_flux2_bf16.safetensors",
            title="Flux2 Dev Q5_K_M", steps=28,
        ),
        "flux2_dev_q6": _flux2_hero(
            graph, prompt_builder, seed,
            model_name="gguf/flux2-dev-Q6_K.gguf",
            clip_name="mistral_3_small_flux2_bf16.safetensors",
            title="Flux2 Dev Q6_K", steps=28,
        ),
        "boogu_base": _boogu_hero(
            graph, prompt_builder, seed,
            model_name="boogu_image_base_nvfp4.safetensors",
            title="Boogu-Image Base NVFP4", steps=40,
        ),
        "boogu_turbo": _boogu_hero(
            graph, prompt_builder, seed,
            model_name="boogu_image_turbo_nvfp4.safetensors",
            title="Boogu-Image Turbo NVFP4", steps=4,
        ),
        "krea2_base": _krea2_hero(
            graph, prompt_builder, seed,
            model_name="krea2_raw_fp8_scaled.safetensors",
            title="Krea2 Base FP8 Scaled", steps=52, cfg=3.5,
        ),
        "krea2_turbo": _krea2_hero(
            graph, prompt_builder, seed,
            model_name="krea2_turbo_mxfp8.safetensors",
            title="Krea2 Turbo MXFP8", steps=8,
        ),
        "ernie": _standard_hero(
            graph, prompt_builder, seed,
            model_name="ernie-image.safetensors",
            clip_name="ministral-3-3b.safetensors", clip_type="flux2",
            vae_name="flux2-vae.safetensors", title="ERNIE-Image", steps=20, cfg=4.0,
        ),
        "ernie_turbo": _standard_hero(
            graph, prompt_builder, seed,
            model_name="ernie-image-turbo.safetensors",
            clip_name="ministral-3-3b.safetensors", clip_type="flux2",
            vae_name="flux2-vae.safetensors", title="ERNIE-Image Turbo", steps=8, cfg=1.0,
        ),
        "z_image": _standard_hero(
            graph, prompt_builder, seed,
            model_name="z_image_turbo_nvfp4.safetensors",
            clip_name="qwen_3_4b.safetensors", clip_type="lumina2",
            vae_name="ae.safetensors", title="Z-Image Turbo NVFP4", steps=8, cfg=1.0,
            sampler_name="res_multistep", aura_shift=3.0,
        ),
        "z_image_engineer": _standard_hero(
            graph, prompt_builder, seed,
            model_name="z_image_turbo_nvfp4.safetensors",
            clip_name="Z-Image-Engineer-V6-Q4_K_M.gguf", clip_type="lumina2",
            vae_name="ae.safetensors", title="Z-Image Engineer V6 NVFP4", steps=8, cfg=1.0,
            sampler_name="res_multistep", aura_shift=3.0, clip_class="ZEngineerCLIPLoaderGGUF",
        ),
        "ideogram4": _ideogram4_hero(graph, prompt_builder, seed),
        "bernini": _bernini_hero(graph, prompt_builder, seed),
    }
    hero = _lazy_hero_switch(graph, hero_selector, **hero_branches)
    qwen = _qwen_multi_angle_views(graph, hero, prompt_builder, seed)
    _finish(
        graph,
        prompt_builder,
        selector,
        hero,
        {"qwen": qwen},
        filename_prefix="character-card/text",
        layout_path=BASE_LAYOUT_PATH,
        seed=seed,
        upscale=True,
    )
    config = build_config(
        "character_card_multi_model_text.json",
        graph.nodes,
        prompt_builder,
        selector,
        seed,
        image_node=None,
        model_options=[MODEL_QWEN],
        hero_selector=hero_selector,
        hero_options=HERO_OPTIONS,
    )
    return graph.nodes, config


def _is_link(value: Any, nodes: dict[str, Any]) -> bool:
    return (
        isinstance(value, list)
        and len(value) == 2
        and isinstance(value[0], str)
        and value[0] in nodes
        and isinstance(value[1], int)
    )


def _field_type(value: Any) -> str:
    if isinstance(value, bool):
        return "toggle"
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return "number"
    if isinstance(value, str) and "\n" in value:
        return "textarea"
    return "text"


def build_config(
    workflow_name: str,
    nodes: dict[str, Any],
    prompt_builder: str,
    selector: str,
    seed: str,
    *,
    image_node: str | None,
    model_options: list[str],
    hero_selector: str | None = None,
    hero_options: list[str] | None = None,
) -> dict[str, Any]:
    desired: dict[str, dict[str, Any]] = {
        f"{prompt_builder}::prompt": {
            "zone": "user_input", "visible": True, "label": "角色描述", "order": 0, "type": "textarea"
        },
        f"{selector}::model_family": {
            "zone": "user_input", "visible": True, "label": "一致性引擎 / 多角度模型", "order": 2,
            "type": "select", "options": model_options,
        },
        f"{prompt_builder}::style": {
            "zone": "user_input", "visible": True, "label": "视觉风格", "order": 3, "type": "select",
            "options": ["realistic", "anime", "3d", "painterly", "chibi"],
        },
        f"{seed}::value": {
            "zone": "advanced", "visible": True, "label": "锁定 Seed", "order": 0, "type": "number",
            "min": 0, "max": 18446744073709551615,
        },
        f"{prompt_builder}::negative_prompt": {
            "zone": "advanced", "visible": True, "label": "反向提示词", "order": 1, "type": "textarea"
        },
    }
    if image_node:
        desired[f"{image_node}::image"] = {
            "zone": "user_input", "visible": True, "label": "角色参考图", "order": 0, "type": "image"
        }
    if hero_selector:
        desired[f"{hero_selector}::hero_model"] = {
            "zone": "user_input", "visible": True, "label": "Hero 生成模型", "order": 1,
            "type": "select", "options": list(hero_options or []),
        }

    composer_id = next(node_id for node_id, node in nodes.items() if node["class_type"] == "EZ_CharacterCardComposer")
    gate_id = next(node_id for node_id, node in nodes.items() if node["class_type"] == "EZ_CharacterGeometryGate")
    save_id = next(node_id for node_id, node in nodes.items() if node["class_type"] == "SaveImage")
    desired[f"{composer_id}::title"] = {
        "zone": "user_input", "visible": True, "label": "角色卡标题（留空自动生成）", "order": 4, "type": "text"
    }
    desired[f"{composer_id}::notes"] = {
        "zone": "advanced", "visible": True, "label": "角色备注", "order": 2, "type": "textarea"
    }
    desired[f"{gate_id}::strict"] = {
        "zone": "advanced", "visible": True, "label": "严格几何质量门", "order": 3, "type": "toggle"
    }
    desired[f"{gate_id}::body_height_tolerance"] = {
        "zone": "advanced", "visible": True, "label": "三视图身高容差", "order": 4, "type": "number",
        "min": 0.05, "max": 0.4, "step": 0.01,
    }
    desired[f"{save_id}::filename_prefix"] = {
        "zone": "output", "visible": True, "label": "文件名前缀", "order": 0, "type": "text"
    }

    fields: list[dict[str, Any]] = []
    hidden_order = 0
    for node_id, node in nodes.items():
        for input_name, value in node.get("inputs", {}).items():
            if _is_link(value, nodes):
                continue
            key = f"{node_id}::{input_name}"
            if key in desired:
                field = {"key": key, **copy.deepcopy(desired[key])}
            else:
                field = {
                    "key": key,
                    "zone": "hidden",
                    "visible": False,
                    "label": input_name,
                    "order": hidden_order,
                    "type": _field_type(value),
                }
                hidden_order += 1
            field["value"] = value
            fields.append(field)
    return {"version": 1, "workflow": workflow_name, "fields": fields}


def write_outputs() -> None:
    WORKFLOW_DIR.mkdir(parents=True, exist_ok=True)
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    for filename, builder in (
        ("character_card_multi_model_text.json", build_text_workflow),
        ("character_card_multi_model_image.json", build_image_workflow),
        ("character_card_fast_3shot_text.json", build_fast_text_workflow),
        ("character_card_fast_3shot_image.json", build_fast_image_workflow),
    ):
        workflow, config = builder()
        (WORKFLOW_DIR / filename).write_text(
            json.dumps(workflow, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        (CONFIG_DIR / filename).write_text(
            json.dumps(config, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )


if __name__ == "__main__":
    write_outputs()
