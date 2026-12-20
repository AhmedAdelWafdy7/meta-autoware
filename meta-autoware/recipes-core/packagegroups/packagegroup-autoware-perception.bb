# Perception and the diffusion planner, on any machine. With AUTOWARE_AI_BACKEND = "cpu"
# the rule-based nodes work and the learned ones install only their launch files, as in
# upstream's CPU image.
DESCRIPTION = "Autoware perception"
LICENSE = "Apache-2.0"
PACKAGE_ARCH = "${MACHINE_ARCH}"

inherit packagegroup

PACKAGES = "${PN}"

RDEPENDS:${PN} += "autoware-perception-launch autoware-diffusion-planner"

# autoware_launch's component_perception.launch.xml, and the vehicle_model it defaults to
RDEPENDS:${PN} += "autoware-launch sample-vehicle-description"

# Not started by perception_launch, but in upstream's images
RDEPENDS:${PN} += " \
    autoware-calibration-status-classifier \
    autoware-camera-streampetr \
    autoware-lidar-frnet \
    autoware-tensorrt-bevformer \
    autoware-tensorrt-vad \
"
