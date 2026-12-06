#!/usr/bin/env bash
# Build the local MCD driver (tools/mcd_local.f90) against your MCD 6.2 copy. Run inside WSL / Linux.
#   sudo apt install -y gfortran libnetcdff-dev      (once)
#   bash tools/mcd_local_build.sh ~/MCD_6.2
set -euo pipefail
SRC="${1:?usage: bash tools/mcd_local_build.sh /path/to/MCD_6.2}"
[ -f "$SRC/mcd/MCD.F90" ] || { echo "$SRC/mcd/MCD.F90 not found: pass the MCD_6.2 folder (the one holding data/ and mcd/)" >&2; exit 1; }
HERE="$(cd "$(dirname "$0")" && pwd)"
OUT="$HERE/_mcd_local"
mkdir -p "$OUT"
cd "$OUT"
if command -v nf-config >/dev/null 2>&1; then
  NFF="$(nf-config --fflags) $(nf-config --flibs)"
else
  NFF="-lnetcdff -lnetcdf"
fi
# MCD.F90 first so MCD.mod exists when the driver is compiled
gfortran -O2 -fallow-argument-mismatch -ffree-line-length-none -I"$SRC/mcd" "$SRC/mcd/MCD.F90" "$HERE/mcd_local.f90" $NFF -o mcd_local
echo "built $OUT/mcd_local"
