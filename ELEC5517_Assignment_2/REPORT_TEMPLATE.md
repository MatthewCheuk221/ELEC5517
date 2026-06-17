# ELEC5517 Assignment II - Report: Canvas SDN

**Group members:** [Name 1], [Name 2], ... (contributions at the end)

**Environment:** Mininet + Open vSwitch 2.13 (`mininet-dev` container), ONOS 3.x
controller (`onos` container, OpenFlow 1.3, REST API on :8181), and a separate
P4/BMv2 toolchain (`p4lang/p4c`) for Task 3. Both core containers share a Docker
bridge network; Mininet reaches ONOS at the ONOS container IP on :6653/:8181.

> Replace every *(screenshot: ...)* placeholder with your own captured image.

---

## Task 1 - SDN topology & design

### Method
We built a **leaf-spine** topology (`task1_topology.py`): a core switch `s1`
with three edge switches - `s2` (teacher/lecturer), `s3` (students), `s4`
(Canvas servers + VNF). Hosts:

- `lec1` - lecturer (only the lecturer streams video by default)
- `st1..stN` - students (count is parameterised with `--students` for scalability)
- `srv_lec` (10.0.3.1) lecture video/screen/chat, `srv_dis` (10.0.3.2)
  discussion rooms, `srv_exam` (10.0.3.3) exam server, `vnf` (10.0.3.10)

All hosts share a single L2 domain (`/16`) so ONOS reactive forwarding
(`org.onosproject.fwd`) reaches across edge switches without an external router;
**segment isolation is enforced with ONOS flow rules** (Task 2) rather than L3
subnets. `TCLink` bandwidths and three OVS QoS queues (best-effort / lecture /
exam) are configured on the server edge to support differentiation.

Run (inside `mininet-dev`, controller = ONOS container IP):
```bash
python3 task1_topology.py --onos-ip <onos_ip> --students 3
mininet> pingall
```

### Results
- ONOS discovered **4 devices** (`s1..s4`), **8 hosts**, and **6 inter-switch
  links** (LLDP).
- `pingall` -> **0% dropped (56/56 received)** once reactive flows were installed.

*(screenshot: `pingall` 0% dropped)*
*(screenshot: ONOS GUI topology showing s1-s4 + hosts)*

### Discussion
The leaf-spine design is **scalable** (add student edges/hosts without touching
the core - we demonstrate this with `--students`) and **reliable** (the core
gives multiple forwarding paths and a single point of policy). Keeping a flat L2
data plane lets ONOS own all forwarding decisions, which is what makes the
QoS/security policy in the later tasks possible.

---

## Task 2 - ONOS meters for QoS (REST API)

### Method
`task2_onos_meters.py` uses the ONOS REST API to:
1. Create one **meter** per Canvas class (lecture 6000, discussion 3000, exam
   8000 KB/s) on the server-edge switch `s4`, reading back the
   **ONOS-assigned meter id** (we do not hard-code it).
2. Attach **metered flow rules** matching each server IP (traffic shaping).
3. Install a **security isolation** flow (drop) on the student edge `s3` so
   students cannot reach each other directly during exams.

```bash
ONOS_IP=localhost python3 task2_onos_meters.py
curl -u onos:rocks http://localhost:8181/onos/v1/meters/of:0000000000000004 | python3 -m json.tool
```

### Results
- 3 meters created, all reported by ONOS in state **`ADDED`**, and confirmed
  **installed on the OVS datapath** (`ovs-ofctl -O OpenFlow13 dump-meters s4`).
- Isolation verified: `st1 -> st2` = **100% packet loss**, while
  `st1 -> srv_exam` = **0% loss** (students still reach the exam server).

*(screenshot: REST/curl meter output + `dump-meters s4`)*
*(screenshot: st1->st2 blocked, st1->srv_exam works)*

