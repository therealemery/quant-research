#!/bin/sh
# Build one new environment from the checked-out commit. Never upgrade in place.
set -eu
umask 077
die() { echo "$*" >&2; exit 2; }
[ "$#" -ge 1 ] && [ "$#" -le 2 ] || die 'Usage: bootstrap.sh qlib|rdagent [label]'
tool=$1
case "$tool" in
    qlib) repo=qlib; version=0.1.dev1 ;;
    rdagent) repo=RD-Agent; version=1.0.0 ;;
    *) die 'Unknown framework' ;;
esac
label=${2:-}
case "$label" in *[!a-zA-Z0-9_-]*) die 'Invalid environment label' ;; esac
case "$label" in src) die 'Reserved environment label' ;; esac
here=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)
root=$(CDPATH='' cd -- "$here/../.." && pwd -P)
base="$root/.local/upstreams"
dest="$base/$tool${label:+-$label}"
src="$root/.upstream/$repo"
for dir in "$root/.local" "$base" "$root/.upstream" "$src"; do
    [ ! -L "$dir" ] || die 'Refusing symlinked project directories'
done
[ ! -e "$dest" ] && [ ! -L "$dest" ] || die 'Environment exists. Pass a new label.'
[ -d "$src/.git" ] || die 'Missing upstream checkout. See root README.'
uv=$(command -v uv) || die 'uv is required'
mkdir -p "$base"
scratch=$(mktemp -d "$base/build.XXXXXXXX")
trap 'rm -rf -- "$scratch"' EXIT
trap 'exit 1' INT TERM HUP
py=$("$uv" python find --no-project --no-config --no-python-downloads --cache-dir "$scratch/cache" 3.11)
# Only the package installer needs network. No model, GitHub or cloud credentials.
clean() {
    env -i HOME="$scratch" TMPDIR="$scratch" PATH=/usr/bin:/bin:/usr/sbin:/sbin LANG=en_US.UTF-8 \
        GIT_ALLOW_PROTOCOL=file GIT_CONFIG_NOSYSTEM=1 GIT_NO_REPLACE_OBJECTS=1 \
        UV_PYTHON_DOWNLOADS=never \
        UV_CACHE_DIR="$scratch/cache" "$@"
}
revision=$(clean "$py" -IB "$here/verify.py" "$tool" --preflight)
mkdir "$dest" || die 'Could not reserve new environment'
clean "$py" -I -m venv --without-pip "$dest"
clean git clone --quiet --depth 1 --no-local --no-checkout "$src" "$dest/source"
clean git -C "$dest/source" checkout --quiet --detach "$revision"
cat > "$scratch/build.txt" <<'EOF'
setuptools==84.2.1
setuptools-scm==10.3.4
cython==3.3.2
numpy==2.4.6
packaging==26.4
vcs-versioning==2.6.0
EOF
case "$tool" in
    qlib) marker=SETUPTOOLS_SCM_PRETEND_VERSION_FOR_PYQLIB ;;
    rdagent) marker=SETUPTOOLS_SCM_PRETEND_VERSION_FOR_RDAGENT ;;
esac
clean "$marker=$version" "$uv" pip install --no-config --python "$dest/bin/python" --no-deps \
    --build-constraints "$scratch/build.txt" --default-index https://pypi.org/simple \
    "$dest/source" -r "$here/$tool-requirements.txt"
clean "$dest/bin/python" -IB "$here/verify.py" "$tool"
