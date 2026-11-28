require ${COREBASE}/meta/recipes-core/images/core-image-minimal.bb

SUMMARY = "Autoware image with perception"
DESCRIPTION = "${SUMMARY}. On AUTOWARE_AI_BACKEND = cpu the learned nodes install only their launch files."
LICENSE = "MIT"

inherit ros_distro_${ROS_DISTRO}
inherit ${ROS_DISTRO_TYPE}_image

IMAGE_INSTALL:append = " \
    ros-core \
    packagegroup-autoware-core \
    packagegroup-autoware-perception \
"
