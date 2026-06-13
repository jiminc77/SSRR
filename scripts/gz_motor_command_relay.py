#!/usr/bin/env python3
import signal
import time
from pathlib import Path
from gz.transport13 import Node
from gz.msgs10.actuators_pb2 import Actuators

SRC = "/x500_mono_cam_0/command/motor_speed"
DST = "/model/x500_mono_cam_0/command/motor_speed"
LOG = Path("artifacts/px4_execution/gz_motor_command_relay.log")
LOG.parent.mkdir(parents=True, exist_ok=True)
node = Node()
pub = node.advertise(DST, Actuators)
count = 0
running = True

def on_msg(msg):
    global count
    pub.publish(msg)
    count += 1
    if count <= 5 or count % 100 == 0:
        LOG.write_text(f"src={SRC}\ndst={DST}\nrelayed={count}\nlast_velocity={list(msg.velocity)}\n", encoding="utf-8")

def stop(signum, frame):
    global running
    running = False

signal.signal(signal.SIGTERM, stop)
signal.signal(signal.SIGINT, stop)
node.subscribe(Actuators, SRC, on_msg)
LOG.write_text(f"src={SRC}\ndst={DST}\nrelayed=0\n", encoding="utf-8")
while running:
    time.sleep(0.1)
LOG.write_text(f"src={SRC}\ndst={DST}\nrelayed={count}\nstopped=1\n", encoding="utf-8")
