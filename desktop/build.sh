#!/bin/bash
set -euo pipefail

cd -- "$(dirname -- "$0")/.."
if [[ ! -f workagent/static/index.html ]]; then
    printf '%s\n' '缺少工作台前端构建产物，请先运行 npm --prefix web run build。' >&2
    exit 1
fi

mkdir -p dist
stage="$(mktemp -d "$PWD/dist/.desktop.XXXXXX")"
trap 'rm -rf "$stage"' EXIT
bundle="$stage/WorkAgent.app"
contents="$bundle/Contents"
mkdir -p "$contents/MacOS" "$contents/Resources"

/usr/bin/xcrun swiftc -O -target "$(uname -m)-apple-macosx13.0" \
    -module-cache-path "$stage/swift-cache" desktop/main.swift -o "$contents/MacOS/WorkAgent"
cp desktop/Info.plist "$contents/Info.plist"
rsync -r --exclude='__pycache__' --exclude='.DS_Store' workagent examples "$contents/Resources/"
/usr/bin/codesign --force --sign - "$bundle"
# Publish only after the bundle is complete and verified.
/usr/bin/codesign --verify --strict "$bundle"
if [[ -d dist/WorkAgent.app ]]; then
    mv dist/WorkAgent.app "$stage/previous.app"
fi
if ! mv "$bundle" dist/WorkAgent.app; then
    if [[ -d "$stage/previous.app" ]]; then
        mv "$stage/previous.app" dist/WorkAgent.app
    fi
    exit 1
fi
printf '%s\n' "$PWD/dist/WorkAgent.app"
