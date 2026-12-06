"""Portable creative profiles distilled from the MiniMax-H3 skill library.

The upstream repository contains several guided production skills in addition
to the base prompt-writing skill.  EZ keeps the reusable, machine-checkable
part of those skills here: input gates, reference roles, beat rules, audio and
text policy, and review gates.  Interactive approval screens and asset
generation remain outside this ComfyUI node.
"""

from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import Any


_PERFORMANCE_REFERENCES = Path(__file__).resolve().parent / "skills/natural-performance/references"
PERFORMANCE_GUIDANCE = (_PERFORMANCE_REFERENCES / "performance.md").read_text(encoding="utf-8").strip()
H3_PERFORMANCE_GUIDANCE = (_PERFORMANCE_REFERENCES / "h3.md").read_text(encoding="utf-8").strip()
PERFORMANCE_REWRITE_TASK = (_PERFORMANCE_REFERENCES / "request.md").read_text(encoding="utf-8").strip()
PERFORMANCE_SKILL_ID = "natural-performance-v1"


PROFILE_DEFINITIONS: dict[str, dict[str, Any]] = {
    "h3_prompt_writing": {
        "label": "H3 Prompt Writing",
        "source": "MiniMax-H3/skills/h3-prompt-writing",
        "objective": "Select the correct H3 capability and emit its exact prompt field order.",
        "keywords": ("h3-prompt", "t2va", "i2va", "fl2va", "l2va", "ref2va"),
        "intake": (
            "classify T2VA, I2VA, FL2VA, L2VA, or Ref2VA from the supplied media and explicit intent; "
            "keep output duration, ratio, reference roles, and audio mode aligned"
        ),
        "hard_controls": (
            "Use the official field names and order; describe composition, subject, environment, action, camera, and sound; "
            "keep shot ranges contiguous from 0 to the requested final frame; preserve quoted dialogue, lyrics, and visible text verbatim"
        ),
        "reference_roles": "Assign each image, video, and audio reference a stable role and retention level; never claim audio was semantically heard.",
        "audio_policy": "Keep continuous ambience and physical sound separate from audience-only non-diegetic music; honor ambient_only and silent.",
        "review_gates": (
            "mode and endpoint agree",
            "every supplied visual reference is acknowledged",
            "first shot has no At 00:00 label",
            "last shot lands exactly at the requested duration",
            "final prompt is under 7000 characters",
        ),
        "generation_clause": (
            "Use the official MiniMax-H3 field contract and keep the shot timeline continuous from the first frame to the requested final frame."
        ),
    },
    "minimalist_product_ad_generator": {
        "label": "Minimalist Product Ad",
        "source": "MiniMax-H3/skills/minimalist-product-ad-generator",
        "objective": "Turn a product brief into a restrained full-frame product film with controlled copy.",
        "keywords": ("product ad", "product film", "product commercial", "产品广告", "产品宣传", "商品广告", "电商视频", "开箱"),
        "intake": "Capture product materials, variants, duration, ratio, copy mode, and three independent anchors: hero, detail, and final copy.",
        "hard_controls": (
            "Keep product shape, color, material, and functional details consistent; use one main action per beat; "
            "on-screen copy is one single line of 3-5 English words and at most 32 characters only when explicitly requested; no subtitle bar; end on a clean full frame"
        ),
        "reference_roles": "Hero reference establishes the product identity; detail reference establishes material/function; final reference establishes the final composition or copy area.",
        "audio_policy": "Use restrained product-film foley and an intentional music bed only when requested; never let music replace a requested action sound.",
        "review_gates": (
            "product is never cropped or replaced",
            "product color and material remain stable",
            "copy is exact, short, and not invented",
            "no grid, panel sheet, fake logo, or unsupported claim",
        ),
        "generation_clause": (
            "Make this a clean full-frame product film: preserve the product's exact silhouette, color, and material, use one main action per beat, and show readable copy only when explicitly supplied."
        ),
    },
    "3d_animation_short_generator": {
        "label": "3D Animation Short",
        "source": "MiniMax-H3/skills/3d-animation-short-generator",
        "objective": "Convert a short animation idea into a production-ready sequence of coherent single-shot clips.",
        "keywords": ("3d animation", "3d short", "cg animation", "三维动画", "3d动画", "cg短片", "动画短片"),
        "intake": "Lock canvas, project brief, story outline, character cards, scene cards, and a six-column shot plan before clip generation.",
        "hard_controls": (
            "Keep character identity, scene geometry, lighting, and material language stable; generate one shot per clip; "
            "make camera, subject action, duration, transition, and sound explicit before assembly"
        ),
        "reference_roles": "Use character references for identity, scene references for geometry and lighting, and prop references for continuity.",
        "audio_policy": "Plan BGM and sound effects at assembly time; keep scene sound synchronized with physical motion.",
        "review_gates": (
            "character and scene cards agree with the shot table",
            "each shot has a clear start/end and camera intention",
            "clips can be assembled without identity or lighting drift",
            "final review covers motion, continuity, audio, and canvas",
        ),
        "generation_clause": (
            "Treat the video as a coherent 3D animation short: lock character identity, scene geometry, lighting, and material language, and give each shot one readable camera-action beat."
        ),
    },
    "papercraft_stop_motion_explainer": {
        "label": "Papercraft Stop-Motion Explainer",
        "source": "MiniMax-H3/skills/papercraft-stop-motion-explainer",
        "objective": "Build a tactile layered-paper diorama whose depth and hand-made motion remain physically legible.",
        "keywords": ("papercraft", "paper stop motion", "paper diorama", "纸艺", "纸雕", "纸张定格", "立体书", "纸艺动画"),
        "intake": "Clarify canvas, style DNA, story beats, paper characters, layered scene, props, visual previews, and voiceover needs.",
        "hard_controls": (
            "Preserve visible paper layers, cut edges, folds, shadows, and depth order; use small tactile movements and deliberate stop-motion rhythm; "
            "make transitions and sound cues observable rather than adding generic cinematic gloss"
        ),
        "reference_roles": "Reference images define paper material, cut style, palette, character silhouette, and diorama depth; do not turn them into photoreal live action.",
        "audio_policy": "Coordinate paper rustle, taps, folds, and narration with the visual rhythm; music stays subordinate to the explanation unless requested otherwise.",
        "review_gates": (
            "paper construction reads in every shot",
            "foreground, midground, and background remain separable",
            "motion respects cut-paper physics",
            "voiceover, SFX, and transitions align with the storyboard",
        ),
        "generation_clause": (
            "Use tactile layered paper construction with visible cut edges, folds, contact shadows, and deliberate stop-motion micro-movements; preserve clear foreground, midground, and background depth."
        ),
    },
    "brand_promo_video_generator": {
        "label": "Brand Promo Video",
        "source": "MiniMax-H3/skills/brand-promo-video-generator",
        "objective": "Turn verified brand material into a focused promotional story without inventing claims or marks.",
        "keywords": ("brand promo", "brand film", "brand launch", "品牌宣传", "品牌广告", "品牌片", "产品发布", "品牌短片"),
        "intake": "Build a brand truth sheet, provenance manifest, story spine, exact beats, and motion language from supplied material.",
        "hard_controls": (
            "Preserve approved wording, logos, colors, and claims exactly; separate factual brand content from creative direction; "
            "use a deliberate story spine and verify every visible claim before delivery"
        ),
        "reference_roles": "Use brand assets as identity and provenance anchors; a style reference may influence visual language but cannot authorize a new logo or claim.",
        "audio_policy": "Keep voiceover, brand sound, foley, and music in distinct roles; never bury required spoken copy under music.",
        "review_gates": (
            "all marks and claims come from supplied material",
            "story beats and motion language are explicit",
            "visual identity is consistent across shots",
            "provenance and final-frame checks pass",
        ),
        "generation_clause": (
            "Make this a focused brand film using only supplied or verified brand wording, marks, colors, and claims; keep the story spine and visual identity consistent across the full frame."
        ),
    },
    "music_video_subtitle_generator": {
        "label": "Music Video with Lyrics",
        "source": "MiniMax-H3/skills/music-video-subtitle-generator",
        "objective": "Coordinate music timing, visual beats, and optional lyric typography without rewriting the song.",
        "keywords": ("music video", "mv", "lyrics video", "lyric video", "音乐视频", "音乐mv", "歌词视频", "歌词字幕", "歌手"),
        "intake": "Lock format, total duration, music window, lyrics, visual concept, typography role, and whether the deliverable is stitched multi-shot.",
        "hard_controls": (
            "Keep lyrics as exact source text and separate from visual direction; use typography only when requested; "
            "maintain BGM continuity across stitched shots and use hard cuts only when the creative contract calls for them"
        ),
        "reference_roles": "A music or performance reference establishes rhythm and performance; a typography reference establishes layout; a character or scene reference does not authorize lyric changes.",
        "audio_policy": "Treat the supplied music window as the timing spine; preserve vocal, instrumental, and lyric timing, and keep sound continuity through joins.",
        "review_gates": (
            "lyrics are preserved exactly and not hallucinated",
            "visual cuts follow the music window",
            "typography is readable and only present when requested",
            "multi-shot joins preserve BGM continuity",
        ),
        "generation_clause": (
            "Use the supplied music window as the timing spine, preserve lyrics exactly as source text, and coordinate visual beats and optional readable typography without inventing or rewriting lyrics."
        ),
    },
    "co_op_game_intro_generator": {
        "label": "Co-op Game Intro",
        "source": "MiniMax-H3/skills/co-op-game-intro-generator",
        "objective": "Introduce two players or characters with readable identity, UI, and cooperative motion.",
        "keywords": ("co-op game", "cooperative game", "two player", "双人游戏", "合作游戏", "联机游戏", "玩家卡", "游戏开场"),
        "intake": "Collect two character/player references, game or world information, visual style, UI elements, and the intended intro motion.",
        "hard_controls": (
            "Keep the two identities distinct; separate character action from UI motion; keep readable interface elements stable; "
            "use a confirmation frame or player-card composition before committing to the intro motion"
        ),
        "reference_roles": "Player references define identity and equipment; the game/world reference defines environment and UI language; do not merge the two player identities.",
        "audio_policy": "Use game-like UI cues and action foley with a clear music bed only when requested; keep player dialogue tied to the correct character.",
        "review_gates": (
            "both players are visible and distinguishable",
            "UI remains readable and belongs to the same game world",
            "intro motion follows the approved identity composition",
            "dialogue, foley, and music roles remain separate",
        ),
        "generation_clause": (
            "Present two clearly distinct player identities in one coherent game-world intro; keep character motion, readable UI, and any player-card information visually separated and stable."
        ),
    },
    "paper_collage_explainer_generator": {
        "label": "Paper Collage Explainer",
        "source": "MiniMax-H3/skills/paper-collage-explainer-generator",
        "objective": "Explain an idea through intentional collage frames, tactile compositing, and controlled motion.",
        "keywords": ("paper collage", "collage explainer", "mixed media collage", "纸拼贴", "拼贴动画", "拼贴解说", "剪贴画"),
        "intake": "Parse the creative target, source materials, message hierarchy, audio policy, still-frame plan, and stop-motion assembly plan.",
        "hard_controls": (
            "Preserve collage edges, paper grain, scale relationships, and intentional layering; make each still frame readable before animating; "
            "default to no BGM, voiceover, or subtitles unless the user explicitly requests them"
        ),
        "reference_roles": "Use source images as collage fragments with declared crop, layer, and meaning; do not silently turn an editorial collage into a generic live-action scene.",
        "audio_policy": "Default to tactile collage SFX only; add BGM, narration, or subtitles only when explicitly requested and keep their role visible in the plan.",
        "review_gates": (
            "message hierarchy survives the collage composition",
            "still frames pass before motion assembly",
            "paper texture and layer edges remain coherent",
            "audio additions are explicitly requested and synchronized",
        ),
        "generation_clause": (
            "Use an intentional tactile paper collage with readable layer hierarchy, visible paper grain and edges, and controlled stop-motion movement; keep BGM, voiceover, and subtitles absent unless explicitly requested."
        ),
    },
    "handdrawn_live_video_generator": {
        "label": "Hand-Drawn Live Video",
        "source": "MiniMax-H3/skills/handdrawn-live-video-generator",
        "objective": "Blend rough glowing hand-drawn animation with live action through physical contact and continuous transformation.",
        "keywords": ("hand drawn live", "live action drawing", "glowing doodle", "手绘实拍", "荧光涂鸦", "手绘动画", "线稿融入实拍"),
        "intake": "Keep the user's language and intent, define the live-action setting, drawn entity, contact point, escape route, and chase timing.",
        "hard_controls": (
            "Make physical contact legible; use continuous morphing rather than disconnected overlays; delay the handheld chase after contact; "
            "keep the reusable base composition around 15 seconds and 16:9 unless the user specifies otherwise; avoid horror framing"
        ),
        "reference_roles": "Live-action references define camera and setting; drawing references define stroke and glow language; retain their roles without merging the media layers.",
        "audio_policy": "Use contact, movement, and playful transformation cues; keep music supportive and avoid horror-coded sound design unless requested.",
        "review_gates": (
            "contact and transformation read continuously",
            "camera chase follows contact with the intended delay",
            "rough glowing stroke remains coherent",
            "tone stays playful or wondrous rather than horror",
        ),
        "generation_clause": (
            "Blend rough glowing hand-drawn strokes into live action through clear physical contact and continuous morphing, then begin the delayed handheld chase; keep the tone playful and non-horror."
        ),
    },
}


