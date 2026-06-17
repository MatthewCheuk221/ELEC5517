# ELEC5517 Assignment II - Canvas SDN (Docker deployment & testing)

An SDN for an online-learning "Canvas" system supporting **online lectures**,
**discussion rooms** and **online exams**, built on **Mininet + ONOS**, with QoS
via ONOS **meters**, a **P4** data-plane extension, and a security **VNF**.

This is the single guide for deploying and testing everything in Docker.

---

## 1. Containers

| Role | Image | Container | Notes |
|------|-------|-----------|-------|
| Controller | `onosproject/onos:latest` | `onos` | OpenFlow 1.3, REST :8181, GUI :8181/onos/ui (onos/rocks) |
| Data plane | `mininet-standalone` | `mininet-dev` | OVS 2.13, Mininet, python3 - **run Mininet here** |
| P4 (Task 3) | `p4lang/p4c` (+ optional BMv2) | *separate* | OVS can't run P4 - see Section 6 |

### Apple Silicon (arm64) notes
The `onos` and `p4lang/p4c` images are `amd64` and run under emulation, so ONOS
can take a few minutes to boot. If the ONOS REST API is stuck on HTTP 503 for a
long time, a stale datastore is blocking startup - recreate it cleanly:

```bash
docker rm -f onos
docker run -d --name onos -p 6653:6653 -p 8101:8101 -p 8181:8181 \
  -e ONOS_APPS=drivers,openflow,lldpprovider,hostprovider,proxyarp,fwd,gui \
  onosproject/onos:latest
# wait until this returns 200:
curl -s -o /dev/null -w '%{http_code}\n' -u onos:rocks http://localhost:8181/onos/v1/applications
```

---

## 2. Where to run what (important)

- **Mininet / OVS** only exist **inside `mininet-dev`**. Running
  `task1_topology.py` on the macOS host fails with `No module named 'mininet'`.
- **`task2_onos_meters.py`** runs from **either** the host or the container - it
  only needs `requests` and the ONOS REST API.
- **`task4_vnf_ids.py`** must run in the container **root namespace** (not a
  Mininet host), because a Mininet host can't reach the ONOS management network.

### Which `ONOS_IP` to use
The value depends on where you run from:

| Run from | `ONOS_IP` | Why |
|----------|-----------|-----|
| macOS host | `localhost` | ONOS ports are published to the host |
| inside `mininet-dev` | the ONOS **container bridge IP** | container-to-container over the Docker bridge |

The Docker bridge IP **is not stable across restarts**. Always look it up:
```bash
docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' onos
```
`./deploy.sh` does this for you automatically.

#### Why `echo $ONOS_IP` prints nothing
Writing the variable **inline** before a command only sets it for that single
command's environment - it does **not** persist in your shell:
```bash
ONOS_IP=localhost python3 task2_onos_meters.py   # works (script sees localhost)
echo $ONOS_IP                                     # prints an empty line - expected!
```
This is normal shell behaviour, not a bug. If you want it to stick for the rest
of the session, `export` it instead:
```bash
export ONOS_IP=localhost      # now persists in this shell
python3 task2_onos_meters.py
echo $ONOS_IP                 # prints: localhost
```
(`export` lasts only for the current terminal session; open a new terminal and
you set it again.)

---

## 3. Quick start

```bash
# From the macOS host, in this project directory:
./deploy.sh            # interactive Mininet CLI (best for screenshots)
#   or
./deploy.sh --bg       # background: warms up with pingall, then holds

# Push QoS meters + isolation flows (Task 2), from the host:
ONOS_IP=localhost python3 task2_onos_meters.py

# Run the exam-protection VNF (Task 4) in the container root namespace:
ONOS_IP=$(docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' onos)
docker exec -d mininet-dev bash -lc \
  "cd /root/canvas && IFACE=s4-eth4 ONOS_IP=${ONOS_IP} python3 task4_vnf_ids.py > vnf.log 2>&1"

# Compile P4 (Task 3):
./p4/compile_p4.sh
```

### Manual launch inside the container
The default Docker `bridge` network has **no name resolution**, so `onos` is NOT
resolvable from inside the container (`getent hosts onos` returns nothing). Get
the IP on the **host** first, then paste it into the container command:
```bash
# 1) On the macOS host - find the current ONOS IP:
docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' onos
#    e.g. -> 172.17.0.3

# 2) Inside the container - launch with that IP:
docker exec -it mininet-dev bash
pkill -9 -f "[t]ask1_topology"; mn -c          # stop any prior run, clean veths
cd /root/canvas
python3 task1_topology.py --onos-ip 172.17.0.3 --students 3
mininet> pingall
```

