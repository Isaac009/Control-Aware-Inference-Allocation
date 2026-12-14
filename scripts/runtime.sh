#!/usr/bin/env bash
# Reuse the existing openpi environment without installing or writing in it.
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$PWD"
V="${CAIA_VLA_ROOT:-$HOME/dex_hand/paper_rnr/vla}"
export CAIA_VLA_ROOT="$V"
export LIBERO_CONFIG_PATH="$V/runtime/libero_config"
export CAIA_CKPT="$V/openpi-cache/openpi-assets/checkpoints/pi05_libero"
test -f "$LIBERO_CONFIG_PATH/config.yaml" && test -d "$CAIA_CKPT/params" || exit 3
export OPENPI_DATA_HOME="$ROOT/runtime/assets"
export XDG_CACHE_HOME="$ROOT/runtime/cache" TMPDIR="$ROOT/runtime/tmp"
export MPLCONFIGDIR="$ROOT/runtime/mpl" NUMBA_CACHE_DIR="$ROOT/runtime/numba"
export CUDA_CACHE_PATH="$ROOT/runtime/nvcache" PYTHONDONTWRITEBYTECODE=1
mkdir -p "$OPENPI_DATA_HOME/big_vision" "$XDG_CACHE_HOME" "$TMPDIR" "$MPLCONFIGDIR" "$NUMBA_CACHE_DIR" "$CUDA_CACHE_PATH"
tok=big_vision/paligemma_tokenizer.model
if [[ ! -e "$OPENPI_DATA_HOME/$tok" ]]; then
    cp -p "$V/openpi-cache/$tok" "$OPENPI_DATA_HOME/$tok"
fi
export LD_LIBRARY_PATH="$V/runtime/osmesa/root/usr/lib/x86_64-linux-gnu:${LD_LIBRARY_PATH:-}"
export MUJOCO_GL=osmesa PYOPENGL_PLATFORM=osmesa LIBGL_ALWAYS_SOFTWARE=1 GALLIUM_DRIVER=llvmpipe LP_NUM_THREADS="${LP_NUM_THREADS:-4}" PYNPUT_BACKEND=dummy
export OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 TOKENIZERS_PARALLELISM=false
export XLA_PYTHON_CLIENT_PREALLOCATE=false XLA_FLAGS="--xla_gpu_deterministic_ops=true --xla_gpu_autotune_level=0"
case "${CAIA_KERNELS:-strict}" in
    strict) ;;
    tuned)
        test -s "$V/runtime/xla_autotune_default.txt"
        export XLA_FLAGS="--xla_gpu_load_autotune_results_from=$V/runtime/xla_autotune_default.txt"
        ;;
    *) echo "Expected strict or tuned for CAIA_KERNELS" >&2; exit 2 ;;
esac
export PYTHONPATH="$ROOT:$V:$V/openpi/third_party/libero:$V/openpi/packages/openpi-client/src:$V/openpi/src"
if [[ "${CAIA_GPU:-cpu}" == cpu ]]; then
    export CUDA_VISIBLE_DEVICES="" JAX_PLATFORMS=cpu
else
    uuid=$(nvidia-smi --id="$CAIA_GPU" --query-gpu=uuid --format=csv,noheader)
    [[ $uuid = GPU-* && $uuid != *$'\n'* ]] || exit 4
    exec 8>"$ROOT/runtime/$uuid.lock"
    flock -n 8 || { echo "CAIA GPU already in use"; exit 4; }
    busy=$(nvidia-smi --id="$uuid" --query-compute-apps=pid --format=csv,noheader)
    [[ -z "$busy" ]] || { echo "GPU $CAIA_GPU occupied"; exit 4; }
    export CUDA_VISIBLE_DEVICES="$uuid" VLA_GPU_UUID="$uuid" JAX_PLATFORMS=cuda
    if [[ "${CAIA_RENDER:-egl}" == egl ]]; then
        unset LIBGL_ALWAYS_SOFTWARE GALLIUM_DRIVER
        export MUJOCO_GL=egl PYOPENGL_PLATFORM=egl MUJOCO_EGL_DEVICE_ID="$CAIA_GPU"
    fi
fi
exec "$V/openpi/.venv/bin/python" -u "$@"
