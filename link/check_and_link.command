#!/bin/bash
# Checks every file against MANIFEST.sha256, then writes __NAME___LOCAL.xml with the paths of this folder.
cd "$(dirname "$0")" || exit 1
PKG=$(pwd -P); echo "Checking $PKG"
sum() { if command -v shasum >/dev/null; then shasum -a 256 < "$1"; else sha256sum < "$1"; fi | cut -c1-64; }
bad=0 n=0
while IFS= read -r line; do
  hash=${line:0:64} file=${line:66} n=$((n + 1))
  if [ ! -f "$file" ]; then echo "  missing  $file"; bad=$((bad + 1))
  elif [ "$(sum "$file")" != "$hash" ]; then echo "  damaged  $file"; bad=$((bad + 1)); fi
done < MANIFEST.sha256
if [ $bad -gt 0 ]; then echo "$bad of $n files are missing or damaged. Copy the package again."; exit 1; fi
echo "All $n files are here and in one piece."
NEW="file://localhost$(printf '%s' "$PKG/" | perl -pe 's/([^A-Za-z0-9\/._~-])/sprintf("%%%02X",ord($1))/ge')"
OLD='__OLDROOT__' NEW="$NEW" perl -pe 's/\Q$ENV{OLD}\E/$ENV{NEW}/g' '__NAME__.xml' > '__NAME___LOCAL.xml'
echo "Now in Premiere: File > Import > __NAME___LOCAL.xml"
