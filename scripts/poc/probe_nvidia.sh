#!/usr/bin/env bash
# Run on DGX. All writes stay in a new, explicitly supplied PoC directory.
set -u
if [ "$#" -ne 1 ] || [ -e "$1" ]; then
  echo "Usage: bash probe_nvidia.sh NEW_ABSOLUTE_POC_DIRECTORY" >&2
  exit 2
fi
poc_root="$1"
case "$poc_root" in /*) ;; *) echo "Use an absolute path" >&2; exit 2;; esac
mkdir -p "$poc_root"
uname -a > "$poc_root/environment.log"
cat /etc/os-release >> "$poc_root/environment.log"
sed /SERIAL/d /etc/dgx-release >> "$poc_root/environment.log"
/usr/local/cuda/bin/nvcc --version >> "$poc_root/environment.log" 2>&1
nvidia-smi --query-gpu=name,driver_version,compute_cap,memory.total --format=csv >> "$poc_root/environment.log"
python3 -m venv "$poc_root/vfx-venv" || exit 1
"$poc_root/vfx-venv/bin/pip" install --index-url https://pypi.org/simple --extra-index-url https://pypi.nvidia.com nvidia-vfx==0.1.0.1 > "$poc_root/install.log" 2>&1
echo "install_exit_code=$?" >> "$poc_root/install.log"
GIT_LFS_SKIP_SMUDGE=1 git clone --no-checkout https://github.com/NVIDIA-Maxine/nvidia-vfx-python-samples.git "$poc_root/python-sample" || exit 1
git -C "$poc_root/python-sample" checkout d16251161eeacb8e43b1a5496e511899a879fac8 || exit 1
/home/sjcta/software/ComfyUI-Project/venv/bin/python "$poc_root/python-sample/video_super_resolution.py" --help > "$poc_root/sample.log" 2>&1
echo "sample_exit_code=$?" >> "$poc_root/sample.log"
GIT_LFS_SKIP_SMUDGE=1 git clone --no-checkout https://github.com/NVIDIA-Maxine/VFX-SDK-Samples.git "$poc_root/cpp-sample" || exit 1
git -C "$poc_root/cpp-sample" checkout bbb3f84ce303f8e2034060dd2c4c516ccf7405f1 || exit 1
cmake -S "$poc_root/cpp-sample" -B "$poc_root/cpp-build" > "$poc_root/cmake.log" 2>&1
echo "cmake_exit_code=$?" >> "$poc_root/cmake.log"
ffmpeg -hide_banner -f lavfi -i color=size=1920x1080:rate=24 -frames:v 24 -c:v h264_nvenc -f null - > "$poc_root/nvenc.log" 2>&1
echo "nvenc_exit_code=$?" >> "$poc_root/nvenc.log"
echo "Inspect logs for PASS/BLOCKED/UNSUPPORTED; no production dependency was changed."
