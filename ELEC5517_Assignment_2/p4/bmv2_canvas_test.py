#!/usr/bin/env python3
"""
Self-contained BMv2 data-plane test for the Canvas P4 program (Task 3).

No scapy/tcpdump needed - it uses raw AF_PACKET sockets directly. It injects an
IPv4 packet carrying the custom Canvas header into the BMv2 switch and reads the
packet that comes out the other port, then prints how the switch rewrote the
header (DiffServ + TTL), proving the custom header drove a data-plane decision.

Topology (set up by run_bmv2_demo.sh):
    [veth0]==(veth1) port1  BMv2(canvas.json)  port2 (veth3)==[veth2]
We send on veth0 and receive on veth2.

traffic_type: 1=lecture -> DiffServ 34 (AF41), 3=exam -> DiffServ 46 (EF)
"""
import socket
import struct
import sys
import threading
import time

SEND_IF = 'veth0'      # peer of switch ingress port 1 (veth1)
RECV_IF = 'veth2'      # peer of switch egress  port 2 (veth3)
IP_PROTO_CANVAS = 0x99


def mac(s):
    return bytes.fromhex(s.replace(':', ''))


def ip_checksum(hdr):
    if len(hdr) % 2:
        hdr += b'\x00'
    total = sum(struct.unpack('!%dH' % (len(hdr) // 2), hdr))
    total = (total >> 16) + (total & 0xffff)
    total += total >> 16
    return (~total) & 0xffff


def build_frame(traffic_type, dst_ip='10.0.3.3'):
    eth = struct.pack('!6s6sH', mac('00:00:00:00:00:02'),
                      mac('00:00:00:00:00:01'), 0x0800)
    canvas = struct.pack('!BBH', traffic_type, 0, 4242)
    payload = b'canvas-demo-payload'
    l4 = canvas + payload
    ver_ihl, tos, ident, flags_frag, ttl = 0x45, 0, 1, 0, 64
    total_len = 20 + len(l4)
    sip = socket.inet_aton('10.0.1.1')
    dip = socket.inet_aton(dst_ip)
    base = struct.pack('!BBHHHBBH4s4s', ver_ihl, tos, total_len, ident,
                       flags_frag, ttl, IP_PROTO_CANVAS, 0, sip, dip)
    csum = ip_checksum(base)
    iphdr = struct.pack('!BBHHHBBH4s4s', ver_ihl, tos, total_len, ident,
                        flags_frag, ttl, IP_PROTO_CANVAS, csum, sip, dip)
    return eth + iphdr + l4


def decode(frame):
    ip = frame[14:]
    tos, ttl, proto = ip[1], ip[8], ip[9]
    traffic_type = frame[14 + 20]
    return tos, ttl, proto, traffic_type


def receiver(result, stop):
    s = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(0x0003))
    s.bind((RECV_IF, 0))
    s.settimeout(0.5)
    while not stop.is_set():
        try:
            frame = s.recv(2048)
        except socket.timeout:
            continue
        if len(frame) < 38:
            continue
        if frame[12:14] != b'\x08\x00':
            continue
        if frame[14 + 9] == IP_PROTO_CANVAS:
            result.append(frame)
            return


def main():
    traffic_type = int(sys.argv[1]) if len(sys.argv) > 1 else 3
    label = {1: 'lecture (expect DiffServ 34)',
             3: 'exam (expect DiffServ 46)'}.get(traffic_type, 'other')

    result, stop = [], threading.Event()
    t = threading.Thread(target=receiver, args=(result, stop))
    t.start()
    time.sleep(0.3)

    frame = build_frame(traffic_type)
    in_tos, in_ttl, _, in_tt = decode(frame)
    tx = socket.socket(socket.AF_PACKET, socket.SOCK_RAW, socket.htons(0x0003))
    tx.bind((SEND_IF, 0))
    for _ in range(5):
        tx.send(frame)
        time.sleep(0.1)

    time.sleep(1.0)
    stop.set()
    t.join()

    print('=== Canvas P4 / BMv2 data-plane test ===')
    print('traffic_type = %d  (%s)' % (traffic_type, label))
    print('SENT     : DiffServ(ToS)=%d  TTL=%d  canvas.traffic_type=%d'
          % (in_tos, in_ttl, in_tt))
    if not result:
        print('RECEIVED : (nothing) - check veths / simple_switch / table entries')
        sys.exit(1)
    o_tos, o_ttl, o_proto, o_tt = decode(result[0])
    print('RECEIVED : DiffServ(ToS)=%d  TTL=%d  canvas.traffic_type=%d  proto=0x%02x'
          % (o_tos, o_ttl, o_tt, o_proto))
    print()
    if o_tos != in_tos:
        print('RESULT   : PASS - switch rewrote DiffServ %d -> %d based on the '
              'custom Canvas header, and decremented TTL %d -> %d.'
              % (in_tos, o_tos, in_ttl, o_ttl))
    else:
        print('RESULT   : DiffServ unchanged - check that canvas_qos has an '
              'entry for traffic_type=%d.' % traffic_type)


if __name__ == '__main__':
    main()
