# The upstream defaults start CenterPoint, the pointcloud-based occupancy grid map, the fine
# traffic light detector and the CNN classifier, which are only built with CUDA or TensorRT.
# On the cpu backend default to the nodes that run without them; the launch arguments still
# select the others.
FILESEXTRAPATHS:prepend := "${THISDIR}/files:"
SRC_URI += "${@'file://0001-autoware_launch-default-to-the-perception-nodes-that-run-without-CUDA.patch' if d.getVar('AUTOWARE_AI_BACKEND') == 'cpu' else ''}"
