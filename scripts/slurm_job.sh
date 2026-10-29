#!/bin/bash
# One btp command as a SLURM job on the IEOR lab cluster (docs/RUNNING_ON_A_SERVER.md). Submit from the project folder:
#   sbatch --job-name=m1_first --export=ALL,ARGS="--approach m1_first --instance hwh_stretch_0_30" scripts/slurm_job.sh
#   sbatch --job-name=tests --export=ALL,CMD=pytest,ARGS="-q" --time=01:00:00 scripts/slurm_job.sh
# CMD is the module run with python3 -m (default btp.run), ARGS its arguments. --time / --mem on the sbatch line
# override the lines below. Logs go to slurm_logs/ in the project folder (it must exist: mkdir -p slurm_logs).
#SBATCH --nodes=1
#SBATCH --ntasks=1
#SBATCH --cpus-per-task=1
#SBATCH --mem=16G
#SBATCH --time=48:00:00
#SBATCH --output=slurm_logs/%x_%j.out
#SBATCH --error=slurm_logs/%x_%j.err

set -eo pipefail
module load ieor-base || true
cd "$SLURM_SUBMIT_DIR"
export PYTHONPATH=$HOME/libs
echo "job $SLURM_JOB_ID on $(hostname): python3 -m ${CMD:-btp.run} $ARGS"
# ARGS is split into words on purpose
# shellcheck disable=SC2086
apptainer exec /opt/shared/containers/lab_base_image.sif python3 -m "${CMD:-btp.run}" $ARGS
