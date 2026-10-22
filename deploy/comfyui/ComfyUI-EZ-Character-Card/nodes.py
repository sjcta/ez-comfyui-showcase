"""ComfyUI nodes for deterministic multi-view character-card generation."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import torch
from PIL import Image, ImageDraw

from .ez_character_card.composer import (
    build_layout_report,
    compose_character_card,
    detect_subject_bbox,
    load_layout,
)


STYLE_PROMPTS = {
    "realistic": "realistic character concept art, natural skin texture, physically plausible materials",
    "anime": "anime character design, clean line art, controlled cel shading",
    "3d": "polished 3D character render, soft global illumination, production model-sheet quality",
    "painterly": "painterly character concept art, clean silhouette, refined brushwork",
    "chibi": "chibi character design, consistent cute proportions, clean line art",
}

MODEL_FAMILIES = (
    "Qwen Image Edit 2511",
)

MODEL_INPUTS = {
    "Qwen Image Edit 2511": "qwen",
}

HERO_MODELS = (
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
)

HERO_MODEL_INPUTS = {
    "Qwen Image 2512": "qwen",
    "Flux2 Klein 9B": "flux2_klein",
    "Flux2 Dev Turbo Q4_K_M": "flux2_dev_q4",
    "Flux2 Dev Q5_K_M": "flux2_dev_q5",
    "Flux2 Dev Q6_K": "flux2_dev_q6",
    "Boogu-Image Base NVFP4": "boogu_base",
    "Boogu-Image Turbo NVFP4": "boogu_turbo",
    "Krea2 Base FP8 Scaled": "krea2_base",
    "Krea2 Turbo MXFP8": "krea2_turbo",
    "ERNIE-Image": "ernie",
    "ERNIE-Image Turbo": "ernie_turbo",
    "Z-Image Turbo NVFP4": "z_image",
    "Z-Image Engineer V6 NVFP4": "z_image_engineer",
    "Ideogram4 NVFP4": "ideogram4",
    "Bernini-R Q4_K_M": "bernini",
}

BASE_NEGATIVE = (
    "low quality, blurry, cropped feet, cropped head, extra person, duplicate character, "
    "different outfit, inconsistent colors, inconsistent hairstyle, asymmetrical face, bad anatomy, "
    "different hair length, alternate hairstyle, new hair accessories, extra hair clips, "
    "extra limbs, missing limbs, malformed hands, extra fingers, split composition, inset image, "
    "picture in picture, collage, character sheet, gray background, colored background, gradient background, "
    "textured background, vignette, cast shadow, text, letters, labels, watermark, logo"
)


class EZ_CharacterCardPromptBuilder:
    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "prompt": ("STRING", {"default": "A distinctive character", "multiline": True}),
                "style": (list(STYLE_PROMPTS), {"default": "realistic"}),
                "negative_prompt": ("STRING", {"default": BASE_NEGATIVE, "multiline": True}),
            }
        }

    RETURN_TYPES = ("STRING",) * 16
    RETURN_NAMES = (
        "hero",
        "body_45",
        "body_90",
        "face_front",
        "face_45",
        "face_90",
        "prop_grid",
        "negative",
        "body_sheet",
        "face_sheet",
        "sheet_negative",
        "identity",
        "fast_body_views",
        "fast_face_views",
        "fast_prop_grid",
        "prop_negative",
    )
    FUNCTION = "build"
    CATEGORY = "EZ/Character Card"

    def build(self, prompt, style, negative_prompt):
        identity = str(prompt or "A distinctive character").strip()
        style_prompt = STYLE_PROMPTS.get(style, STYLE_PROMPTS["realistic"])
        common = (
            f"{identity}. {style_prompt}. character design reference, consistent character identity, 角色设定图，"
            "角色一致，same single character, identical identity, hairstyle, outfit, "
            "materials, accessories, body proportions and color palette, neutral studio lighting, "
            "pure solid white background (#FFFFFF), uniform seamless white studio backdrop, evenly lit white "
            "background, clean studio presentation"
        )
        hero = (
            f"{common}, 三视图全身定妆照中的正面0度单独视角，正面朝向镜头，primary orthographic front full-body view, "
            "relaxed A-pose, entire body and feet visible, "
            "centered in a vertical 9:16 frame, generous breathing room around the complete silhouette"
        )
        body_45 = (
            f"{common}, 三视图全身定妆照中的侧面45度单独视角，角色三分之四朝向画面左侧，three-quarter "
            "full-body view turned 45 degrees toward the left edge, neutral A-pose, "
            "entire body and feet visible, centered in a vertical 9:16 frame, leave a generous empty margin "
            "around the complete silhouette"
        )
        body_90 = (
            f"{common}, 三视图全身定妆照中的侧面90度单独视角，角色严格侧面朝向画面左侧，strict full-body "
            "profile facing toward the left edge of the image, neutral A-pose, "
            "entire body and feet visible, centered in a vertical 9:16 frame, leave a generous empty margin "
            "around the complete silhouette"
        )
        face_common = (
            f"{common}. Create one single HEAD-ONLY facial expression reference, "
            "from the crown of the head to just below the chin and upper neck, face fills 70-85% of the frame, "
            "no shoulders below the neck, no chest, no torso, no arms, no hands, no full body, centered vertical 3:4 "
            "close-up with clear eyes, nose, mouth and cheek details"
        )
        face_front = f"{face_common}, 头部表情细节中的正面0度单独视角，straight-on facial close-up, neutral expression with clearly readable facial features, looking at camera"
        face_45 = f"{face_common}, 头部表情细节中的侧面45度单独视角，three-quarter facial close-up turned toward the left edge, clear cheek and nose bridge"
        face_90 = f"{face_common}, 头部表情细节中的侧面90度单独视角，strict profile facial close-up facing toward the left edge, clear nose, lips and chin silhouette"
        prop_grid = (
            f"{identity}. {style_prompt}. CHARACTER DESIGN DETAIL BOARD, 道具与材质细节参考图，2×2四宫格，"
            "exactly four separate isolated detail panels, one non-character object/detail per panel: jewelry or accessory, "
            "handheld prop, shoe or footwear, and garment fastener/trim/fabric/material. Use only details visible in the identity reference. "
            "Macro product-photography detail, clean white studio background, no person, no face, no head, no portrait, "
            "no torso, no arms, no hands, no legs, no full-body figure, no character standing in frame, no labels, no collage outside the four panels"
        )
        negative = str(negative_prompt or BASE_NEGATIVE).strip()
        prop_negative = (
            f"{negative}, face, head, portrait, selfie, person, human figure, character, full body, body, torso, "
            "chest, arms, hands, legs, model wearing the item, standing figure, duplicate object, scenic background"
        )
        body_sheet = (
            f"{identity}. {style_prompt}. IMAGE 1 is the absolute identity, outfit, material and color truth. "
            "IMAGE 2 is an OpenPose spatial guide only. Create one wide seamless turnaround strip containing "
            "exactly THREE equal 9:16 cells from left to right: strict full-body profile facing toward the LEFT "
            "edge, strict full-body profile facing toward the RIGHT edge, strict full-body BACK view. Repeat "
            "the exact same character in all three cells with "
            "identical face, hairstyle, garments, trim, accessories, colors, body proportions and height. "
            "Neutral relaxed A-pose, arms slightly away from torso, feet fully visible, same scale, same ground "
            "line, centered in each third, pure solid white studio background (#FFFFFF), uniform and seamless, "
            "consistent lighting, clean presentation, empty panel space around each figure. Follow the pose "
            "guide for body placement and camera direction while preserving the identity reference colors."
        )
        face_sheet = (
            f"{identity}. {style_prompt}. IMAGE 1 is the absolute face and identity truth. IMAGE 2 is the "
            "approved body turnaround and outfit truth. Create one wide seamless head reference strip with "
            "exactly FOUR equal 3:4 portraits from left to right: straight-on FRONT looking at camera, strict "
            "BACK-OF-HEAD view with rear head and hair facing the camera, strict profile facing toward the LEFT "
            "edge, strict profile facing toward the RIGHT edge. Exact same person, facial geometry, age, "
            "hairline, hairstyle, eye color, skin tone, collar, materials and lighting in every cell. Face large "
            "and centered in each quarter, neutral expression, pure solid white background (#FFFFFF), clean "
            "portrait panels with consistent spacing."
        )
        sheet_negative = (
            "low quality, blurry, cropped head, cropped feet, wrong number of views, missing view, extra view, "
            "left and right views facing the same direction, extra limbs, missing limbs, malformed hands, different character, different "
            "outfit, inconsistent colors, inconsistent hairstyle, inconsistent scale, perspective view, action "
            "pose, props, scenery, copied OpenPose skeleton, colored skeleton lines, panel labels, text, letters, "
            "watermark, logo"
        )
        fast_body_views = (
            f"{identity}. {style_prompt}. 角色设定图，全身三视图横向条带，exactly THREE equal 9:16 cells from left to right: "
            "front 0 degree, three-quarter 45 degree turned toward the left edge, strict profile 90 degree facing the left edge. "
            "Same single standing character, identical hairstyle, outfit, materials, accessories, body proportions and color palette, "
            "relaxed A-pose, feet fully visible, same scale and ground line, pure solid white studio background (#FFFFFF), no text."
        )
        fast_face_views = (
            f"{identity}. {style_prompt}. 角色设定图，头像三视图横向条带，exactly THREE equal 3:4 cells from left to right: "
            "front 0 degree, three-quarter 45 degree turned toward the left edge, strict profile 90 degree facing the left edge. "
            "HEAD-ONLY facial expression close-ups from crown to below chin, face fills 70-85% of each cell, no chest, "
            "no torso, no shoulders below the neck, no arms, no hands, no full body. Same facial geometry, hairstyle, "
            "eye color and skin tone in every cell, pure solid white background (#FFFFFF), no text."
        )
        fast_prop_grid = (
            f"{identity}. {style_prompt}. 道具与材质细节四宫格，exactly four separate isolated detail panels in a 2x2 grid: "
            "jewelry/accessory, handheld prop, shoe/footwear, and garment fastener/trim/fabric/material. "
            "Only the object detail in each panel, no face, head, portrait, person, torso, limbs or full-body figure, "
            "clean white background (#FFFFFF), no text."
        )
        return (
            hero, body_45, body_90, face_front, face_45, face_90, prop_grid, negative,
            body_sheet, face_sheet, sheet_negative, common, fast_body_views, fast_face_views, fast_prop_grid, prop_negative,
        )


class EZ_CharacterQwenAnglePromptBuilder:
    """Emit the exact Multiple Angles LoRA camera tokens used by Qwen Image Edit."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "identity": ("STRING", {"multiline": True}),
            }
        }

    RETURN_TYPES = ("STRING",) * 6
    RETURN_NAMES = (
        "body_45",
        "body_90",
        "face_front",
        "face_45",
        "face_90",
        "prop_grid",
    )
    FUNCTION = "build"
    CATEGORY = "EZ/Character Card"

    def build(self, identity):
        identity = str(identity or "A distinctive character").strip()
        body_tail = (
            "strict full-body turnaround, neutral relaxed A-pose, entire body and feet visible, "
            "centered in a vertical 9:16 frame, same scale and ground line, leave a generous empty margin "
            "around the complete silhouette"
        )
        face_tail = (
            "one single HEAD-ONLY facial expression close-up from crown to below chin and upper neck, face fills "
            "70-85% of a centered vertical 3:4 frame, no shoulders below the neck, no chest, no torso, no arms, "
            "no hands, no full body, preserve the hairstyle, hair length, eye color and facial geometry"
        )
        prop_tail = (
            "exactly four separate isolated non-character detail panels in a 2x2 grid: jewelry/accessory, handheld prop, "
            "shoe/footwear, and garment fastener/trim/fabric/material; one object per panel, macro detail, no face, head, "
            "portrait, person, torso, limbs or full-body figure, clean white studio background, no text or labels"
        )
        return (
            f"{identity}. 角色设定图，三视图全身中的侧面45度，角色三分之四朝向画面左侧。<sks> three-quarter body view, {body_tail}, turned 45 degrees toward the left edge",
            f"{identity}. 角色设定图，三视图全身中的侧面90度，角色严格朝向画面左侧。<sks> strict profile body view, {body_tail}, facing toward the left edge",
            f"{identity}. 角色设定图，三视图头像中的正面0度。<sks> front view eye-level close-up, {face_tail}, frontal facial portrait, eyes looking directly into the camera",
            f"{identity}. 角色设定图，三视图头像中的侧面45度，角色三分之四朝向画面左侧。<sks> three-quarter face close-up, {face_tail}, turned 45 degrees toward the left edge, clear cheek and nose bridge",
            f"{identity}. 角色设定图，三视图头像中的侧面90度，角色严格朝向画面左侧。<sks> strict profile close-up, {face_tail}, facing toward the left edge, clear nose and chin silhouette",
            f"{identity}. 角色设定图，道具细节四宫格。<sks> {prop_tail}, preserve the same character's distinctive accessories, trims and materials",
        )


