#!/usr/bin/env python3
"""Render a resumable MiniMax H3 chain with multiple official AddGuide stages.

Stage one is ordinary official LightX2V I2VA.  Every later stage starts from a
fresh latent and receives the actual previous output's final frame plus only a
short native-audio tail.  The script deliberately uses the isolated ComfyUI
test lane and copies guides to that lane's input directory over SSH.
"""

from __future__ import annotations

import argparse
import json
import subprocess
from pathlib import Path
from typing import Any

try:
    from scripts.run_minimax_h3_addguide_experiment import ROOT, run_stage
except ModuleNotFoundError:
    from run_minimax_h3_addguide_experiment import ROOT, run_stage

from modules.workflow_validation import validate_api_prompt


WORKFLOW_DIR = ROOT / "data" / "workflows" / "DGX Spark"
BASELINE_WORKFLOW = "mmx_h3_fl2va_lightx2v_8step_official_baseline.json"
ADDGUIDE_WORKFLOW = "mmx_h3_fl2va_lightx2v_8step_official_addguide_test.json"
NATIVE20_BASELINE_WORKFLOW = "mmx_h3_fl2va_native20_official_baseline.json"
NATIVE20_ADDGUIDE_WORKFLOW = "mmx_h3_fl2va_native20_official_addguide_test.json"

