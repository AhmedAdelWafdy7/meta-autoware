#!/usr/bin/env python3
"""Boot an image under qemu and check ROS 2 runs on it.

  ros-image-core       demo_nodes_cpp talker and demo_nodes_py listener exchange messages
  core-image-autoware  autoware_simple_pure_pursuit starts and publishes its control topic
  --acados             also autoware_path_optimizer, whose acados solver is generated at build time
  core-image-autoware-perception
                       also autoware_euclidean_cluster turns a test point cloud into a cluster,
                       and autoware_launch's perception component starts clustering, not CenterPoint

Run from the repo root after the image is built:
    tools/boot-test.py qemuarm64
    tools/boot-test.py qemuarm64 --image core-image-autoware

Exits 0 and prints PASS on success, non-zero and prints FAIL otherwise.
"""
import argparse
import re
import struct
import subprocess
import sys
from pathlib import Path

import pexpect

REPO_ROOT = Path(__file__).resolve().parent.parent
BUILD_DIR = REPO_ROOT / "build"
RUNQEMU = REPO_ROOT / "layers/openembedded-core/scripts/runqemu"

BOOT_TIMEOUT = 600
LOGIN_TIMEOUT = 60
ROS_TIMEOUT = 30
WAIT_TIMEOUT = 120  # no KVM for an x86-64 guest on an arm64 host, so nodes start slowly
PROMPT = r"[#\$]\s*$"

ROS_SHARE = "/opt/ros/jazzy/share"
PURE_PURSUIT_PARAMS = (
    f"--params-file {ROS_SHARE}/autoware_vehicle_info_utils/config/vehicle_info.param.yaml "
    f"--params-file {ROS_SHARE}/autoware_simple_pure_pursuit/config/simple_pure_pursuit.param.yaml"
)
PATH_OPTIMIZER_PARAMS = (
    f"--params-file {ROS_SHARE}/autoware_vehicle_info_utils/config/vehicle_info.param.yaml "
    f"--params-file {ROS_SHARE}/autoware_path_optimizer/config/path_optimizer.param.yaml "
    # ego_nearest_* thresholds, which the planning launch passes to every planner
    f"--params-file {ROS_SHARE}/autoware_planning_config/config/scenario_planning/common/nearest_search.param.yaml"
)


def fail(msg):
    print(f"FAIL: {msg}")
    sys.exit(1)


def find_qemuboot_conf(machine, image):
    # The image's qemuboot.conf carries the right qemu flags for any MACHINE.
    # One optional name segment (the ROS distro) so core-image-autoware-dev doesn't match.
    # Ask BitBake: TMPDIR is tmp-glibc on scarthgap and tmp from styhead, and a reused
    # build directory can hold both
    getvar = subprocess.run(["bitbake-getvar", "--value", "-q", "DEPLOY_DIR"],
                            cwd=BUILD_DIR, capture_output=True, text=True)
    lines = getvar.stdout.strip().splitlines()
    if getvar.returncode != 0 or not lines:
        fail(f"bitbake-getvar DEPLOY_DIR failed; run inside kas shell\n{getvar.stderr}")
    deploy_dir = Path(lines[-1]) / "images" / machine
    pattern = re.compile(rf"{re.escape(image)}(-[a-z0-9]+)?-{re.escape(machine)}\.rootfs\.qemuboot\.conf")
    matches = [p for p in deploy_dir.glob("*.qemuboot.conf") if pattern.fullmatch(p.name)]
    if not matches:
        fail(f"no {image} qemuboot.conf under {deploy_dir}; build the image first")
    return matches[0]


def wait_for(child, condition, timeout):
    """Poll a shell condition on the guest; returns once it holds or times out."""
    # Bounded by the guest clock, not an iteration count: under QEMU one `ros2 node list`
    # takes seconds, so counting iterations overran the expect timeout when the condition
    # never held. The "" keeps the marker out of the echoed command
    child.sendline(
        f"end=$(($(date +%s)+{timeout})); while ! {condition} && [ $(date +%s) -lt $end ]; "
        'do sleep 1; done; echo WAIT_""DONE'
    )
    # margin for the last check, which may start just before the deadline
    child.expect(r"WAIT_DONE", timeout=timeout + 2 * ROS_TIMEOUT)
    child.expect(PROMPT, timeout=ROS_TIMEOUT)


