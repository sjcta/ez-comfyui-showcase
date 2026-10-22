#!/usr/bin/env bash
set -euo pipefail

# Deploy the pinned upstream H3 Multishot node pack and the EZ prompt-director
# adapter to the isolated H3 ComfyUI lane.  The workflow itself is registered
# in this repository and is sent to ComfyUI as an API graph at run time.

project_root="$(cd "$(dirname "$0")/.." && pwd)"
remote_host="sjcta@10.10.10.75"
remote_comfy_root="/home/sjcta/software/ComfyUI-Project/ComfyUI-v0.30.0-staging"
remote_custom_nodes="$remote_comfy_root/custom_nodes"
remote_h3_node="$remote_custom_nodes/ComfyUI-H3-Multishot"
remote_ez_node="$remote_custom_nodes/ComfyUI-EZ-H3-PromptDirector"
upstream_repo="https://huggingface.co/joeygambino/MiniMax-H3-Multishot-Workflow"
upstream_revision="b60c1b56b1a90144385b6576d5cca0d3defd31c5"
download_dir="$(mktemp -d /private/tmp/minimax-h3-multishot.XXXXXX)"
trap 'rm -rf "$download_dir"' EXIT

upstream_files=(
  ".comfyignore"
  "LICENSE"
  "README.md"
  "__init__.py"
  "apply_gguf_arch_patch.py"
  "h3_advanced.py"
  "h3_avbank_probe.py"
  "h3_cartridge.py"
  "h3_episode_tools.py"
  "h3_extend.py"
  "h3_gguf_arch.py"
  "h3_interior_patch.py"
  "h3_keyframes.py"
  "h3_lora_stack.py"
  "h3_multishot_utils.py"
  "h3_ref_folder.py"
  "h3_remote_encode.py"
  "h3_speed_boosters.py"
  "h3_stream_master.py"
  "h3_tae_decode.py"
  "pyproject.toml"
  "rift_engine_script.py"
  "rift_prompt_source.py"
  "rift_script_picker.py"
  "rift_writer_unload.py"
  "web/js/h3_widget_persistence.js"
)

mkdir -p "$download_dir/web/js"
for relative_path in "${upstream_files[@]}"; do
  mkdir -p "$download_dir/$(dirname "$relative_path")"
  curl -sSL "$upstream_repo/resolve/$upstream_revision/nodes/ComfyUI-H3-Multishot/$relative_path" \
    -o "$download_dir/$relative_path"
done

ssh -o BatchMode=yes -o ConnectTimeout=8 "$remote_host" \
  "mkdir -p '$remote_h3_node' '$remote_ez_node'"
scp -P 22 -o BatchMode=yes -o ConnectTimeout=8 -r "$download_dir/." \
  "$remote_host:$remote_h3_node/"
scp -P 22 -o BatchMode=yes -o ConnectTimeout=8 -r \
  "$project_root/deploy/comfyui/ComfyUI-EZ-H3-PromptDirector/." \
  "$remote_host:$remote_ez_node/"

ssh -o BatchMode=yes -o ConnectTimeout=8 "$remote_host" \
  "systemctl --user daemon-reload; systemctl --user restart comfyui-h3.service; sleep 3; systemctl --user is-active comfyui-h3.service; curl -fsS http://127.0.0.1:8193/object_info | grep -q 'H3MultishotSampler'; curl -fsS http://127.0.0.1:8193/object_info | grep -q 'EZ_H3_MultishotPromptDirector'"

echo "MiniMax-H3 Multishot $upstream_revision deployed to $remote_host:$remote_h3_node"
echo "EZ prompt director deployed to $remote_host:$remote_ez_node"