CHAIN_PROMPTS = [
    """For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced.

integrated_multimodal_description: [Shot 1] Live-action, cinematic, preserve the single red paper boat, shallow rainwater channel, wet stone courtyard, low camera height, overcast daylight, and forward motion established by <Picture 1>. In one continuous shot, the boat enters the courtyard and drifts slowly toward a thin fallen branch. The camera tracks forward with small amplitude at slow speed. Keep exactly one boat, with no duplicated objects and no cut.

overall_soundscape: An almost silent courtyard with a low intermittent water trickle and one isolated soft brass bell chime at 2.50 seconds, followed by a clear natural decay. No broadband hiss, clipping, electronic buzz, or sustained high-frequency noise.

non_diegetic_music: N/A""",
    """integrated_multimodal_description: [Shot 1] Live-action, cinematic, continue directly from the supplied final frame with the same single red paper boat, wet stone courtyard, low camera height, overcast daylight, scale, and direction of travel. In one continuous shot, the boat passes the thin fallen branch and rotates slightly clockwise while continuing forward. The camera tracks it with small amplitude at slow speed. Keep exactly one boat, with no duplicated objects and no cut.

overall_soundscape: An almost silent courtyard with a low intermittent water trickle and one isolated soft brass bell chime at 2.50 seconds, followed by a clear natural decay. No broadband hiss, clipping, electronic buzz, or sustained high-frequency noise.

non_diegetic_music: N/A""",
    """integrated_multimodal_description: [Shot 1] Live-action, cinematic, continue directly from the supplied final frame with the same single red paper boat, wet stone courtyard, low camera height, overcast daylight, scale, and direction of travel. In one continuous shot, the boat follows the narrow current toward the reflection of an open doorway. The camera pushes forward with small amplitude at slow speed. Keep exactly one boat, with no duplicated objects and no cut.

overall_soundscape: An almost silent courtyard with a low intermittent water trickle and one isolated soft brass bell chime at 2.50 seconds, followed by a clear natural decay. No broadband hiss, clipping, electronic buzz, or sustained high-frequency noise.

non_diegetic_music: N/A""",
    """integrated_multimodal_description: [Shot 1] Live-action, cinematic, continue directly from the supplied final frame with the same single red paper boat, wet stone courtyard, low camera height, overcast daylight, scale, and direction of travel. In one continuous shot, the boat glides past a small green plant growing beside the channel as the water becomes calmer. The camera tracks forward with small amplitude at slow speed. Keep exactly one boat, with no duplicated objects and no cut.

overall_soundscape: An almost silent courtyard with a low intermittent water trickle and one isolated soft brass bell chime at 2.50 seconds, followed by a clear natural decay. No broadband hiss, clipping, electronic buzz, or sustained high-frequency noise.

non_diegetic_music: N/A""",
    """integrated_multimodal_description: [Shot 1] Live-action, cinematic, continue directly from the supplied final frame with the same single red paper boat, wet stone courtyard, low camera height, overcast daylight, scale, and direction of travel. In one continuous shot, a gentle current nudges the boat away from the channel wall and toward the center. The camera tracks forward with small amplitude at slow speed. Keep exactly one boat, with no duplicated objects and no cut.

overall_soundscape: An almost silent courtyard with a low intermittent water trickle and one isolated soft brass bell chime at 2.50 seconds, followed by a clear natural decay. No broadband hiss, clipping, electronic buzz, or sustained high-frequency noise.

non_diegetic_music: N/A""",
    """integrated_multimodal_description: [Shot 1] Live-action, cinematic, continue directly from the supplied final frame with the same single red paper boat, wet stone courtyard, low camera height, overcast daylight, scale, and direction of travel. In one continuous shot, the boat glides beneath the elongated doorway reflection while small ripples spread behind it. The camera pushes forward with small amplitude at slow speed. Keep exactly one boat, with no duplicated objects and no cut.

overall_soundscape: An almost silent courtyard with a low intermittent water trickle and one isolated soft brass bell chime at 2.50 seconds, followed by a clear natural decay. No broadband hiss, clipping, electronic buzz, or sustained high-frequency noise.

non_diegetic_music: N/A""",
    """integrated_multimodal_description: [Shot 1] Live-action, cinematic, continue directly from the supplied final frame with the same single red paper boat, wet stone courtyard, low camera height, overcast daylight, scale, and direction of travel. In one continuous shot, the current bends left and the boat turns gently counterclockwise without stopping. The camera pans left with small amplitude at slow speed to follow. Keep exactly one boat, with no duplicated objects and no cut.

overall_soundscape: An almost silent courtyard with a low intermittent water trickle and one isolated soft brass bell chime at 2.50 seconds, followed by a clear natural decay. No broadband hiss, clipping, electronic buzz, or sustained high-frequency noise.

non_diegetic_music: N/A""",
    """integrated_multimodal_description: [Shot 1] Live-action, cinematic, continue directly from the supplied final frame with the same single red paper boat, wet stone courtyard, low camera height, overcast daylight, scale, and direction of travel. In one continuous shot, the boat approaches a low stone edge and gradually loses speed as the current weakens. The camera tracks forward with small amplitude at slow speed. Keep exactly one boat, with no duplicated objects and no cut.

overall_soundscape: An almost silent courtyard with a low intermittent water trickle and one isolated soft brass bell chime at 2.50 seconds, followed by a clear natural decay. No broadband hiss, clipping, electronic buzz, or sustained high-frequency noise.

non_diegetic_music: N/A""",
    """integrated_multimodal_description: [Shot 1] Live-action, cinematic, continue directly from the supplied final frame with the same single red paper boat, wet stone courtyard, low camera height, overcast daylight, scale, and direction of travel. In one continuous shot, the boat drifts into a calm shallow pool, makes one final small rotation, and settles near the stone edge in a stable ending composition. The camera slows to a static shot. Keep exactly one boat, with no duplicated objects and no cut.

overall_soundscape: An almost silent courtyard with a low intermittent water trickle and one isolated soft brass bell chime at 2.50 seconds, followed by a clear natural decay. No broadband hiss, clipping, electronic buzz, or sustained high-frequency noise.

non_diegetic_music: N/A""",
]


