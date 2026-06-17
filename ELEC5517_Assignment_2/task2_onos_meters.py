#!/usr/bin/env python3
"""
ELEC5517 Assignment II - Task 2
QoS via ONOS Meters, configured through the ONOS REST API.

Improvements over the first version:
  * Reads the ONOS-assigned meter id back from the controller instead of
    hard-coding meterId=1 (ONOS chooses the id, not the client).
  * Creates one meter per Canvas traffic class (lecture / discussion / exam).
  * Attaches metered flow rules that match the real server IPs.
  * Adds a security/isolation flow (drop) to keep student hosts from talking
    directly to each other (exam integrity) - demonstrates "isolation".
  * Controller IP/port/credentials are configurable via env vars so the same
    script works whether ONOS is on localhost or in another Docker container.

Usage:
  ONOS_IP=localhost python3 task2_onos_meters.py          # from the host
  ONOS_IP=172.17.0.3 python3 task2_onos_meters.py         # from mininet ctr
"""

import os
import sys
import json
import time
import requests
from requests.auth import HTTPBasicAuth

ONOS_IP = os.environ.get('ONOS_IP', 'localhost')
ONOS_PORT = os.environ.get('ONOS_PORT', '8181')
ONOS_USER = os.environ.get('ONOS_USER', 'onos')
ONOS_PASS = os.environ.get('ONOS_PASS', 'rocks')

BASE = 'http://%s:%s/onos/v1' % (ONOS_IP, ONOS_PORT)
AUTH = HTTPBasicAuth(ONOS_USER, ONOS_PASS)
# POSTs send a JSON body; GETs must NOT send Content-Type or ONOS replies 415.
HDRS = {'Content-Type': 'application/json', 'Accept': 'application/json'}
HDRS_GET = {'Accept': 'application/json'}

# Device that fronts the servers (s4): server-bound traffic is shaped here.
DEVICE = os.environ.get('CANVAS_DEVICE', 'of:0000000000000004')
# Student edge switch (s3): isolation rules must sit where the traffic
# actually transits. Student<->student traffic never reaches s4, so the
# drop rule belongs on the student leaf.
STUDENT_DEVICE = os.environ.get('CANVAS_STUDENT_DEVICE', 'of:0000000000000003')

# Canvas servers (must match task1_topology.py)
SRV_LEC = '10.0.3.1'
SRV_DIS = '10.0.3.2'
SRV_EXAM = '10.0.3.3'
STUDENT_NET = '10.0.2.0/24'


