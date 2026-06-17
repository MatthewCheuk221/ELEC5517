#!/usr/bin/env python3
"""
ELEC5517 Assignment II - Task 1
Canvas SDN topology for Mininet + remote ONOS controller.

Docker-ready: the ONOS controller usually runs in a *separate* container, so the
controller IP must be the ONOS container IP on the shared Docker network
(NOT 127.0.0.1). Pass it via the ONOS_IP environment variable or --onos-ip.

Design goals mapped to the assignment:
  * Online Lectures      -> srv_lec  (video + screen-share + chat channels)
  * Online Discussion    -> srv_dis  (student-initiated video rooms)
  * Online Exam          -> srv_exam (low-latency, large scale)
  * Isolation/Security   -> three IP segments (teacher/student/server) on
                            separate edge switches + a dedicated VNF host
  * Scalability          -> number of students is parameterised (--students)
  * QoS                  -> OVS QoS queues are pre-created on server-facing
                            links so ONOS meters / queues can shape traffic
                            (Task 2). OpenFlow 1.3 is forced so meters work.
"""

import os
import argparse
from mininet.topo import Topo
from mininet.net import Mininet
from mininet.node import RemoteController, OVSSwitch
from mininet.link import TCLink
from mininet.cli import CLI
from mininet.log import setLogLevel, info


# Canvas server addresses (the /24 server segment)
SRV_LEC = '10.0.3.1'    # Online lecture server (video/screen/chat)
SRV_DIS = '10.0.3.2'    # Online discussion-room server (video chat)
SRV_EXAM = '10.0.3.3'   # Online exam server (low latency, large scale)
VNF_IP = '10.0.3.10'    # VNF host (IDS / firewall - Task 4)


class CanvasTopo(Topo):
    """Leaf-spine topology: 1 core + 3 edge switches (teacher/student/server)."""

    def build(self, n_students=3):
        # Core (spine) switch
        core = self.addSwitch('s1', protocols='OpenFlow13')

        # Edge (leaf) switches - one per administrative segment for isolation
        edge_teacher = self.addSwitch('s2', protocols='OpenFlow13')
        edge_student = self.addSwitch('s3', protocols='OpenFlow13')
        edge_server = self.addSwitch('s4', protocols='OpenFlow13')

        # Spine<->leaf links: give them bandwidth so shaping/meters are visible
        for leaf in (edge_teacher, edge_student, edge_server):
            self.addLink(leaf, core, cls=TCLink, bw=100)

        # --- Teacher / lecturer segment (10.0.1.0/24 numbering) ---
        # All hosts share one L2 domain (/16) so ONOS reactive forwarding
        # (org.onosproject.fwd) can reach across edge switches without an
        # external router. Segment *isolation* is enforced by ONOS flow rules
        # (Task 2) and can be tightened with VLANs, not by L3 subnetting.
        # By default only the lecturer streams video.
        self.addHost('lec1', ip='10.0.1.1/16', mac='00:00:00:00:01:01')
        self.addLink('lec1', edge_teacher, cls=TCLink, bw=50)

        # --- Student segment (10.0.2.0/24 numbering) - scalable count ---
        for i in range(1, n_students + 1):
            name = 'st%d' % i
            self.addHost(name, ip='10.0.2.%d/16' % i,
                         mac='00:00:00:00:02:%02x' % i)
            self.addLink(name, edge_student, cls=TCLink, bw=20)

        # --- Server / VNF segment (10.0.3.0/24 numbering) ---
        self.addHost('srv_lec', ip=SRV_LEC + '/16', mac='00:00:00:00:03:01')
        self.addHost('srv_dis', ip=SRV_DIS + '/16', mac='00:00:00:00:03:02')
        self.addHost('srv_exam', ip=SRV_EXAM + '/16', mac='00:00:00:00:03:03')
        self.addHost('vnf', ip=VNF_IP + '/16', mac='00:00:00:00:03:0a')
        for s in ('srv_lec', 'srv_dis', 'srv_exam', 'vnf'):
            self.addLink(s, edge_server, cls=TCLink, bw=100)


def setup_qos_queues(net):
    """
    Pre-create OVS QoS queues on the server edge ports so meters/queues from
    ONOS (Task 2) have somewhere to map. Three classes:
        q0 best-effort, q1 lecture (AF), q2 exam (EF, min-rate guaranteed).
    This is done with ovs-vsctl on the switch that fronts the servers (s4).
    """
    info('*** Configuring OVS QoS queues on server edge (s4)\n')
    s4 = net.get('s4')
    for intf in s4.intfList():
        if intf.name == 'lo' or not intf.name.startswith('s4-eth'):
            continue
        # 100 Mbit linked port; three queues with different guarantees.
        s4.cmd(
            'ovs-vsctl -- set port %s qos=@newqos '
            '-- --id=@newqos create qos type=linux-htb '
            'other-config:max-rate=100000000 '
            'queues:0=@q0 queues:1=@q1 queues:2=@q2 '
            '-- --id=@q0 create queue other-config:max-rate=20000000 '
            '-- --id=@q1 create queue other-config:min-rate=30000000 '
            'other-config:max-rate=60000000 '
            '-- --id=@q2 create queue other-config:min-rate=40000000'
            % intf.name)
    info('*** QoS queues configured (q0=best-effort, q1=lecture, q2=exam)\n')


def run(onos_ip, n_students, qos):
    topo = CanvasTopo(n_students=n_students)
    net = Mininet(
        topo=topo,
        controller=lambda name: RemoteController(name, ip=onos_ip, port=6653),
        switch=OVSSwitch,
        link=TCLink,
        autoSetMacs=False,
        waitConnected=True,
    )
    net.start()

    if qos:
        setup_qos_queues(net)

    info('\n*** Canvas SDN is up.\n')
    info('*** Controller (ONOS): %s:6653\n' % onos_ip)
    info('*** Lecture=%s  Discussion=%s  Exam=%s  VNF=%s\n'
         % (SRV_LEC, SRV_DIS, SRV_EXAM, VNF_IP))
    info('*** Try:  pingall  |  st1 ping srv_exam  |  iperf st1 srv_lec\n\n')
    CLI(net)
    net.stop()


if __name__ == '__main__':
    setLogLevel('info')
    parser = argparse.ArgumentParser(description='Canvas SDN topology')
    parser.add_argument('--onos-ip', default=os.environ.get('ONOS_IP', '172.17.0.3'),
                        help='ONOS controller IP (default: $ONOS_IP or 172.17.0.3)')
    parser.add_argument('--students', type=int,
                        default=int(os.environ.get('N_STUDENTS', '3')),
                        help='number of student hosts (scalability demo)')
    parser.add_argument('--no-qos', action='store_true',
                        help='skip OVS QoS queue setup')
    args = parser.parse_args()
    run(args.onos_ip, args.students, qos=not args.no_qos)