class EZ_CharacterModelSelector:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"model_family": (list(MODEL_FAMILIES),)}}

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("model_family",)
    FUNCTION = "select"
    CATEGORY = "EZ/Character Card"

    def select(self, model_family):
        if model_family not in MODEL_INPUTS:
            raise ValueError(f"Unsupported character-card model family: {model_family}")
        return (model_family,)


class EZ_CharacterHeroModelSelector:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"hero_model": (list(HERO_MODELS),)}}

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("hero_model",)
    FUNCTION = "select"
    CATEGORY = "EZ/Character Card"

    def select(self, hero_model):
        if hero_model not in HERO_MODEL_INPUTS:
            raise ValueError(f"Unsupported character-card hero model: {hero_model}")
        return (hero_model,)


class EZ_CharacterLazyHeroSwitch:
    @classmethod
    def INPUT_TYPES(cls):
        lazy_image = ("IMAGE", {"lazy": True})
        return {
            "required": {"hero_model": ("STRING", {"forceInput": True})},
            "optional": {
                "qwen": lazy_image,
                "flux2_klein": lazy_image,
                "flux2_dev_q4": lazy_image,
                "flux2_dev_q5": lazy_image,
                "flux2_dev_q6": lazy_image,
                "boogu_base": lazy_image,
                "boogu_turbo": lazy_image,
                "krea2_base": lazy_image,
                "krea2_turbo": lazy_image,
                "ernie": lazy_image,
                "ernie_turbo": lazy_image,
                "z_image": lazy_image,
                "z_image_engineer": lazy_image,
                "ideogram4": lazy_image,
                "bernini": lazy_image,
            },
        }

    RETURN_TYPES = ("IMAGE",)
    RETURN_NAMES = ("image",)
    FUNCTION = "select"
    CATEGORY = "EZ/Character Card"

    def check_lazy_status(self, hero_model, **kwargs):
        selected = HERO_MODEL_INPUTS.get(hero_model)
        if not selected:
            raise ValueError(f"Unsupported character-card hero model: {hero_model}")
        return [selected] if kwargs.get(selected) is None else []

    def select(self, hero_model, **kwargs):
        selected = HERO_MODEL_INPUTS.get(hero_model)
        image = kwargs.get(selected) if selected else None
        if image is None:
            raise ValueError(f"Character-card hero output is missing for {hero_model}")
        return (image,)


