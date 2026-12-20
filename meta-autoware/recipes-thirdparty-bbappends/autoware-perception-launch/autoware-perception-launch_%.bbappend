# The tracker aborts on a duplicate lidar_clustering channel with lidar_detection_model:=clustering
# Backport of autoware_launch#2008; drop it once SRCREV includes 8f7c6e01a2ce
FILESEXTRAPATHS:prepend := "${THISDIR}/files:"
SRC_URI += "file://0001-autoware_perception_launch-avoid-a-duplicate-tracker-channel.patch"
