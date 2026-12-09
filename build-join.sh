#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
dir=${PALLAS_BUILD:-"$PWD/.build"}
mkdir -p "$dir"
archive="$dir/manifold.tar.gz"
if [ ! -f "$archive" ]; then
  curl -fLsS https://files.pythonhosted.org/packages/0e/08/ec95dfe566d314e19940de27c50f7a885df9639989b50314c1f5555b10b3/manifold3d-3.2.1.tar.gz -o "$archive"
fi
echo "d2e6b90a9a95e1649d29ca85057dee39d60564c25a045a092c0e05f1b1fdd8b4  $archive" | sha256sum -c -
tar xzf "$archive" -C "$dir"
src="$dir/manifold3d-3.2.1"
cmake -S "$src" -B "$dir/lib" -DCMAKE_BUILD_TYPE=Release -DBUILD_SHARED_LIBS=OFF -DMANIFOLD_TEST=OFF -DMANIFOLD_CROSS_SECTION=OFF -DMANIFOLD_STRICT=OFF
cmake --build "$dir/lib" --target manifold -j "${JOBS:-2}"
g++ -std=c++17 -O2 -I"$src/include" join.cpp "$dir/lib/src/libmanifold.a" -pthread -o mesh-join
strip mesh-join