class EZ_CharacterLazyImageSwitch:
    @classmethod
    def INPUT_TYPES(cls):
        lazy_image = ("IMAGE", {"lazy": True})
        return {
            "required": {"model_family": ("STRING", {"forceInput": True})},
            "optional": {
                "qwen": lazy_image,
                "firered": lazy_image,
                "boogu": lazy_image,
                "flux2": lazy_image,
                "ernie": lazy_image,
                "z_image": lazy_image,
            },
        }

    RETURN_TYPES = ("IMAGE",)
    RETURN_NAMES = ("image",)
    FUNCTION = "select"
    CATEGORY = "EZ/Character Card"

    def check_lazy_status(self, model_family, **kwargs):
        selected = MODEL_INPUTS.get(model_family)
        if not selected:
            raise ValueError(f"Unsupported character-card model family: {model_family}")
        return [selected] if kwargs.get(selected) is None else []

    def select(self, model_family, **kwargs):
        selected = MODEL_INPUTS.get(model_family)
        image = kwargs.get(selected) if selected else None
        if image is None:
            raise ValueError(f"Character-card adapter output is missing for {model_family}")
        return (image,)


def _pose_points(view: str) -> dict[int, tuple[float, float]]:
    if view in {"left", "right", "side"}:
        points = {
            0: (0.47, 0.10), 1: (0.50, 0.18), 2: (0.49, 0.21), 3: (0.48, 0.36),
            4: (0.48, 0.51), 5: (0.52, 0.21), 6: (0.53, 0.36), 7: (0.53, 0.51),
            8: (0.49, 0.51), 9: (0.49, 0.72), 10: (0.48, 0.94), 11: (0.53, 0.51),
            12: (0.54, 0.72), 13: (0.55, 0.94), 14: (0.46, 0.09), 15: (0.48, 0.09),
            16: (0.45, 0.10), 17: (0.49, 0.10),
        }
        if view == "right":
            return {index: (1.0 - x, y) for index, (x, y) in points.items()}
        return points
    return {
        0: (0.50, 0.10), 1: (0.50, 0.18), 2: (0.40, 0.21), 3: (0.35, 0.36),
        4: (0.32, 0.51), 5: (0.60, 0.21), 6: (0.65, 0.36), 7: (0.68, 0.51),
        8: (0.44, 0.51), 9: (0.44, 0.72), 10: (0.43, 0.94), 11: (0.56, 0.51),
        12: (0.56, 0.72), 13: (0.57, 0.94), 14: (0.47, 0.09), 15: (0.53, 0.09),
        16: (0.44, 0.10), 17: (0.56, 0.10),
    }