PROFILE_IDS = ("auto", *PROFILE_DEFINITIONS.keys())

_ALIASES = {
    "general": "h3_prompt_writing",
    "h3": "h3_prompt_writing",
    "prompt_writing": "h3_prompt_writing",
    "product_ad": "minimalist_product_ad_generator",
    "minimalist_product_ad": "minimalist_product_ad_generator",
    "3d_animation": "3d_animation_short_generator",
    "papercraft": "papercraft_stop_motion_explainer",
    "brand_promo": "brand_promo_video_generator",
    "music_video": "music_video_subtitle_generator",
    "co_op_game": "co_op_game_intro_generator",
    "paper_collage": "paper_collage_explainer_generator",
    "handdrawn_live": "handdrawn_live_video_generator",
}


def normalize_skill_profile(value: Any) -> str:
    key = re.sub(r"[^a-z0-9]+", "_", str(value or "").strip().lower()).strip("_")
    if not key or key == "auto":
        return "auto"
    key = _ALIASES.get(key, key)
    return key if key in PROFILE_DEFINITIONS else "auto"


def resolve_skill_profile(requested: Any, brief: str = "", workflow_name: str = "") -> str:
    """Resolve an explicit profile or infer one from the brief/workflow.

    Auto detection is intentionally conservative.  An explicit profile always
    wins; otherwise the most specific upstream workflow keyword wins, with the
    base H3 prompt-writing contract as the safe default.
    """
    explicit = normalize_skill_profile(requested)
    if explicit != "auto":
        return explicit
    source = f"{workflow_name} {brief}".casefold()
    best_id = "h3_prompt_writing"
    best_score = 0
    for profile_id, profile in PROFILE_DEFINITIONS.items():
        if profile_id == "h3_prompt_writing":
            continue
        score = 0
        for keyword in profile.get("keywords", ()):
            token = str(keyword).casefold().strip()
            if token and token in source:
                score += 3 if len(token) >= 5 else 2
        if score > best_score:
            best_id, best_score = profile_id, score
    return best_id


