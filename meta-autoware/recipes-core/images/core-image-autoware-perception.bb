require ${COREBASE}/meta/recipes-core/images/core-image-minimal.bb

SUMMARY = "Autoware image with perception"
DESCRIPTION = "${SUMMARY}. On AUTOWARE_AI_BACKEND = cpu the learned nodes install only their launch files."
LICENSE = "MIT"

inherit ros_distro_${ROS_DISTRO}
inherit ${ROS_DISTRO_TYPE}_image

# ros-base, as upstream's images install: ros-core plus geometry2, rosbag2 and the KDL and URDF tools
IMAGE_INSTALL:append = " \
    ros-base \
    packagegroup-autoware-core \
    packagegroup-autoware-perception \
"