POSE_LIMBS = [
    (1, 2), (2, 3), (3, 4), (1, 5), (5, 6), (6, 7), (1, 8), (8, 9),
    (9, 10), (1, 11), (11, 12), (12, 13), (1, 0), (0, 14), (14, 16),
    (0, 15), (15, 17),
]

POSE_COLORS = [
    "#FF0000", "#FF5500", "#FFAA00", "#FFFF00", "#AAFF00", "#55FF00",
    "#00FF00", "#00FF55", "#00FFAA", "#00FFFF", "#00AAFF", "#0055FF",
    "#0000FF", "#5500FF", "#AA00FF", "#FF00FF", "#FF00AA", "#FF0055",
]


def _render_pose(width: int, height: int, view: str) -> Image.Image:
    image = Image.new("RGB", (width, height), "black")
    draw = ImageDraw.Draw(image)
    points = _pose_points(view)
    pixel = {index: (round(x * width), round(y * height)) for index, (x, y) in points.items()}
    line_width = max(4, width // 90)
    radius = max(4, width // 100)
    limbs = POSE_LIMBS if view != "back" else POSE_LIMBS[:13]
    for index, (start, end) in enumerate(limbs):
        draw.line((pixel[start], pixel[end]), fill=POSE_COLORS[index % len(POSE_COLORS)], width=line_width)
    visible_points = pixel.items() if view != "back" else ((i, p) for i, p in pixel.items() if i < 14)
    for index, point in visible_points:
        color = POSE_COLORS[index % len(POSE_COLORS)]
        draw.ellipse((point[0] - radius, point[1] - radius, point[0] + radius, point[1] + radius), fill=color)
    return image


def _pil_to_tensor(image: Image.Image) -> torch.Tensor:
    array = np.asarray(image.convert("RGB"), dtype=np.float32) / 255.0
    return torch.from_numpy(array).unsqueeze(0)


def _tensor_to_pil(tensor: torch.Tensor) -> Image.Image:
    array = tensor[0].detach().cpu().numpy()
    array = np.clip(array * 255.0, 0, 255).astype(np.uint8)
    return Image.fromarray(array, mode="RGB")


class EZ_CharacterPoseTemplates:
    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "width": ("INT", {"default": 432, "min": 256, "max": 2048, "step": 8}),
                "height": ("INT", {"default": 768, "min": 256, "max": 2048, "step": 8}),
            }
        }

    RETURN_TYPES = ("IMAGE", "IMAGE", "IMAGE", "IMAGE")
    RETURN_NAMES = ("left", "right", "back", "turnaround_strip")
    FUNCTION = "render"
    CATEGORY = "EZ/Character Card"

    def render(self, width, height):
        poses = tuple(_render_pose(width, height, view) for view in ("left", "right", "back"))
        strip = Image.new("RGB", (width * 3, height), "black")
        for index, pose in enumerate(poses):
            strip.paste(pose, (index * width, 0))
        return tuple(_pil_to_tensor(image) for image in (*poses, strip))


