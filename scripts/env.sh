# FlowOps AI developer environment. Usage:  source scripts/env.sh
#
# Large, rebuildable artifacts (interpreter, PostgreSQL binaries, virtualenv, package caches,
# model files) live in FLOWOPS_STORE, by default the Windows D: drive mounted at /mnt/d.
# The PostgreSQL *data directory* stays on the Linux filesystem: NTFS cannot store the 0700
# permissions PostgreSQL requires for its data directory, so the server refuses to start there.
# Override any variable before sourcing to use other locations.

_flowops_repo="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

export FLOWOPS_REPO="$_flowops_repo"
export FLOWOPS_STORE="${FLOWOPS_STORE:-/mnt/d/flowops-ai-store}"

# micromamba: provides Python 3.12 and PostgreSQL 16 + pgvector in user space (ADR-0012)
export MAMBA_ROOT_PREFIX="$FLOWOPS_STORE/micromamba"
export FLOWOPS_CONDA_ENV="$MAMBA_ROOT_PREFIX/envs/flowops"

# uv: Python dependencies + lockfile. The virtualenv lives on the store, not in the repo.
export UV_CACHE_DIR="$FLOWOPS_STORE/cache/uv"
export UV_PROJECT_ENVIRONMENT="$FLOWOPS_STORE/venv"
export UV_PYTHON_DOWNLOADS=never
export UV_PYTHON="$FLOWOPS_CONDA_ENV/bin/python3.12"

# Other caches that would otherwise default to ~/.cache
export NPM_CONFIG_CACHE="$FLOWOPS_STORE/cache/npm"
export HF_HOME="$FLOWOPS_STORE/cache/huggingface"
export FASTEMBED_CACHE_PATH="$FLOWOPS_STORE/cache/fastembed"
export MYPY_CACHE_DIR="$FLOWOPS_STORE/cache/mypy"   # keeps ~55 MB off the nearly full /home
export PLAYWRIGHT_BROWSERS_PATH="$FLOWOPS_STORE/cache/ms-playwright"   # Chromium for e2e, off /home
export OLLAMA_MODELS="$FLOWOPS_STORE/ollama/models"

# PostgreSQL (local, user-space). Data on ext4; port 5433 avoids clashing with any system server.
export PGDATA="${PGDATA:-$FLOWOPS_REPO/.pgdata}"
export PGHOST="${PGHOST:-localhost}"
export PGPORT="${PGPORT:-5433}"
export PGUSER="${PGUSER:-flowops}"

export PATH="$FLOWOPS_STORE/bin:$UV_PROJECT_ENVIRONMENT/bin:$FLOWOPS_CONDA_ENV/bin:$PATH"

# ROS Humble (sourced by ~/.bashrc) injects its Python 3.10 site-packages into PYTHONPATH,
# which breaks pytest plugin collection and leaks foreign packages into imports.
unset PYTHONPATH

unset _flowops_repo
