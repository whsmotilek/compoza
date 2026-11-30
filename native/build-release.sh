#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
mkdir -p .private/native-release
for platform in iOS Mac; do
 if [ "$platform" = iOS ]; then destination='generic/platform=iOS'; else destination='generic/platform=macOS'; fi
 xcodebuild -jobs 1 -project native/Kompoza.xcodeproj -scheme "Kompoza-$platform" -configuration Release -destination "$destination" -archivePath ".private/native-release/Kompoza-$platform.xcarchive" -allowProvisioningUpdates archive
 done