### Discussion
Meters give us **traffic shaping/policing** entirely from the controller via
REST, so QoS can be changed live (e.g. raise the exam allowance during the exam
window). Capping lecture video protects the low-latency chat/screen channels
from congestion. The isolation rule shows that **security is policy in the
controller**, not a property of the addressing - exactly the SDN value
proposition. (Key REST details: meter band uses `burstSize`; GETs must not send
a `Content-Type` header or ONOS returns HTTP 415.)

---

## Task 3 - P4 data-plane extension

### Method
`task3_canvas.p4` (v1model/BMv2) defines a **new custom header** `canvas_t`
(`traffic_type`, `flags`, `session_id`) carried over IPv4 (protocol `0x99`). The
ingress pipeline reads `traffic_type` in the `canvas_qos` table and rewrites the
IPv4 DiffServ field: **exam -> EF (46)**, **lecture -> AF41 (34)**. Because OVS
cannot execute P4, P4 runs on **BMv2 in a separate container**.

```bash
./p4/compile_p4.sh        # p4c -> p4/canvas.json + p4/canvas_p4info.txt
./p4/run_bmv2_demo.sh     # BMv2 simple_switch: load pipeline, inject tagged pkt
```

### Results
- P4 compiles cleanly to **`canvas.json`** (BMv2 pipeline) and
  **`canvas_p4info.txt`** (P4Runtime). The P4Runtime info confirms the
  `canvas_qos` table keyed on `hdr.canvas.traffic_type` with
  `prioritize_exam`/`prioritize_lecture` actions.
- Running on BMv2 (verified): a packet with `traffic_type=3` (exam) leaves the
  switch with **DiffServ rewritten 0 -> 46 (EF)**; `traffic_type=1` (lecture)
  -> **0 -> 34 (AF41)**; TTL decremented 64 -> 63. The custom header drove a
  data-plane QoS decision.

*(screenshot: successful `compile_p4.sh` output)*
*(screenshot: `run_bmv2_demo.sh` PASS output showing DiffServ 0->46 and 0->34)*

### Discussion
A custom header lets the Canvas application **tag its own traffic class once**,
and the switch classifies it **in the data plane at line rate** - no reactive
5-tuple inspection by the controller. QoS marking then follows the packet
end-to-end. This is the performance improvement P4 buys over fixed-function
forwarding. (See `README.md` section 6 for why P4 is a separate container and
how to integrate it with ONOS via P4Runtime if desired.)

---

## Task 4 - Security VNF (exam protection)

### Method
`task4_vnf_ids.py` is an IDS VNF that taps the exam server's switch-side port
(`s4-eth4`) with scapy, counts packets-per-second per source toward the exam
server, and on exceeding a threshold **automatically installs an ONOS drop
flow** for the offending source (closed-loop mitigation). It runs in the
container **root namespace** because a Mininet host namespace only has the data
plane and cannot reach the ONOS management network.

```bash
docker exec -d mininet-dev bash -lc \
  'cd /root/canvas && IFACE=s4-eth4 ONOS_IP=<onos_ip> python3 task4_vnf_ids.py > vnf.log 2>&1'
# attacker:
mininet> st1 ping -c 400 -i 0.003 srv_exam
```

### Results
- VNF detected the flood from `10.0.2.1` (> 50 pkt/s) and installed a
  priority-65000 **drop flow** in ONOS (`src 10.0.2.1 -> dst 10.0.3.3`).
- The flood dropped to **81.75% loss** mid-stream; a follow-up
  `st1 ping srv_exam` was **100% blocked**; OVS showed the drop flow with
  **~400 packets dropped**.

*(screenshot: VNF alert + "DROP flow installed" log)*
*(screenshot: post-block ping 100% loss + `dump-flows s4 | grep 65000`)*

### Discussion
The VNF adds **stateful detection** that the switch pipeline cannot do, then
uses the controller to enforce mitigation network-wide - protecting exam
availability (a DoS/cheating-bot defence). This demonstrates **NFV + SDN
closed-loop security**. A production version would steer exam traffic *through*
an inline VNF (service chaining) or mirror to a scale-out IDS cluster.

---

## Contributions
- [Name 1]: ...
- [Name 2]: ...
*(If omitted, equal contribution is assumed.)*