class EZ_CharacterFastPoseTemplates:
    """Render two square OpenPose-style guides for the fast pair-sampling path."""

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "cell_width": ("INT", {"default": 512, "min": 256, "max": 1024, "step": 8}),
                "cell_height": ("INT", {"default": 1024, "min": 512, "max": 2048, "step": 8}),
            }
        }

    RETURN_TYPES = ("IMAGE", "IMAGE")
    RETURN_NAMES = ("front_back_pair", "left_right_pair")
    FUNCTION = "render"
    CATEGORY = "EZ/Character Card"

    def render(self, cell_width, cell_height):
        front_back = Image.new("RGB", (cell_width * 2, cell_height), "black")
        left_right = Image.new("RGB", (cell_width * 2, cell_height), "black")
        for target, views in ((front_back, ("front", "back")), (left_right, ("left", "right"))):
            for index, view in enumerate(views):
                target.paste(_render_pose(cell_width, cell_height, view), (index * cell_width, 0))
        return (_pil_to_tensor(front_back), _pil_to_tensor(left_right))


class EZ_CharacterStripSplitter:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"image": ("IMAGE",)}}

    RETURN_TYPES = ("IMAGE", "IMAGE", "IMAGE")
    RETURN_NAMES = ("left", "center", "right")
    FUNCTION = "split"
    CATEGORY = "EZ/Character Card"

    def split(self, image):
        if image.ndim != 4 or image.shape[0] < 1:
            raise ValueError("Character strip must be an IMAGE batch")
        width = int(image.shape[2])
        if width < 3:
            raise ValueError("Character strip width must be at least 3 pixels")
        edges = (0, width // 3, (width * 2) // 3, width)
        return tuple(image[:, :, edges[index]:edges[index + 1], :] for index in range(3))


class EZ_CharacterDualStripSplitter:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"image": ("IMAGE",)}}

    RETURN_TYPES = ("IMAGE", "IMAGE")
    RETURN_NAMES = ("first", "second")
    FUNCTION = "split"
    CATEGORY = "EZ/Character Card"

    def split(self, image):
        if image.ndim != 4 or image.shape[0] < 1:
            raise ValueError("Character dual strip must be an IMAGE batch")
        width = int(image.shape[2])
        if width < 2:
            raise ValueError("Character dual strip width must be at least 2 pixels")
        middle = width // 2
        return image[:, :, :middle, :], image[:, :, middle:, :]


