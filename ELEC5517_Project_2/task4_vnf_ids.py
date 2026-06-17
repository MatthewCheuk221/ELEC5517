#!/usr/bin/env python3
"""
ELEC5517 Assignment II - Task 4
VNF: lightweight Intrusion Detection / rate-limiter for the exam server.

Improvements over the first version:
  * When an attacker is detected the VNF AUTOMATICALLY installs a high-priority
    DROP flow in ONOS for the offending source IP (closed-loop mitigation),
    instead of only printing a comment.
  * Interface, exam-server IP, threshold and ONOS endpoint are configurable
    via environment variables, so it runs unchanged inside a Mininet host.
  * Falls back to a clear message if scapy is not installed.

IMPORTANT - where to run it:
  A Mininet host lives in an isolated namespace that only has the data-plane
  (10.0.0.0/16) and therefore CANNOT reach the ONOS management network
  (e.g. 172.17.0.3). So run this VNF in the *container root namespace*, where
  it can both (a) sniff the data plane and (b) reach the ONOS REST API:

    # inside the mininet container (root namespace), with the topology running:
    IFACE=s4-eth4 ONOS_IP=172.17.0.3 python3 task4_vnf_ids.py

  s4-eth4 is the switch-side port that faces the exam server, so the VNF sees
  all exam-bound traffic (an IDS-on-a-tap / SPAN-style deployment). For a true
  inline VNF you would steer traffic through it with ONOS flow rules.
"""

import os
import sys
import time
import json
import functools
from collections import defaultdict

# Flush prints immediately so the alert/mitigation log is visible in real time
# (important when stdout is redirected to a file).
print = functools.partial(print, flush=True)

try:
    from scapy.all import sniff, IP
except ImportError:
    sys.stderr.write(
        '[!] scapy is not installed. Install it inside the mininet container:\n'
        '      pip3 install scapy   (or: apt-get install -y python3-scapy)\n')
    sys.exit(1)

import urllib.request
import base64

# --- Config (overridable via env) ---
# Default to the switch-side port facing the exam server (root-namespace tap).
IFACE = os.environ.get('IFACE', 's4-eth4')
EXAM_SERVER_IP = os.environ.get('EXAM_SERVER_IP', '10.0.3.3')
MAX_PPS = int(os.environ.get('MAX_PPS', '50'))          # packets/sec threshold
ONOS_IP = os.environ.get('ONOS_IP', '172.17.0.3')
ONOS_PORT = os.environ.get('ONOS_PORT', '8181')
ONOS_USER = os.environ.get('ONOS_USER', 'onos')
ONOS_PASS = os.environ.get('ONOS_PASS', 'rocks')
DEVICE = os.environ.get('CANVAS_DEVICE', 'of:0000000000000004')

ip_tracker = defaultdict(list)
blocked = set()


def block_ip_via_onos(src_ip):
    """Install a permanent high-priority DROP flow for src_ip in ONOS."""
    url = 'http://%s:%s/onos/v1/flows/%s' % (ONOS_IP, ONOS_PORT, DEVICE)
    flow = {
        'priority': 65000,
        'timeout': 0,
        'isPermanent': True,
        'deviceId': DEVICE,
        'treatment': {'instructions': []},          # empty = drop
        'selector': {
            'criteria': [
                {'type': 'ETH_TYPE', 'ethType': '0x0800'},
                {'type': 'IPV4_SRC', 'ip': '%s/32' % src_ip},
                {'type': 'IPV4_DST', 'ip': '%s/32' % EXAM_SERVER_IP},
            ]
        },
    }
    data = json.dumps(flow).encode()
    req = urllib.request.Request(url, data=data, method='POST')
    token = base64.b64encode(('%s:%s' % (ONOS_USER, ONOS_PASS)).encode()).decode()
    req.add_header('Authorization', 'Basic %s' % token)
    req.add_header('Content-Type', 'application/json')
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            ok = resp.status in (200, 201)
        print('   [ONOS] DROP flow installed for %s (HTTP %s)' % (src_ip, resp.status))
        return ok
    except Exception as e:           # noqa: BLE001 - report and continue
        print('   [ONOS] failed to install drop flow for %s: %s' % (src_ip, e))
        return False


def analyze_packet(pkt):
    if IP not in pkt:
        return
    src_ip = pkt[IP].src
    if pkt[IP].dst != EXAM_SERVER_IP or src_ip in blocked:
        return

    now = time.time()
    ip_tracker[src_ip] = [t for t in ip_tracker[src_ip] if now - t < 1.0]
    ip_tracker[src_ip].append(now)

    if len(ip_tracker[src_ip]) > MAX_PPS:
        print('[ALERT] %s -> exam server at %d pkt/s (threshold %d): possible '
              'DoS / cheating bot' % (src_ip, len(ip_tracker[src_ip]), MAX_PPS))
        if block_ip_via_onos(src_ip):
            blocked.add(src_ip)


def main():
    print('=== Task 4: Exam-protection VNF (IDS + auto-mitigation) ===')
    print('iface=%s  exam=%s  threshold=%d pkt/s  onos=%s:%s'
          % (IFACE, EXAM_SERVER_IP, MAX_PPS, ONOS_IP, ONOS_PORT))
    print('Sniffing... (Ctrl-C to stop)')
    sniff(iface=IFACE, prn=analyze_packet, store=False)


if __name__ == '__main__':
    main()
