#!/usr/bin/env bash
#
# ELEC5517 Assignment II - Canvas SDN deployment helper (host side)
#
# Deploys the Mininet topology (Task 1) into the running Mininet container and
# points it at the ONOS controller container. It copies the task scripts in,
# cleans stale Mininet state and launches the topology.
#
# Containers used (override with env vars):
#   MININET_CTR=mininet-dev   ONOS_CTR=onos
#
# Usage:
#   ./deploy.sh            # interactive Mininet CLI (good for screenshots)
#   ./deploy.sh --bg       # launch in background (pingall warm-up, then hold)
#
set -euo pipefail

MININET_CTR="${MININET_CTR:-mininet-dev}"
ONOS_CTR="${ONOS_CTR:-onos}"
N_STUDENTS="${N_STUDENTS:-3}"
HERE="$(cd "$(dirname "$0")" && pwd)"

echo "==> Locating ONOS container '${ONOS_CTR}'"
ONOS_IP="$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "${ONOS_CTR}")"
if [ -z "${ONOS_IP}" ]; then echo "ERROR: could not find ONOS IP"; exit 1; fi
echo "    ONOS IP = ${ONOS_IP}"

echo "==> Waiting for ONOS REST API to be ready"
for i in $(seq 1 60); do
  code="$(curl -s -o /dev/null -w '%{http_code}' -u onos:rocks \
          "http://localhost:8181/onos/v1/applications" || true)"
  [ "${code}" = "200" ] && { echo "    ONOS ready"; break; }
  echo "    ...waiting (${i}) http=${code}"; sleep 5
done

echo "==> Ensuring OVS is running inside ${MININET_CTR}"
docker exec "${MININET_CTR}" bash -lc \
  'ovs-vsctl show >/dev/null 2>&1 || /usr/share/openvswitch/scripts/ovs-ctl start >/dev/null 2>&1 || service openvswitch-switch start >/dev/null 2>&1; echo OVS ok'

echo "==> Copying task scripts into ${MININET_CTR}:/root/canvas"
docker exec "${MININET_CTR}" mkdir -p /root/canvas
for f in task1_topology.py task2_onos_meters.py task4_vnf_ids.py; do
  docker cp "${HERE}/${f}" "${MININET_CTR}:/root/canvas/${f}"
done

echo "==> Installing scapy in ${MININET_CTR} (for the VNF), if missing"
docker exec "${MININET_CTR}" bash -lc 'python3 -c "import scapy" 2>/dev/null || pip3 install --no-input scapy >/dev/null 2>&1; echo scapy ok'

echo "==> Cleaning any stale Mininet state"
docker exec "${MININET_CTR}" bash -lc '
  pkill -9 -f "[t]ask1_topology" 2>/dev/null || true
  sleep 1; mn -c >/dev/null 2>&1 || true
  for br in s1 s2 s3 s4; do ovs-vsctl --if-exists del-br $br; done
  for i in $(ip -o link show | sed -n "s/.*: \([^:@]*-eth[0-9]*\).*/\1/p"); do ip link del "$i" 2>/dev/null || true; done
  echo cleaned'

if [ "${1:-}" = "--bg" ]; then
  echo "==> Launching topology in BACKGROUND (warm-up pingall, then hold)"
  docker exec -d "${MININET_CTR}" bash -lc \
    "cd /root/canvas && printf 'pingall\npingall\nsh sleep 100000\nexit\n' | \
     python3 task1_topology.py --onos-ip ${ONOS_IP} --students ${N_STUDENTS} \
     > /root/canvas/mn.log 2>&1"
  echo "    Launched. Tail logs with:"
  echo "      docker exec ${MININET_CTR} tail -f /root/canvas/mn.log"
  echo "    Then push QoS meters (Task 2) from the host:"
  echo "      ONOS_IP=localhost python3 task2_onos_meters.py"
else
  echo "==> Launching interactive Mininet CLI (Ctrl-D / 'exit' to quit)"
  echo "    In another host terminal run:  ONOS_IP=localhost python3 task2_onos_meters.py"
  docker exec -it "${MININET_CTR}" bash -lc \
    "cd /root/canvas && python3 task1_topology.py --onos-ip ${ONOS_IP} --students ${N_STUDENTS}"
fi