def start_background(child, command, tag):
    child.sendline(f"sh -c '{command} > /tmp/{tag}.log 2>&1 & echo {tag}_PID:$!'")
    child.expect(rf"{tag}_PID:(\d+)", timeout=ROS_TIMEOUT)
    pid = child.match.group(1)
    child.expect(PROMPT, timeout=ROS_TIMEOUT)
    return pid


def run(child, command):
    child.sendline(command)
    child.expect(PROMPT, timeout=ROS_TIMEOUT)
    return child.before


def check_talker_listener(child):
    # ros-image-core has no setup.sh, so set the environment by hand
    env = (
        "export AMENT_PREFIX_PATH=/opt/ros/jazzy;"
        "export PATH=/opt/ros/jazzy/bin:$PATH;"
        # python3.12 on scarthgap, python3.14 on wrynose
        "export PYTHONPATH=$(echo /opt/ros/jazzy/lib/python3.*/site-packages):$PYTHONPATH;"
        "export LD_LIBRARY_PATH=/opt/ros/jazzy/lib:$LD_LIBRARY_PATH;"
        # otherwise the listener's redirected stdout is block-buffered
        "export PYTHONUNBUFFERED=1;"
    )
    listener = start_background(child, f"{env} ros2 run demo_nodes_py listener", "LISTENER")
    talker = start_background(child, f"{env} ros2 run demo_nodes_cpp talker", "TALKER")
    wait_for(child, "grep -q 'I heard' /tmp/LISTENER.log", WAIT_TIMEOUT)
    output = run(child, f"kill {talker} {listener}; cat /tmp/LISTENER.log")
    if not re.search(r"I heard: \[Hello World", output):
        return f"listener log did not contain expected message:\n{output}"
    return None