def profile_contract(
    profile_id: Any,
    *,
    duration_seconds: float | None = None,
    audio_mode: str = "native",
    media_counts: dict[str, int] | None = None,
) -> dict[str, Any]:
    resolved = resolve_skill_profile(profile_id)
    data = copy.deepcopy(PROFILE_DEFINITIONS[resolved])
    data["id"] = resolved
    data["requested_id"] = normalize_skill_profile(profile_id)
    data["performance_skill"] = {
        "id": PERFORMANCE_SKILL_ID,
        "activation": "contextual_character_performance",
        "scope": "llm_rewrite_guidance",
        "rewrite_task": PERFORMANCE_REWRITE_TASK,
    }
    if duration_seconds is not None:
        data["duration_seconds"] = float(duration_seconds)
    data["audio_mode"] = str(audio_mode or "native")
    if isinstance(media_counts, dict):
        data["media_counts"] = {
            key: max(0, int(value or 0))
            for key, value in media_counts.items()
            if key in {"images", "videos", "audios"}
        }
    return data


def profile_guidance(
    profile_id: Any,
    *,
    duration_seconds: float | None = None,
    audio_mode: str = "native",
    media_counts: dict[str, int] | None = None,
) -> str:
    """Render bounded system-level guidance; never use this as user prose."""
    profile = profile_contract(
        profile_id,
        duration_seconds=duration_seconds,
        audio_mode=audio_mode,
        media_counts=media_counts,
    )
    duration_note = (
        f" Target duration is {profile['duration_seconds']:g} seconds; do not add beats outside it."
        if isinstance(profile.get("duration_seconds"), (int, float))
        else ""
    )
    return (
        f"CREATIVE SKILL PROFILE: {profile['label']} ({profile['source']}). "
        f"Objective: {profile['objective']} Intake: {profile['intake']}. "
        f"Hard controls: {profile['hard_controls']}. Reference roles: {profile['reference_roles']} "
        f"Audio policy: {profile['audio_policy']}. Review gates: {'; '.join(profile['review_gates'])}.{duration_note} "
        "Timeline rule: keep the official H3 section order and write the visual body as a second-based storyboard. "
        "Choose whether to cut only from the content and the user's intent; a single continuous shot is valid in any mode, "
        "including long takes, when no cut adds useful information. Shot 1 has no At 00:00 label but states its explicit "
        "0.00-to-end interval; only when multiple shots are warranted does every later shot use the official strictly "
        "increasing At MM:SS.mmm cut time plus its explicit start-to-end interval. Multi-shot intervals are contiguous, "
        "cover the complete requested duration, and follow meaningful action beats rather than mechanical one-second buckets. "
        "Use exact bracketed [Shot N] markers and never hide multiple prose-style Shot N (start-end) labels inside one shot. "
        "Apply this profile only where compatible with the user's explicit intent; never invent missing claims, text, identities, or media facts."
        f"\n\n{PERFORMANCE_GUIDANCE}\n\n{H3_PERFORMANCE_GUIDANCE}"
    )


def profile_generation_clause(profile_id: Any) -> str:
    profile = profile_contract(profile_id)
    return str(profile.get("generation_clause") or "").strip()