class EZ_CharacterFourStripSplitter:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"image": ("IMAGE",)}}

    RETURN_TYPES = ("IMAGE", "IMAGE", "IMAGE", "IMAGE")
    RETURN_NAMES = ("first", "second", "third", "fourth")
    FUNCTION = "split"
    CATEGORY = "EZ/Character Card"

    def split(self, image):
        if image.ndim != 4 or image.shape[0] < 1:
            raise ValueError("Character strip must be an IMAGE batch")
        width = int(image.shape[2])
        if width < 4:
            raise ValueError("Four-cell character strip width must be at least 4 pixels")
        edges = (0, width // 4, width // 2, (width * 3) // 4, width)
        return tuple(image[:, :, edges[index]:edges[index + 1], :] for index in range(4))


class EZ_CharacterFourGridSplitter:
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"image": ("IMAGE",)}}

    RETURN_TYPES = ("IMAGE", "IMAGE", "IMAGE", "IMAGE")
    RETURN_NAMES = ("top_left", "top_right", "bottom_left", "bottom_right")
    FUNCTION = "split"
    CATEGORY = "EZ/Character Card"

    def split(self, image):
        if image.ndim != 4 or image.shape[0] < 1:
            raise ValueError("Character four-grid must be an IMAGE batch")
        height = int(image.shape[1])
        width = int(image.shape[2])
        if width < 2 or height < 2:
            raise ValueError("Character four-grid dimensions must be at least 2 pixels")
        middle_x = width // 2
        middle_y = height // 2
        return (
            image[:, :middle_y, :middle_x, :],
            image[:, :middle_y, middle_x:, :],
            image[:, middle_y:, :middle_x, :],
            image[:, middle_y:, middle_x:, :],
        )


