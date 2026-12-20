require ${COREBASE}/meta/recipes-core/images/core-image-minimal.bb

SUMMARY = "Autoware image: packagegroup-autoware-core, GPU-free"
DESCRIPTION = "${SUMMARY}"
LICENSE = "MIT"

inherit ros_distro_${ROS_DISTRO}
inherit ${ROS_DISTRO_TYPE}_image

# ros-base, as upstream's images install: ros-core plus geometry2, rosbag2 and the KDL and URDF tools
IMAGE_INSTALL:append = " \
    ros-base \
    packagegroup-autoware-core \
"