# the guest shell wraps commands in OSC 3008 and cursor sequences
ESCAPES = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b\[[0-9;?]*[A-Za-z]|\x1b[78]")


def lines(output):
    return {line.strip() for line in ESCAPES.sub("", output).splitlines()}


def check_node(child, command, tag, node, topic, exercise=None):
    """Start a node, check it registers and advertises topic, then run exercise(child)."""
    run(child, ". /opt/ros/jazzy/setup.sh")
    pid = start_background(child, f". /opt/ros/jazzy/setup.sh; {command}", tag)
    wait_for(child, f"ros2 node list 2>/dev/null | grep -q '^{node}$'", WAIT_TIMEOUT)
    nodes = run(child, "ros2 node list")
    topics = run(child, "ros2 topic list")
    error = None
    if node not in lines(nodes):
        error = f"node {node} not running."
    elif topic not in lines(topics):
        error = f"{topic} topic missing. Topics:\n{topics}"
    elif exercise:
        error = exercise(child)
    log = run(child, f"kill {pid}; cat /tmp/{tag}.log")
    return f"{error} Node log:\n{log}" if error else None


def check_autoware_node(child):
    return check_node(
        child,
        f"ros2 run autoware_simple_pure_pursuit autoware_simple_pure_pursuit_exe "
        f"--ros-args {PURE_PURSUIT_PARAMS}",
        "PURSUIT", "/simple_pure_pursuit", "/simple_pure_pursuit/output/control_command",
    )


def check_path_optimizer(child):
    # loads the acados solver code generated at build time (kas/acados.yml)
    return check_node(
        child,
        f"ros2 run autoware_path_optimizer path_optimizer_node --ros-args {PATH_OPTIMIZER_PARAMS}",
        "POPT", "/path_optimizer", "/path_optimizer/output/path",
    )


def cluster_cloud():
    """PointCloud2 YAML: 12 points 0.1 m apart, one cluster at the node's default params."""
    data = b"".join(struct.pack("<3f", 5.0 + 0.1 * i, 0.0, 0.0) for i in range(12))
    fields = ", ".join(
        f"{{name: {n}, offset: {4 * i}, datatype: 7, count: 1}}" for i, n in enumerate("xyz"))
    return (
        f"{{header: {{frame_id: base_link}}, height: 1, width: 12, fields: [{fields}], "
        f"is_bigendian: false, point_step: 12, row_step: 144, data: {list(data)}, is_dense: true}}"
    )


def check_clusters(child):
    start_background(child, "ros2 topic echo --once /output", "CLUSTERS")
    start_background(
        child, f'ros2 topic pub -t 5 -r 1 /input sensor_msgs/msg/PointCloud2 "{cluster_cloud()}"', "CLOUD")
    wait_for(child, "grep -q 'cluster:' /tmp/CLUSTERS.log", WAIT_TIMEOUT)
    output = run(child, "cat /tmp/CLUSTERS.log")
    if "cluster:" not in output:
        return f"no cluster on /output for the test cloud:\n{output}"
    return None


def check_perception_launch(child):
    """Start autoware_launch's perception component with its defaults."""
    # no map server here, and the compare-map filter would block the container waiting for one
    pid = start_background(
        child,
        ". /opt/ros/jazzy/setup.sh; ros2 launch autoware_launch component_perception.launch.xml "
        "launch_pointcloud_container:=true pointcloud_container_name:=pointcloud_container "
        "use_pointcloud_map:=false",
        "PERCEPTION",
    )
    # match under /perception/, since the standalone node of the earlier check may still be
    # listed; the whole pipeline loads into one container, which takes minutes under QEMU
    wait_for(child, "ros2 node list 2>/dev/null | grep -q '^/perception/.*euclidean_cluster'", 3 * WAIT_TIMEOUT)
    # time for a node that fails on start-up to die
    nodes = run(child, "sleep 20; ros2 node list")
    log = run(child, f"kill -INT {pid}; sleep 10; cat /tmp/PERCEPTION.log")
    perception = [n for n in lines(nodes) if n.startswith("/perception/")]
    missing = [name for name in ("euclidean_cluster", "multi_object_tracker", "map_based_prediction",
                                 "occupancy_grid_map_node") if not any(name in n for n in perception)]
    if missing:
        return f"missing {', '.join(missing)}. Nodes:\n{nodes}\nLaunch log:\n{log}"
    # a component whose plugin was not built fails to load and the launch carries on
    if "centerpoint" in nodes or "process has died" in log or "Failed to load node" in log:
        return f"a node needing TensorRT started, a process died or a component did not load. Launch log:\n{log}"
    return None


def check_perception_node(child):
    # one of the perception nodes that has real CPU code without CUDA
    error = check_autoware_node(child) or check_node(
        child,
        "ros2 run autoware_euclidean_cluster euclidean_cluster_node "
        f"--ros-args --params-file {ROS_SHARE}/autoware_euclidean_cluster/config/euclidean_cluster.param.yaml",
        "CLUSTER", "/euclidean_cluster_node", "/output", check_clusters,
    )
    return error or check_perception_launch(child)


CHECKS = {
    "ros-image-core": (check_talker_listener, "512"),
    "core-image-autoware": (check_autoware_node, "4096"),
    "core-image-autoware-perception": (check_perception_node, "4096"),
}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("machine", help="e.g. qemuarm64, qemux86-64")
    parser.add_argument("--image", default="ros-image-core", choices=sorted(CHECKS))
    parser.add_argument("--acados", action="store_true",
                        help="also start the path optimizer (image built with kas/acados.yml)")
    args = parser.parse_args()
    if args.acados and args.image != "core-image-autoware":
        parser.error("--acados needs --image core-image-autoware")

    if not RUNQEMU.exists():
        fail(f"runqemu not found at {RUNQEMU}; run kas first")

    check, memory = CHECKS[args.image]
    child = pexpect.spawn(
        str(RUNQEMU),
        [str(find_qemuboot_conf(args.machine, args.image)), "nographic", "nonetwork", "snapshot",
         f"qemuparams=-m {memory}"],
        cwd=str(BUILD_DIR),
        timeout=BOOT_TIMEOUT,
        encoding="utf-8",
        codec_errors="ignore",
    )
    child.logfile = sys.stdout

    try:
        child.expect(r"login:", timeout=BOOT_TIMEOUT)
        child.sendline("root")
        # empty root password: either a shell straight away or an empty password
        if child.expect([r"Password:", PROMPT], timeout=LOGIN_TIMEOUT) == 0:
            child.sendline("")
            child.expect(PROMPT, timeout=LOGIN_TIMEOUT)

        error = check(child)
        if not error and args.acados:
            error = check_path_optimizer(child)

        child.sendline("poweroff -f")
        child.expect(pexpect.EOF, timeout=BOOT_TIMEOUT)
    except pexpect.TIMEOUT:
        fail(f"timed out waiting for expected output. Last buffer:\n{child.before}")
    finally:
        if child.isalive():
            child.terminate(force=True)

    if error:
        fail(error)
    print(f"\nPASS ({args.machine}, {args.image})")


if __name__ == "__main__":
    main()