class EZ_CharacterGeometryGate:
    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "hero": ("IMAGE",),
                "body_45": ("IMAGE",),
                "body_90": ("IMAGE",),
                "face_front": ("IMAGE",),
                "face_45": ("IMAGE",),
                "face_90": ("IMAGE",),
                "prop_1": ("IMAGE",),
                "prop_2": ("IMAGE",),
                "prop_3": ("IMAGE",),
                "prop_4": ("IMAGE",),
                "strict": ("BOOLEAN", {"default": True}),
                "body_height_tolerance": ("FLOAT", {"default": 0.15, "min": 0.05, "max": 0.4, "step": 0.01}),
            }
        }

    RETURN_TYPES = ("IMAGE",) * 10 + ("STRING",)
    RETURN_NAMES = (
        "hero", "body_45", "body_90", "face_front", "face_45", "face_90", "prop_1", "prop_2", "prop_3", "prop_4",
        "geometry_report",
    )
    FUNCTION = "review"
    CATEGORY = "EZ/Character Card"

    @staticmethod
    def _measure(image):
        pil = _tensor_to_pil(image)
        bbox = detect_subject_bbox(pil)
        if bbox is None:
            return {"size": list(pil.size), "bbox": None}
        left, top, right, bottom = bbox
        return {
            "size": list(pil.size),
            "bbox": [left, top, right, bottom],
            "height_fraction": round((bottom - top) / pil.height, 4),
            "width_fraction": round((right - left) / pil.width, 4),
            "edge_margin": round(min(left, top, pil.width - right, pil.height - bottom) / max(pil.size), 4),
        }

    def review(
        self, hero, body_45, body_90, face_front, face_45, face_90, prop_1, prop_2, prop_3, prop_4,
        strict, body_height_tolerance,
    ):
        import json

        images = (hero, body_45, body_90, face_front, face_45, face_90, prop_1, prop_2, prop_3, prop_4)
        names = ("hero", "body_45", "body_90", "face_front", "face_45", "face_90", "prop_1", "prop_2", "prop_3", "prop_4")
        metrics = {name: self._measure(image) for name, image in zip(names, images)}
        warnings = []
        diagnostics = []
        for name, metric in metrics.items():
            if metric.get("bbox") is None:
                warnings.append(f"{name}: subject not detected against the studio background")
                continue
            if metric["edge_margin"] < 0.005:
                # The diffusion models often produce a low-frequency background
                # gradient. The border-color heuristic then returns the whole
                # frame as the foreground even when the subject is not clipped.
                # Keep this visible for QA, but do not make it a hard failure.
                diagnostics.append(f"{name}: subject-edge heuristic is inconclusive")
        body_heights = [metrics[name].get("height_fraction") for name in names[:3]]
        if all(value is not None for value in body_heights):
            if min(body_heights) < 0.55:
                warnings.append("turnaround: one or more full-body subjects are too small")
            if max(body_heights) - min(body_heights) > float(body_height_tolerance):
                warnings.append("turnaround: body heights are not consistent across front/45/90")
        face_heights = [metrics[name].get("height_fraction") for name in names[3:6]]
        if all(value is not None for value in face_heights):
            if min(face_heights) < 0.35:
                warnings.append("faces: one or more portraits are too small")
            if max(face_heights) - min(face_heights) > 0.22:
                warnings.append("faces: portrait scales are not consistent")
        report = {
            "passed": not warnings,
            "metrics": metrics,
            "warnings": warnings,
            "diagnostics": diagnostics,
        }
        if strict and warnings:
            raise ValueError("Character-card geometry gate failed: " + "; ".join(warnings))
        return (*images, json.dumps(report, ensure_ascii=False, sort_keys=True))


