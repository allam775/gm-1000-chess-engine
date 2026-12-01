#!/usr/bin/env bash
set -euo pipefail
mkdir -p world-engine build/world-src
dest="$PWD/world-engine"
case "$1" in
stockfish)
 cp build/frozen/upstream-pgo "$dest/engine"
 echo 'Stockfish 19 pinned upstream PGO from prior lab' > "$dest/version.txt"
 ;;
reckless)
 curl -fL --retry 3 https://github.com/codedeliveryservice/Reckless/releases/download/v0.9.0/reckless-linux-avx2 -o "$dest/engine"
 echo '09ba1634faaffec55d237a7efecfb27d5152f6f1400f24dd63af9bde00a054f6  '"$dest/engine" | sha256sum -c
 echo 'Reckless v0.9.0 AVX2 official release' > "$dest/version.txt"
 ;;
plenty)
 curl -fL --retry 3 https://github.com/Yoshie2000/PlentyChess/releases/download/b-v8.0.0/PlentyChess-8.0.0-linux-avx2 -o "$dest/engine"
 echo 'bd3e811ee696cb602d716c48601b3298dd1944624d71ed6f1e1db86c0f0980ee  '"$dest/engine" | sha256sum -c
 echo 'PlentyChess b-v8.0.0 AVX2 official release' > "$dest/version.txt"
 ;;
obsidian)
 git clone --depth 1 --branch v16.0 --recursive https://github.com/gab8192/Obsidian.git build/world-src/obsidian
 git -C build/world-src/obsidian rev-parse HEAD > "$dest/version.txt"
 make -C build/world-src/obsidian -j2 build=avx2
 cp build/world-src/obsidian/Obsidian "$dest/engine"
 sha256sum build/world-src/obsidian/net87perm.bin >> "$dest/version.txt"
 ;;
berserk)
 git clone --depth 1 --branch 14 --recursive https://github.com/jhonnold/berserk.git build/world-src/berserk
 git -C build/world-src/berserk rev-parse HEAD > "$dest/version.txt"
 curl -fL --retry 3 https://github.com/jhonnold/berserk/releases/download/14/berserk-9b84c340af7e.nn -o build/world-src/berserk/src/berserk-9b84c340af7e.nn
 echo '9b84c340af7e45f6e07f0046235ccb327f4ae0840c8ee2c4b97b99121e5c5084  build/world-src/berserk/src/berserk-9b84c340af7e.nn' | sha256sum -c
 make -C build/world-src/berserk/src pgo CC=gcc ARCH=avx2
 cp build/world-src/berserk/src/berserk "$dest/engine"
 ;;
lc0)
 sudo apt-get update -qq
 sudo apt-get install -y libopenblas-dev ninja-build zlib1g-dev
 python -m pip install meson
 git clone --depth 1 --branch v0.32.1 --recursive https://github.com/LeelaChessZero/lc0.git build/world-src/lc0
 git -C build/world-src/lc0 rev-parse HEAD > "$dest/version.txt"
 (cd build/world-src/lc0 && ./build.sh -Dgtest=false -Dplain_cuda=false -Dcudnn=false -Donnx=false -Dispc=false -Dnative_arch=false -Dopenblas=true -Ddefault_backend=blas)
 cp build/world-src/lc0/build/release/lc0 "$dest/engine"
 curl -fL --retry 3 https://storage.lczero.org/files/networks-contrib/t1-256x10-distilled-swa-2432500.pb.gz -o "$dest/weights.pb.gz"
 sha256sum "$dest/weights.pb.gz" >> "$dest/version.txt"
 ;;
*) exit 2 ;;
esac
chmod +x "$dest/engine"
sha256sum "$dest/engine" >> "$dest/version.txt"
cat "$dest/version.txt"