> Tip: to make the name `onos` resolvable from inside the container (so you can
> stop chasing the changing IP), put both containers on a user-defined network:
> ```bash
> docker network create canvas-net
> docker network connect canvas-net onos
> docker network connect canvas-net mininet-dev
> # then inside mininet-dev you can use --onos-ip onos
> ```

---

## 4. Tasks

### Task 1 - Topology & design (`task1_topology.py`)
Leaf-spine: core `s1` + edge `s2` (teacher), `s3` (students), `s4` (servers/VNF).
Hosts: `lec1`, `st1..stN` (scalable via `--students`), `srv_lec` (10.0.3.1),
`srv_dis` (10.0.3.2), `srv_exam` (10.0.3.3), `vnf` (10.0.3.10). All hosts share
one L2 domain (`/16`) so ONOS reactive forwarding (`fwd`) reaches across edges
without a router; **isolation is enforced by ONOS flow rules**, not subnets. OVS
QoS queues (q0/q1/q2) are pre-created on the server edge.

### Task 2 - ONOS meters via REST (`task2_onos_meters.py`)
Creates one meter per class (lecture/discussion/exam) on `s4`, reads back the
ONOS-assigned meter id, attaches metered flows to the server IPs, and installs a
student-to-student **isolation drop** on the student edge switch `s3`.
```bash
ONOS_IP=localhost python3 task2_onos_meters.py
curl -u onos:rocks http://localhost:8181/onos/v1/meters/of:0000000000000004 | python3 -m json.tool
```

### Task 3 - P4 (`task3_canvas.p4`, `p4/`)
Custom `canvas_t` header (`traffic_type`, `flags`, `session_id`) classifies
traffic in the data plane and maps exam->EF, lecture->AF41. Runs on **BMv2 in a
separate container** (see Section 6). Compiles to `p4/canvas.json` +
`p4/canvas_p4info.txt`.

### Task 4 - VNF (`task4_vnf_ids.py`)
IDS VNF taps the exam server's switch port (`s4-eth4`), detects a flood
(> N pkt/s to the exam server) and **auto-installs an ONOS drop flow** for the
offender (closed-loop mitigation). Runs in the container root namespace.

---

## 5. Verified behaviour (this environment)

- `pingall` -> full connectivity; once `task2` isolation is applied the only
  drops are the 6 **student<->student** pairs (~10%) - that is the policy
  working, all other pairs are 100% reachable.
- Meters created and **installed on the OVS datapath** (state `ADDED`).
- Isolation: `st1 -> st2` = **100% loss**, `st1 -> srv_exam` = **0% loss**.
- VNF: flood detected -> ONOS drop flow installed -> attacker **100% blocked**.
- P4: compiles to BMv2 JSON; `canvas_qos` keyed on `hdr.canvas.traffic_type`.

Useful demo commands at the `mininet>` prompt:
```
st1 ping -c3 st2          # 100% loss -> isolation
st1 ping -c3 srv_exam     # 0% loss   -> exam reachable
lec1 ping -c3 srv_lec     # 0% loss   -> lecturer -> lecture server
iperf st1 srv_lec         # throughput through the shaped path
links                     # spine-leaf links
```

---

## 6. Task 3 - P4: why a separate container, and how to run it

### Short answer
**Yes, run P4 - but in its own container, NOT `mininet-dev`.**
`mininet-dev` forwards with **Open vSwitch**, a fixed-function switch that
**cannot execute P4**. P4 needs a P4-programmable target, in practice the
**BMv2 `simple_switch`** software switch (plus the `p4c` compiler). So Task 3 is
a separate environment from Tasks 1, 2 and 4. `p4lang/p4c` is the **compiler
only** - it produces the BMv2 pipeline but does not forward packets.

| | Tasks 1/2/4 (`mininet-dev`) | Task 3 (P4) |
|-|-----------------------------|-------------|
| Data plane | Open vSwitch | BMv2 `simple_switch` |
| Control | ONOS (OpenFlow 1.3) | BMv2 CLI / P4Runtime |
| Image | `mininet-standalone` | `p4lang/p4c` (+ a BMv2/Mininet image) |