def wait_for_onos(timeout=180):
    """Block until the ONOS REST core is ready (returns 200)."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            r = requests.get(BASE + '/applications', auth=AUTH, timeout=5)
            if r.status_code == 200:
                return True
        except requests.RequestException:
            pass
        print('   ...waiting for ONOS REST API (%s)' % BASE)
        time.sleep(5)
    return False


def list_devices():
    r = requests.get(BASE + '/devices', auth=AUTH, headers=HDRS_GET, timeout=10)
    r.raise_for_status()
    return [d['id'] for d in r.json().get('devices', [])]


def create_meter(device, rate, burst, unit='KB_PER_SEC', band_type='DROP'):
    """POST a meter and return the ONOS-assigned meter id (string)."""
    body = {
        'deviceId': device,
        'unit': unit,
        'bands': [{'type': band_type, 'rate': rate, 'burstSize': burst}],
    }
    url = '%s/meters/%s' % (BASE, device)
    r = requests.post(url, data=json.dumps(body), headers=HDRS, auth=AUTH, timeout=10)
    if r.status_code not in (200, 201):
        print('   [!] meter POST failed %s: %s' % (r.status_code, r.text))
        return None

    # ONOS returns the meter id in the Location header and/or JSON body.
    meter_id = None
    if r.text.strip():
        try:
            meter_id = str(r.json().get('id'))
        except ValueError:
            pass
    if meter_id is None and 'Location' in r.headers:
        meter_id = r.headers['Location'].rstrip('/').split('/')[-1]

    # Confirm by reading meters back and matching the configured rate.
    if meter_id is None:
        for m in get_meters(device):
            for b in m.get('bands', []):
                if b.get('rate') == rate:
                    meter_id = str(m.get('id'))
    print('   [+] meter id=%s  rate=%s %s  band=%s' % (meter_id, rate, unit, band_type))
    return meter_id


def get_meters(device):
    r = requests.get('%s/meters/%s' % (BASE, device), auth=AUTH, headers=HDRS_GET, timeout=10)
    if r.status_code != 200:
        return []
    return r.json().get('meters', [])


def add_metered_flow(device, meter_id, ip_dst, ip_proto, l4_dst=None,
                     priority=45000, name=''):
    """Install a flow that matches traffic to ip_dst and applies the meter."""
    criteria = [
        {'type': 'ETH_TYPE', 'ethType': '0x0800'},
        {'type': 'IPV4_DST', 'ip': '%s/32' % ip_dst},
        {'type': 'IP_PROTO', 'protocol': ip_proto},
    ]
    if l4_dst is not None:
        key = 'TCP_DST' if ip_proto == 6 else 'UDP_DST'
        port_field = 'tcpPort' if ip_proto == 6 else 'udpPort'
        criteria.append({'type': key, port_field: l4_dst})

    flow = {
        'priority': priority,
        'timeout': 0,
        'isPermanent': True,
        'deviceId': device,
        'treatment': {
            'instructions': [
                {'type': 'METER', 'meterId': meter_id},
                {'type': 'OUTPUT', 'port': 'NORMAL'},
            ]
        },
        'selector': {'criteria': criteria},
    }
    r = requests.post('%s/flows/%s' % (BASE, device), data=json.dumps(flow),
                      headers=HDRS, auth=AUTH, timeout=10)
    ok = r.status_code in (200, 201)
    print('   [%s] metered flow %-10s -> %s (meter %s)'
          % ('+' if ok else '!', name, ip_dst, meter_id))
    if not ok:
        print('       %s %s' % (r.status_code, r.text))


def add_isolation_drop(device, src_net, dst_net, priority=60000, name=''):
    """High-priority DROP flow (empty treatment = drop) for isolation."""
    flow = {
        'priority': priority,
        'timeout': 0,
        'isPermanent': True,
        'deviceId': device,
        'treatment': {'instructions': []},
        'selector': {
            'criteria': [
                {'type': 'ETH_TYPE', 'ethType': '0x0800'},
                {'type': 'IPV4_SRC', 'ip': src_net},
                {'type': 'IPV4_DST', 'ip': dst_net},
            ]
        },
    }
    r = requests.post('%s/flows/%s' % (BASE, device), data=json.dumps(flow),
                      headers=HDRS, auth=AUTH, timeout=10)
    ok = r.status_code in (200, 201)
    print('   [%s] isolation DROP %-14s %s -> %s'
          % ('+' if ok else '!', name, src_net, dst_net))


def main():
    print('=== Task 2: ONOS Meters / QoS via REST API ===')
    print('ONOS endpoint: %s' % BASE)
    if not wait_for_onos():
        print('[!] ONOS REST API not reachable - is the controller up?')
        sys.exit(1)

    devices = list_devices()
    print('Devices seen by ONOS: %s' % (devices or 'NONE - start Mininet first'))
    if DEVICE not in devices:
        print('[!] Target device %s not present yet.' % DEVICE)
        print('    Start task1_topology.py (and let switches connect) first.')
        # continue anyway so the user can see the REST calls

    print('\n--- Creating meters (traffic shaping) ---')
    # Lecture video: cap to ~6 Mbit/s so chat/screen channels are not starved.
    m_lec = create_meter(DEVICE, rate=6000, burst=600)
    # Discussion rooms: best-effort cap ~3 Mbit/s.
    m_dis = create_meter(DEVICE, rate=3000, burst=300)
    # Exam: police bursts above ~8 Mbit/s to protect the shared exam path.
    m_exam = create_meter(DEVICE, rate=8000, burst=800)

    print('\n--- Attaching metered flows ---')
    if m_lec:
        add_metered_flow(DEVICE, m_lec, SRV_LEC, ip_proto=6, l4_dst=None,
                         name='lecture')
    if m_dis:
        add_metered_flow(DEVICE, m_dis, SRV_DIS, ip_proto=17, l4_dst=None,
                         name='discussion')
    if m_exam:
        add_metered_flow(DEVICE, m_exam, SRV_EXAM, ip_proto=6, l4_dst=None,
                         name='exam')

    print('\n--- Security / isolation flows ---')
    # Keep students from reaching each other directly (exam integrity).
    # Installed on the STUDENT edge switch, where that traffic transits.
    add_isolation_drop(STUDENT_DEVICE, STUDENT_NET, STUDENT_NET,
                       name='student<->student')

    print('\nDone. Verify with:')
    print('  curl -u %s:%s %s/meters/%s | python3 -m json.tool'
          % (ONOS_USER, ONOS_PASS, BASE, DEVICE))


if __name__ == '__main__':
    main()
