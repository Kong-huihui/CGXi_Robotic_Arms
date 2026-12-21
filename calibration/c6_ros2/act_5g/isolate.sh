# Sourced by arm.sh after the original device lock, route, environment and job checks.
mounts=(--ro-bind / / --dev /dev --proc /proc "${net[@]}" --bind "$OUT" "$OUT" "${extra[@]}" --bind "$job/ipc" "$job/ipc" --chdir "$PWD")
command=("$sim/python.sh" -B -u "$script" "${args[@]}")
if /usr/bin/bwrap --ro-bind / / --dev /dev --proc /proc /usr/bin/true 2>/dev/null; then
    exec /usr/bin/bwrap "${mounts[@]}" -- "${command[@]}"
fi
# On Ubuntu with restricted user namespaces, let the system bwrap mount the
# same isolated tree. Drop all privileges before loading the project.
uid=$(/usr/bin/id -u)
gid=$(/usr/bin/id -g)
[[ "$uid" != 0 && "$PWD" == /home/workcell/Desktop/CGxi && "$job" == "$PWD"/.isaacsim-local/check/* ]]
[[ "$(stat -c %u "$job")" == "$uid" && ! -L "$OUT" && ! -L "$job/ipc" ]]
env_args=()
for name in HOME PATH PYTHONPATH LD_LIBRARY_PATH TMPDIR OUT ROS_HOME ROS_LOG_DIR ROS_DISTRO ROS_LOCALHOST_ONLY RMW_IMPLEMENTATION ROS_DOMAIN_ID PYTHONDONTWRITEBYTECODE PYTHONNOUSERSITE OPENBLAS_NUM_THREADS OMP_NUM_THREADS MKL_NUM_THREADS; do
    env_args+=("$name=${!name}")
done
# Keep the existing PID namespace for arm.py's read-only policy liveness probe.
exec /usr/bin/sudo -n /usr/bin/bwrap --die-with-parent "${mounts[@]}" -- \
    /usr/bin/setpriv --reuid="$uid" --regid="$gid" --clear-groups --no-new-privs --bounding-set=-all -- \
    /usr/bin/env -i "${env_args[@]}" "${command[@]}"