def apply_triple_acceleration(
    workflow: dict[str, Any],
    *,
    verbose: bool = False,
    enable_sol_attn: bool = True,
    enable_easy_cache: bool = True,
) -> str:
    """Patch the post-sigma-shift H3 model with a diagnostic accelerator profile.

    The audio rows stay dense in Sol-Attn because native H3 audio quality is a
    release gate for AddGuide. A 4096-token floor keeps Sol-Attn active for
    the 320x576 engineering canary instead of silently becoming a no-op. This
    path is opt-in because the full triple profile failed the 8-step AddGuide
    visual quality gate; the unpatched official 8-step path remains the default.
    """
    sigma_node = next(
        (
            node_id
            for node_id, node in workflow.items()
            if node.get("class_type") == "MiniMaxH3SigmaShift"
        ),
        "",
    )
    if not sigma_node:
        raise ValueError("triple acceleration requires MiniMaxH3SigmaShift")
    workflow["20"] = {
        "class_type": "PathchSageAttentionKJ",
        "inputs": {
            "model": [sigma_node, 0],
            "sage_attention": "sageattn3",
            "allow_compile": False,
        },
        "_meta": {"title": "MiniMax H3 SageAttention3"},
    }
    final_model = ["20", 0]
    profile = "sage"
    if enable_sol_attn:
        workflow["21"] = {
            "class_type": "SolAttnPatch",
            "inputs": {
                "model": final_model,
                "tau": 1.2,
                "start_percent": 0.2,
                "end_percent": 0.9,
                "min_tokens": 4096,
                "int8_qk": True,
                "sink_conditioning": "exact_kv_and_rows",
                "morton": True,
                "morton_curve": "2d_frame",
                "int8_pv": True,
                "verbose": bool(verbose),
                "use_tma": False,
                "dense_blocks": "",
            },
            "_meta": {"title": "MiniMax H3 Sol-Attn with exact audio rows"},
        }
        final_model = ["21", 0]
        profile = "sage_sol"
    if enable_easy_cache:
        if not enable_sol_attn:
            raise ValueError("EasyCache diagnostic profile requires Sol-Attn")
        workflow["22"] = {
            "class_type": "EasyCache",
            "inputs": {
                "model": final_model,
                "reuse_threshold": 0.3,
                "start_percent": 0.2,
                "end_percent": 0.9,
                "verbose": bool(verbose),
            },
            "_meta": {"title": "MiniMax H3 EasyCache"},
        }
        final_model = ["22", 0]
        profile = "triple"
    workflow["10"]["inputs"]["model"] = final_model
    workflow["12"]["inputs"]["model"] = final_model
    return profile


def prepare_stage(
    stage_index: int,
    *,
    width: int,
    height: int,
    frames: int,
    seed: int,
    initial_image: str,
    guide_image: str = "",
    guide_audio: str = "",
    triple_accel: bool = False,
    accelerator_verbose: bool = False,
    enable_sol_attn: bool = True,
    enable_easy_cache: bool = True,
    inference_profile: str = "official8",
) -> tuple[dict[str, Any], str]:
    if stage_index < 1 or stage_index > len(CHAIN_PROMPTS):
        raise ValueError(f"stage_index must be between 1 and {len(CHAIN_PROMPTS)}")
    if inference_profile == "official8":
        name = BASELINE_WORKFLOW if stage_index == 1 else ADDGUIDE_WORKFLOW
        steps = 8
    elif inference_profile == "native20":
        name = NATIVE20_BASELINE_WORKFLOW if stage_index == 1 else NATIVE20_ADDGUIDE_WORKFLOW
        steps = 20
    else:
        raise ValueError("inference_profile must be official8 or native20")
    workflow = json.loads((WORKFLOW_DIR / name).read_text(encoding="utf-8"))
    workflow["8"]["inputs"].update(
        {
            "prompt": CHAIN_PROMPTS[stage_index - 1],
            "width": int(width),
            "height": int(height),
            "length": int(frames),
        }
    )
    workflow["9"]["inputs"]["noise_seed"] = int(seed)
    workflow["17"]["inputs"]["filename_prefix"] = (
        f"video/h3_{inference_profile}_"
        + ("triple_accel_" if triple_accel else "")
        + f"multi_addguide_stage_{stage_index:02d}"
    )
    if stage_index == 1:
        workflow["7"]["inputs"]["image"] = initial_image
    else:
        if not guide_image or not guide_audio:
            raise ValueError("continuation stages require both guide_image and guide_audio")
        workflow["7"]["inputs"]["image"] = guide_image
        workflow["19"] = {
            "class_type": "LoadAudio",
            "inputs": {"audio": guide_audio},
            "_meta": {"title": "Previous stage short native-audio tail"},
        }
        workflow["18"]["inputs"].update(
            {
                "image": ["7", 0],
                "audio": ["19", 0],
                "audio_vae": ["6", 0],
                "frame_idx": 0,
            }
        )
    if triple_accel:
        profile = apply_triple_acceleration(
            workflow,
            verbose=accelerator_verbose,
            enable_sol_attn=enable_sol_attn,
            enable_easy_cache=enable_easy_cache,
        )
        name += "#" + profile
    if int(workflow["12"]["inputs"]["steps"]) != steps:
        raise ValueError(f"{inference_profile} workflow must use exactly {steps} steps")
    issues = validate_api_prompt(workflow)
    if issues:
        raise ValueError(f"invalid API workflow: {issues}")
    return workflow, name


