#! /bin/bash

echo "Build from localhost/tw_p1"
ctr=$(buildah from localhost/tw_p1)

buildah run $ctr /bin/sh -c 'git clone https://github.com/djotaku/taskwarrior_web.git'

buildah run $ctr /bin/sh -c 'curl -LsSf https://astral.sh/uv/install.sh | sh'

buildah config --env PATH="/taskwarrior_web/.venv/bin:/root/.local/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin" $ctr

buildah run $ctr /bin/sh -c '/root/.local/bin/uv python install 3.13'

buildah run --workingdir /taskwarrior_web $ctr /bin/sh -c 'uv sync --no-install-project --no-dev'

buildah run --workingdir /taskwarrior_web $ctr /bin/sh -c 'uv pip install gunicorn'

echo "Set the volumes"
buildah config --volume /taskwarrior_web/ $ctr
buildah config --volume /root/.task/ $ctr

echo "set the timezone"
buildah run $ctr /bin/bash -c 'ln -snf /usr/share/zoneinfo/America/New_York /etc/localtime && echo America/New_York > /etc/timezone'

echo "set the command to run"
buildah config --cmd "gunicorn --chdir taskwarrior_web/src/ -b 0.0.0.0:8000 app:app --reload" $ctr

echo "commit the image"
buildah commit $ctr taskwarrior_web
