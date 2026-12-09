#!/bin/bash
set -euo pipefail
umask 022
cd "$(dirname "$0")"
./build-join.sh
gcc -O3 -ffp-contract=off bench.c -pthread -lm -o bench
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
mkdir -p "$d"/{DEBIAN,usr/bin,usr/lib/pallascluster}
install -m644 app.py core.py render.py render_ui.py joint.py split_csg.py slicer.py slice_ui.py slice-local.mjs icon.svg "$d/usr/lib/pallascluster"
install -Dm644 examples/*.scad examples/*.3mf -t "$d/usr/lib/pallascluster/examples"
install bench mesh-join "$d/usr/lib/pallascluster"
printf '#!/bin/sh\nexec /usr/bin/python3 /usr/lib/pallascluster/app.py "$@"\n' > "$d/usr/bin/pallascluster"
sed 's|app.py|render.py|' "$d/usr/bin/pallascluster" > "$d/usr/bin/pallascluster-render"
sed 's|app.py|slicer.py|' "$d/usr/bin/pallascluster" > "$d/usr/bin/pallascluster-slice"
chmod 755 "$d/usr/bin/pallascluster-slice" "$d/usr/bin/pallascluster" "$d/usr/bin/pallascluster-render"
install -Dm644 pallascluster.desktop "$d/usr/share/applications/pallascluster.desktop"
install -Dm644 icon.svg "$d/usr/share/icons/hicolor/scalable/apps/pallascluster.svg"
install -Dm644 LICENSE "$d/usr/share/doc/pallascluster/copyright"
install -m644 "${PALLAS_BUILD:-$PWD/.build}/manifold3d-3.2.1/LICENSE" "$d/usr/share/doc/pallascluster/Manifold-LICENSE"
install -m644 "${PALLAS_BUILD:-$PWD/.build}/manifold3d-3.2.1/AUTHORS" "$d/usr/share/doc/pallascluster/Manifold-AUTHORS"
printf '\nmesh-join includes Manifold 3.2.1, Copyright The Manifold Authors, Apache-2.0. See Manifold-LICENSE and Manifold-AUTHORS.\n' >> "$d/usr/share/doc/pallascluster/copyright"
arch=$(dpkg --print-architecture)
cat > "$d/DEBIAN/control" <<META
Package: pallascluster
Version: 0.4.0
Architecture: $arch
Maintainer: PallasCat311 <PallasCat311@users.noreply.github.com>
Section: utils
Priority: optional
Depends: python3 (>= 3.9), python3-gi, python3-gi-cairo, gir1.2-gtk-3.0, adb, nodejs (>= 18), fontconfig, openscad (>= 2021.01), libc6 (>= 2.35), libgcc-s1, libstdc++6 (>= 13.2)
Description: Distribute OpenSCAD rendering and Bambu Studio slicing over USB
META
chmod 755 "$d"
dpkg-deb --root-owner-group -Zxz --build "$d" "pallascluster_0.4.0_${arch}.deb"
