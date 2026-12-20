#! /bin/bash

echo "Build from docker.io/fedora:44"
ctr=$(buildah from docker.io/fedora:44)


echo "Install taskwarrior, git, and m"
buildah run $ctr /bin/bash -c 'dnf update -y'
buildah run $ctr /bin/bash -c 'dnf install git gcc -y'
buildah run $ctr /bin/bash -c 'dnf install python3.13 python3-pip -y'

buildah run $ctr /bin/bash -c 'dnf install task -y'

echo "commit the image"
buildah commit $ctr tw_p1