### Option A - Standalone BMv2 (recommended, verified)
One command compiles, wires a BMv2 `simple_switch` to two veth pairs, loads the
table entries, injects a Canvas-tagged packet and prints the DiffServ/TTL
rewrite. It runs on `p4lang/behavioral-model` (auto-extended to `canvas-bmv2`
with `iproute2`/`ethtool`, since the base image has no `ip`):
```bash
./p4/compile_p4.sh        # 1) -> p4/canvas.json + p4/canvas_p4info.txt
./p4/run_bmv2_demo.sh     # 2) builds canvas-bmv2 (first run) then runs the demo
```
Expected output (verified):
```
EXAM    traffic_type=3 : DiffServ 0 -> 46 (EF),   TTL 64 -> 63   PASS
LECTURE traffic_type=1 : DiffServ 0 -> 34 (AF41), TTL 64 -> 63   PASS
```
This proves the switch parses the custom `canvas_t` header and marks QoS in the
data plane. Internally the demo runs:
`simple_switch -i 1@veth1 -i 2@veth3 p4/canvas.json` +
`simple_switch_CLI < p4/canvas_runtime.txt`.

### Option B - ONOS + BMv2 via P4Runtime (advanced, integrated)
Keep one controller (ONOS) for everything: run BMv2 in Mininet with
**`opennetworking/p4mn`** (note: the org is `opennetworking`, not
`opennetworkinglab`) or `opennetworking/mn-stratum`, and have ONOS push the
pipeline via a *pipeconf* built from `canvas.json` + `canvas_p4info.txt`. Here
the P4 program is loaded over P4Runtime by ONOS, not with a `--custom` flag.
Heavier (Java/Bazel pipeconf app); Option A is enough to demonstrate Task 3.

### Why P4 here (design rationale)
The custom `canvas_t` header lets the application tag its traffic class once, and
the switch classifies it **in the data plane at line rate** by reading one
header field - no reactive 5-tuple inspection by the controller. Exam traffic is
mapped to DiffServ EF (46) and lecture to AF41 (34), so QoS follows the packet
end-to-end. That is the performance win P4 buys you.

### P4 files
- `task3_canvas.p4` - the P4 program (custom header + parser + QoS tables)
- `p4/compile_p4.sh` - compile to BMv2 JSON + P4Runtime info (forces amd64)
- `p4/run_bmv2_demo.sh` - one-shot standalone BMv2 demo (Option A, verified)
- `p4/bmv2_canvas_test.py` - raw-socket injector/checker used by the demo
- `p4/Dockerfile.bmv2` - `canvas-bmv2` image (BMv2 + iproute2/ethtool)
- `p4/canvas.json`, `p4/canvas_p4info.txt` - generated artifacts
- `p4/canvas_runtime.txt` - demo table entries for `ipv4_lpm` and `canvas_qos`
- `p4/send_canvas.py` - scapy sender (for the Mininet/P4 Option-B path)

---

## 7. Troubleshooting

- **`echo $ONOS_IP` prints nothing** - expected. `ONOS_IP=x cmd` only sets it
  for that one command; use `export ONOS_IP=x` to keep it (Section 2).
- **`No module named 'mininet'`** - you're on the host; run Mininet inside
  `mininet-dev`.
- **Stale veths / `RTNETLINK ... File exists`** - `docker exec mininet-dev mn -c`.
- **Switches not connecting** - confirm `--onos-ip` matches the current ONOS
  bridge IP (it changes on restart; see Section 2).
- **`Unable to contact the remote controller` at startup** - usually a transient
  message; if "Waiting for switches to connect" then lists the switches, it
  connected fine.
- **Meter POST 400 `burstSize required`** / **GET 415** - already handled in the
  scripts (band uses `burstSize`; GETs don't send `Content-Type`).
- **ONOS stuck on HTTP 503** - recreate it cleanly (Section 1).

---

## 8. File map
```
task1_topology.py     Task 1 - Mininet leaf-spine topology
task2_onos_meters.py  Task 2 - ONOS meters + isolation via REST
task3_canvas.p4       Task 3 - P4 program (custom Canvas header)
task4_vnf_ids.py      Task 4 - IDS VNF with ONOS auto-block
deploy.sh             Host helper: copy scripts, detect ONOS IP, launch topo
REPORT_TEMPLATE.md    Report skeleton (Method/Results/Discussion + screenshots)
p4/                   P4 compile script, generated artifacts, runtime, sender
```