class EZ_CharacterCardComposer:
    @classmethod
    def INPUT_TYPES(cls):
        layout_text = Path(__file__).with_name("ez_character_card").joinpath("character_card_layout.json").read_text(encoding="utf-8")
        return {
            "required": {
                "hero": ("IMAGE",),
                "body_45": ("IMAGE",),
                "body_90": ("IMAGE",),
                "face_front": ("IMAGE",),
                "face_45": ("IMAGE",),
                "face_90": ("IMAGE",),
                "prop_1": ("IMAGE",),
                "prop_2": ("IMAGE",),
                "prop_3": ("IMAGE",),
                "prop_4": ("IMAGE",),
                "title": ("STRING", {"default": "CHARACTER DESIGN SHEET"}),
                "notes": ("STRING", {"default": "", "multiline": True}),
                "layout_json": ("STRING", {"default": layout_text, "multiline": True}),
            }
        }

    RETURN_TYPES = ("IMAGE", "STRING")
    RETURN_NAMES = ("character_card", "layout_report")
    FUNCTION = "compose"
    CATEGORY = "EZ/Character Card"

    def compose(self, hero, body_45, body_90, face_front, face_45, face_90, prop_1, prop_2, prop_3, prop_4, title, notes, layout_json):
        import json

        spec = json.loads(layout_json) if str(layout_json).strip() else load_layout()
        images = {
            "hero": _tensor_to_pil(hero),
            "body_45": _tensor_to_pil(body_45),
            "body_90": _tensor_to_pil(body_90),
            "face_front": _tensor_to_pil(face_front),
            "face_45": _tensor_to_pil(face_45),
            "face_90": _tensor_to_pil(face_90),
            "prop_1": _tensor_to_pil(prop_1),
            "prop_2": _tensor_to_pil(prop_2),
            "prop_3": _tensor_to_pil(prop_3),
            "prop_4": _tensor_to_pil(prop_4),
        }
        card = compose_character_card(spec, images, title=title, notes=notes)
        report = build_layout_report(spec, images)
        return (_pil_to_tensor(card), json.dumps(report, ensure_ascii=False, sort_keys=True))


NODE_CLASS_MAPPINGS = {
    "EZ_CharacterCardPromptBuilder": EZ_CharacterCardPromptBuilder,
    "EZ_CharacterQwenAnglePromptBuilder": EZ_CharacterQwenAnglePromptBuilder,
    "EZ_CharacterModelSelector": EZ_CharacterModelSelector,
    "EZ_CharacterHeroModelSelector": EZ_CharacterHeroModelSelector,
    "EZ_CharacterLazyHeroSwitch": EZ_CharacterLazyHeroSwitch,
    "EZ_CharacterLazyImageSwitch": EZ_CharacterLazyImageSwitch,
    "EZ_CharacterPoseTemplates": EZ_CharacterPoseTemplates,
    "EZ_CharacterFastPoseTemplates": EZ_CharacterFastPoseTemplates,
    "EZ_CharacterStripSplitter": EZ_CharacterStripSplitter,
    "EZ_CharacterDualStripSplitter": EZ_CharacterDualStripSplitter,
    "EZ_CharacterFourStripSplitter": EZ_CharacterFourStripSplitter,
    "EZ_CharacterFourGridSplitter": EZ_CharacterFourGridSplitter,
    "EZ_CharacterGeometryGate": EZ_CharacterGeometryGate,
    "EZ_CharacterCardComposer": EZ_CharacterCardComposer,
}

NODE_DISPLAY_NAME_MAPPINGS = {
    "EZ_CharacterCardPromptBuilder": "EZ Character Card Prompt Builder",
    "EZ_CharacterQwenAnglePromptBuilder": "EZ Qwen Multiple Angles Prompt Builder",
    "EZ_CharacterModelSelector": "EZ Character Card Model Selector",
    "EZ_CharacterHeroModelSelector": "EZ Character Hero Model Selector",
    "EZ_CharacterLazyHeroSwitch": "EZ Character Lazy Hero Switch",
    "EZ_CharacterLazyImageSwitch": "EZ Character Card Lazy Image Switch",
    "EZ_CharacterPoseTemplates": "EZ Character Pose Templates",
    "EZ_CharacterFastPoseTemplates": "EZ Character Fast Pair Pose Guides",
    "EZ_CharacterStripSplitter": "EZ Character Strip Splitter",
    "EZ_CharacterDualStripSplitter": "EZ Character Dual Strip Splitter",
    "EZ_CharacterFourStripSplitter": "EZ Character Four-Cell Strip Splitter",
    "EZ_CharacterFourGridSplitter": "EZ Character Four-Grid Splitter",
    "EZ_CharacterGeometryGate": "EZ Character Geometry Gate",
    "EZ_CharacterCardComposer": "EZ Character Card Composer",
}
