#!/usr/bin/env python3
"""
Craft and send a packet carrying the custom Canvas header (Task 3 demo).

The Canvas header sits on top of IPv4 (protocol 0x99) and is defined in
task3_canvas.p4 as:  traffic_type(8) | flags(8) | session_id(16).

Run inside the P4/BMv2 host (e.g. mininet h1):
    python3 send_canvas.py --type 3 --dst 10.0.3.3 --iface h1-eth0

traffic_type:  1 = lecture, 2 = chat/screen, 3 = exam
The BMv2 switch parses this header and sets the IPv4 DiffServ field
accordingly (EF for exam, AF41 for lecture), which you can confirm on the
receiver with tcpdump/wireshark.
"""
import argparse
from scapy.all import Ether, IP, Raw, sendp, bind_layers, Packet, ByteField, ShortField

IP_PROTO_CANVAS = 0x99


class Canvas(Packet):
    name = 'Canvas'
    fields_desc = [
        ByteField('traffic_type', 1),
        ByteField('flags', 0),
        ShortField('session_id', 0),
    ]


# Parse a Canvas header whenever IPv4 protocol == 0x99
bind_layers(IP, Canvas, proto=IP_PROTO_CANVAS)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--iface', default='h1-eth0')
    ap.add_argument('--dst', default='10.0.3.3')
    ap.add_argument('--type', type=int, default=3, help='1=lecture 2=chat 3=exam')
    ap.add_argument('--session', type=int, default=4242)
    ap.add_argument('--count', type=int, default=5)
    args = ap.parse_args()

    pkt = (Ether() /
           IP(dst=args.dst, proto=IP_PROTO_CANVAS) /
           Canvas(traffic_type=args.type, flags=0, session_id=args.session) /
           Raw(b'canvas-payload'))
    print('Sending %d packet(s) with Canvas traffic_type=%d to %s on %s'
          % (args.count, args.type, args.dst, args.iface))
    pkt.show2()
    sendp(pkt, iface=args.iface, count=args.count, inter=0.3)


if __name__ == '__main__':
    main()
