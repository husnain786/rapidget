#!/bin/bash
# Build a signed APT repository from .deb files.
# Usage: tools/build_apt_repo.sh <out_dir> <deb>...
# Signs with the default secret key in $GNUPGHOME (or SIGNING_KEY, a key id).
set -euo pipefail
OUT="$1"; shift
DIR="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
FTPARCHIVE="${APT_FTPARCHIVE:-apt-ftparchive}"
APT_URL="${APT_URL:-https://husnain786.github.io/rapidget}"
KEYARG=()
[ -n "${SIGNING_KEY:-}" ] && KEYARG=(--local-user "$SIGNING_KEY")

rm -rf "$OUT"
mkdir -p "$OUT/pool/main" "$OUT/dists/stable/main/binary-amd64"
cp "$@" "$OUT/pool/main/"
cd "$OUT"

"$FTPARCHIVE" packages pool > dists/stable/main/binary-amd64/Packages
gzip -9kn dists/stable/main/binary-amd64/Packages
"$FTPARCHIVE" \
  -o APT::FTPArchive::Release::Origin=RapidGet \
  -o APT::FTPArchive::Release::Label=RapidGet \
  -o APT::FTPArchive::Release::Suite=stable \
  -o APT::FTPArchive::Release::Codename=stable \
  -o APT::FTPArchive::Release::Architectures=amd64 \
  -o APT::FTPArchive::Release::Components=main \
  -o APT::FTPArchive::Release::Description="RapidGet download manager" \
  release dists/stable > dists/stable/Release

gpg --batch --yes "${KEYARG[@]}" --clearsign -o dists/stable/InRelease dists/stable/Release
gpg --batch --yes "${KEYARG[@]}" --armor --detach-sign -o dists/stable/Release.gpg dists/stable/Release
cp "$DIR/data/rapidget-archive-keyring.gpg" .
touch .nojekyll

newest="$(find pool/main -name '*.deb' -printf '%f\n' | sort -V | tail -n1)"
version="$(dpkg-deb -f "pool/main/$newest" Version)"
sed -e "s|@DEB@|$newest|g" -e "s|@VERSION@|$version|g" -e "s|@APT_URL@|$APT_URL|g" \
  "$DIR/tools/apt-site/index.html" > index.html
