#!/usr/bin/env bash
#
# Compile the Canvas P4 program (Task 3) to BMv2 JSON using the p4lang/p4c
# container. The OVS-based Mininet container CANNOT run P4 - P4 needs the
# BMv2 software switch - so P4 lives in its own toolchain image.
#
# On Apple Silicon the p4c image is amd64-only, so we force the platform
# (it runs under emulation, exactly like the ONOS container).
#
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
SRC_DIR="$(cd "${HERE}/.." && pwd)"

echo "==> Compiling task3_canvas.p4 -> p4/canvas.json (BMv2 v1model)"
docker run --rm --platform linux/amd64 \
  -v "${SRC_DIR}:/work" -w /work \
  p4lang/p4c:latest \
  p4c-bm2-ss --p4v 16 \
    -o p4/canvas.json \
    --p4runtime-files p4/canvas_p4info.txt \
    task3_canvas.p4

echo "==> Done. Generated artifacts:"
ls -l "${SRC_DIR}/p4/canvas.json" "${SRC_DIR}/p4/canvas_p4info.txt" 2>/dev/null || true
echo
echo "canvas.json      -> BMv2 pipeline (load into simple_switch / stratum_bmv2)"
echo "canvas_p4info.txt -> P4Runtime info (for ONOS pipeconf / P4Runtime control)"
