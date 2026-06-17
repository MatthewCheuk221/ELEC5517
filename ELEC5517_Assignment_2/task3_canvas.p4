/*
 * P4 Program for Canvas SDN (Task 3)
 * Defines a custom Canvas header to prioritize traffic types.
 * 
 * Traffic Types defined in the Custom Header:
 * 1 - Lecture Video
 * 2 - Chat/Screen Share
 * 3 - Exam
 */

#include <core.p4>
#include <v1model.p4>

// Protocol constants
const bit<16> ETHERTYPE_IPV4 = 0x0800;
const bit<8>  IP_PROTO_CANVAS = 0x99; // Custom protocol number for Canvas

// Standard Headers
header ethernet_t {
    bit<48> dstAddr;
    bit<48> srcAddr;
    bit<16> etherType;
}

header ipv4_t {
    bit<4>  version;
    bit<4>  ihl;
    bit<8>  diffserv;
    bit<16> totalLen;
    bit<16> identification;
    bit<3>  flags;
    bit<13> fragOffset;
    bit<8>  ttl;
    bit<8>  protocol;
    bit<16> hdrChecksum;
    bit<32> srcAddr;
    bit<32> dstAddr;
}

// --- Custom Canvas Header ---
header canvas_t {
    bit<8> traffic_type; // 1: Lecture, 2: Chat, 3: Exam
    bit<8> flags;
    bit<16> session_id;
}

struct metadata {
    // Empty
}

struct headers {
    ethernet_t ethernet;
    ipv4_t     ipv4;
    canvas_t   canvas;
}

// --- Parser ---
parser MyParser(packet_in packet,
                out headers hdr,
                inout metadata meta,
                inout standard_metadata_t standard_metadata) {
    state start {
        transition parse_ethernet;
    }
    state parse_ethernet {
        packet.extract(hdr.ethernet);
        transition select(hdr.ethernet.etherType) {
            ETHERTYPE_IPV4: parse_ipv4;
            default: accept;
        }
    }
    state parse_ipv4 {
        packet.extract(hdr.ipv4);
        transition select(hdr.ipv4.protocol) {
            IP_PROTO_CANVAS: parse_canvas;
            default: accept;
        }
    }
    state parse_canvas {
        packet.extract(hdr.canvas);
        transition accept;
    }
}

// --- Ingress Processing ---
control MyIngress(inout headers hdr,
                  inout metadata meta,
                  inout standard_metadata_t standard_metadata) {
                  
    action drop() {
        mark_to_drop(standard_metadata);
    }
    
    action ipv4_forward(bit<9> port, bit<48> srcMac, bit<48> dstMac) {
        standard_metadata.egress_spec = port;
        hdr.ethernet.srcAddr = srcMac;
        hdr.ethernet.dstAddr = dstMac;
        hdr.ipv4.ttl = hdr.ipv4.ttl - 1;
    }

    // QoS Actions based on Canvas traffic type
    action prioritize_exam() {
        // Expedited Forwarding (EF) for Exams
        hdr.ipv4.diffserv = 46; 
    }

    action prioritize_lecture() {
        // Assured Forwarding (AF41) for Lectures
        hdr.ipv4.diffserv = 34; 
    }

    table ipv4_lpm {
        key = {
            hdr.ipv4.dstAddr: lpm;
        }
        actions = {
            ipv4_forward;
            drop;
            NoAction;
        }
        size = 1024;
        default_action = drop();
    }
    
    table canvas_qos {
        key = {
            hdr.canvas.traffic_type: exact;
        }
        actions = {
            prioritize_exam;
            prioritize_lecture;
            NoAction;
        }
        size = 256;
        default_action = NoAction();
    }

    apply {
        if (hdr.ipv4.isValid()) {
            ipv4_lpm.apply();
            
            // If the packet contains our custom Canvas header, apply QoS policies
            if (hdr.canvas.isValid()) {
                canvas_qos.apply();
            }
        }
    }
}

// --- Egress Processing ---
control MyEgress(inout headers hdr,
                 inout metadata meta,
                 inout standard_metadata_t standard_metadata) {
    apply {
        // Egress logic (e.g., mapping to specific queues based on diffserv)
    }
}

// --- Checksum Verification (ingress) ---
control MyVerifyChecksum(inout headers hdr, inout metadata meta) {
    apply { }
}

// --- Checksum Computation ---
control MyComputeChecksum(inout headers hdr, inout metadata meta) {
    apply {
        update_checksum(
            hdr.ipv4.isValid(),
            { hdr.ipv4.version,
              hdr.ipv4.ihl,
              hdr.ipv4.diffserv,
              hdr.ipv4.totalLen,
              hdr.ipv4.identification,
              hdr.ipv4.flags,
              hdr.ipv4.fragOffset,
              hdr.ipv4.ttl,
              hdr.ipv4.protocol,
              hdr.ipv4.srcAddr,
              hdr.ipv4.dstAddr },
            hdr.ipv4.hdrChecksum,
            HashAlgorithm.csum16);
    }
}

// --- Deparser ---
control MyDeparser(packet_out packet, in headers hdr) {
    apply {
        packet.emit(hdr.ethernet);
        packet.emit(hdr.ipv4);
        packet.emit(hdr.canvas);
    }
}

// Switch Instance
V1Switch(
    MyParser(),
    MyVerifyChecksum(),
    MyIngress(),
    MyEgress(),
    MyComputeChecksum(),
    MyDeparser()
) main;
