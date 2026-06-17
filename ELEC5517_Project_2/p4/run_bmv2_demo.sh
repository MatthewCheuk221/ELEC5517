#!/usr/bin/env bash
#
# Standalone BMv2 demo of the Canvas P4 program (Task 3) - no ONOS needed.
#
# Runs everything inside a privileged p4lang/behavioral-model container:
#   1. creates two veth pairs and wires them to a BMv2 simple_switch
#   2. loads the compiled pipeline (p4/canvas.json)
#   3. installs the demo table entries (p4/canvas_runtime.txt)
#   4. injects a Canvas-tagged packet and shows the DiffServ/TTL rewrite
#
# Prereq: run ./p4/compile_p4.sh first (produces p4/canvas.json).
#
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
SRC_DIR="$(cd "${HERE}/.." && pwd)"

if [ ! -f "${SRC_DIR}/p4/canvas.json" ]; then
  echo "p4/canvas.json missing - run ./p4/compile_p4.sh first"; exit 1
fi

# canvas-bmv2 = p4lang/behavioral-model + iproute2/ethtool (for veth setup).
if ! docker image inspect canvas-bmv2 >/dev/null 2>&1; then
  echo "==> Building canvas-bmv2 image (one-off)"
  docker build --platform linux/amd64 -t canvas-bmv2 -f "${HERE}/Dockerfile.bmv2" "${HERE}"
fi

docker run --rm --privileged --platform linux/amd64 \
  -v "${SRC_DIR}:/work" -w /work \
  canvas-bmv2 bash -c '
set -e
echo "==> Creating veth pairs"
ip link add veth0 type veth peer name veth1
ip link add veth2 type veth peer name veth3
for i in veth0 veth1 veth2 veth3; do
  ip link set "$i" up
  ethtool -K "$i" rx off tx off gso off tso off 2>/dev/null || true
done

echo "==> Starting BMv2 simple_switch (port1=veth1, port2=veth3)"
simple_switch --log-console --interface 1@veth1 --interface 2@veth3 \
  /work/p4/canvas.json --thrift-port 9090 >/tmp/ss.log 2>&1 &
sleep 4

echo "==> Loading table entries (stripping comments)"
grep -vE "^[[:space:]]*#|^[[:space:]]*$" /work/p4/canvas_runtime.txt \
  | simple_switch_CLI --thrift-port 9090 || true
sleep 1

echo
echo "############ EXAM traffic (traffic_type=3) ############"
python3 /work/p4/bmv2_canvas_test.py 3 || python /work/p4/bmv2_canvas_test.py 3
echo
echo "############ LECTURE traffic (traffic_type=1) ############"
python3 /work/p4/bmv2_canvas_test.py 1 || python /work/p4/bmv2_canvas_test.py 1
'
