#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
release_dir="${COMPOZA_ARTIFACTS_DIR:-.private/native-release}"
mkdir -p "$release_dir"
for platform in iOS Mac; do
 if [ "$platform" = iOS ]; then destination='generic/platform=iOS'; else destination='generic/platform=macOS'; fi
 xcodebuild -jobs 1 -project native/Kompoza.xcodeproj -scheme "Kompoza-$platform" -configuration Release -destination "$destination" -archivePath "$release_dir/Kompoza-$platform.xcarchive" -allowProvisioningUpdates archive
 done
