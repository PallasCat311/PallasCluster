#!/bin/bash
set -euo pipefail
umask 022
cd "$(dirname "$0")"
gcc -O3 -ffp-contract=off bench.c -pthread -lm -o bench
d=$(mktemp -d)
trap 'rm -rf "$d"' EXIT
mkdir -p "$d"/{DEBIAN,usr/bin,usr/lib/pallascluster}
install -m644 app.py core.py render.py render_ui.py icon.svg "$d/usr/lib/pallascluster"
install -Dm644 examples/*.scad -t "$d/usr/lib/pallascluster/examples"
install bench "$d/usr/lib/pallascluster"
printf '#!/bin/sh\nexec /usr/bin/python3 /usr/lib/pallascluster/app.py "$@"\n' > "$d/usr/bin/pallascluster"
sed 's|app.py|render.py|' "$d/usr/bin/pallascluster" > "$d/usr/bin/pallascluster-render"
chmod 755 "$d/usr/bin/pallascluster" "$d/usr/bin/pallascluster-render"
install -Dm644 pallascluster.desktop "$d/usr/share/applications/pallascluster.desktop"
install -Dm644 icon.svg "$d/usr/share/icons/hicolor/scalable/apps/pallascluster.svg"
install -Dm644 LICENSE "$d/usr/share/doc/pallascluster/copyright"
arch=$(dpkg --print-architecture)
cat > "$d/DEBIAN/control" <<META
Package: pallascluster
Version: 0.2.0
Architecture: $arch
Maintainer: PallasCat311 <PallasCat311@users.noreply.github.com>
Section: utils
Priority: optional
Depends: python3 (>= 3.9), python3-gi, python3-gi-cairo, gir1.2-gtk-3.0, adb, fontconfig, libc6 (>= 2.34)
Description: Render OpenSCAD on Android and compare performance over USB
META
chmod 755 "$d"
dpkg-deb --root-owner-group -Zxz --build "$d" "pallascluster_0.2.0_${arch}.deb"