def extract_guides(video: Path, image: Path, audio: Path, audio_tail: float) -> None:
    probe = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-count_frames",
            "-show_entries",
            "stream=nb_read_frames",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(video),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    frame_count = int(probe.stdout.strip())
    if frame_count < 1:
        raise RuntimeError(f"video contains no frames: {video}")
    subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(video),
            "-vf",
            f"select=eq(n\\,{frame_count - 1})",
            "-frames:v",
            "1",
            str(image),
        ],
        check=True,
    )
    subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-sseof",
            f"-{audio_tail:.6f}",
            "-i",
            str(video),
            "-map",
            "0:a:0",
            "-ar",
            "32000",
            "-ac",
            "2",
            "-c:a",
            "pcm_s16le",
            str(audio),
        ],
        check=True,
    )


def copy_guides(
    image: Path,
    audio: Path,
    *,
    ssh_target: str,
    ssh_port: int,
    remote_input_dir: str,
) -> None:
    subprocess.run(
        [
            "scp",
            "-P",
            str(ssh_port),
            "-o",
            "BatchMode=yes",
            "-o",
            "ConnectTimeout=8",
            str(image),
            str(audio),
            f"{ssh_target}:{remote_input_dir.rstrip('/')}/",
        ],
        check=True,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint", default="http://127.0.0.1:18196")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--ssh-target", default="sjcta@10.10.10.75")
    parser.add_argument("--ssh-port", type=int, default=22)
    parser.add_argument(
        "--remote-input-dir",
        default="/home/sjcta/software/ComfyUI-Project/ComfyUI-h3-addguide-test-runtime/input",
    )
    parser.add_argument("--initial-image", default="h3_official8_baseline_first.png")
    parser.add_argument("--stage-count", type=int, default=9)
    parser.add_argument("--width", type=int, default=320)
    parser.add_argument("--height", type=int, default=576)
    parser.add_argument("--frames", type=int, default=124)
    parser.add_argument("--audio-tail", type=float, default=0.25)
    parser.add_argument("--seed", type=int, default=20260850)
    parser.add_argument("--timeout", type=float, default=1800)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--triple-accel", action="store_true")
    parser.add_argument(
        "--inference-profile",
        choices=("official8", "native20"),
        default="official8",
        help="official LightX2V 8-step LoRA or native H3 20-step sampling",
    )
    parser.add_argument(
        "--accelerator-verbose",
        action="store_true",
        help="enable Sol-Attn and EasyCache execution logs for engineering verification",
    )
    parser.add_argument("--disable-sol-attn", action="store_true")
    parser.add_argument("--disable-easy-cache", action="store_true")
    args = parser.parse_args()
    if args.stage_count < 2 or args.stage_count > len(CHAIN_PROMPTS):
        parser.error(f"--stage-count must be between 2 and {len(CHAIN_PROMPTS)}")
    if args.frames < 5 or args.audio_tail <= 0:
        parser.error("--frames must be at least 5 and --audio-tail must be positive")
    if (args.disable_sol_attn or args.disable_easy_cache) and not args.triple_accel:
        parser.error("accelerator diagnostic switches require --triple-accel")
    if args.disable_sol_attn and not args.disable_easy_cache:
        parser.error("--disable-sol-attn also requires --disable-easy-cache")

    args.output_dir.mkdir(parents=True, exist_ok=True)
    records: list[dict[str, Any]] = []
    guide_image_name = ""
    guide_audio_name = ""
    for stage_index in range(1, args.stage_count + 1):
        stage_name = f"stage_{stage_index:02d}"
        stage_dir = args.output_dir / stage_name
        stage_dir.mkdir(parents=True, exist_ok=True)
        existing_videos = sorted(stage_dir.glob(f"{stage_name}_*.mp4"))
        if args.resume and existing_videos:
            video = existing_videos[0]
            run_record = stage_dir / f"{stage_name}_run.json"
            record = json.loads(run_record.read_text(encoding="utf-8")) if run_record.exists() else {
                "stage": stage_name,
                "outputs": [str(video)],
                "status": "reused",
            }
            print(f"[{stage_index}/{args.stage_count}] reusing {video}", flush=True)
        else:
            workflow, workflow_name = prepare_stage(
                stage_index,
                width=args.width,
                height=args.height,
                frames=args.frames,
                seed=args.seed + stage_index - 1,
                initial_image=args.initial_image,
                guide_image=guide_image_name,
                guide_audio=guide_audio_name,
                triple_accel=args.triple_accel,
                accelerator_verbose=args.accelerator_verbose,
                enable_sol_attn=not args.disable_sol_attn,
                enable_easy_cache=not args.disable_easy_cache,
                inference_profile=args.inference_profile,
            )
            print(f"[{stage_index}/{args.stage_count}] submitting {stage_name}", flush=True)
            record = run_stage(
                args.endpoint,
                workflow,
                workflow_name,
                output_dir=stage_dir,
                timeout=args.timeout,
                stage=stage_name,
                duration=args.frames / 24.0,
                prompt=CHAIN_PROMPTS[stage_index - 1],
                seed=args.seed + stage_index - 1,
                steps=20 if args.inference_profile == "native20" else 8,
            )
            videos = [Path(path) for path in record["outputs"] if Path(path).suffix.lower() == ".mp4"]
            if not videos:
                raise RuntimeError(f"{stage_name} produced no MP4")
            video = videos[0]
        records.append(record)

        if stage_index < args.stage_count:
            guide_image_name = f"h3_chain46_{stage_name}_last.png"
            guide_audio_name = f"h3_chain46_{stage_name}_tail.wav"
            local_image = stage_dir / guide_image_name
            local_audio = stage_dir / guide_audio_name
            extract_guides(video, local_image, local_audio, args.audio_tail)
            copy_guides(
                local_image,
                local_audio,
                ssh_target=args.ssh_target,
                ssh_port=args.ssh_port,
                remote_input_dir=args.remote_input_dir,
            )
            print(
                f"[{stage_index}/{args.stage_count}] uploaded actual final frame and {args.audio_tail:.3f}s audio tail",
                flush=True,
            )

        manifest = {
            "stage_count": args.stage_count,
            "addguide_count": max(0, args.stage_count - 1),
            "width": args.width,
            "height": args.height,
            "frames_per_stage": args.frames,
            "nominal_duration_seconds": args.stage_count * args.frames / 24.0,
            "audio_tail_seconds": args.audio_tail,
            "inference_profile": args.inference_profile,
            "steps_per_stage": 20 if args.inference_profile == "native20" else 8,
            "triple_acceleration": bool(args.triple_accel),
            "sol_attn_enabled": bool(args.triple_accel and not args.disable_sol_attn),
            "easy_cache_enabled": bool(args.triple_accel and not args.disable_easy_cache),
            "records": records,
        }
        (args.output_dir / "chain_manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    print(json.dumps(manifest, ensure_ascii=False, indent=2), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
