#!/bin/sh
set -e
path="/models/$MODEL_FILE"
if ! echo "$MODEL_SHA256  $path" | sha256sum -c - 2>/dev/null; then
    curl -fL --retry 3 -o "$path.part" "https://huggingface.co/$MODEL_REPO/resolve/$MODEL_REVISION/$MODEL_FILE"
    echo "$MODEL_SHA256  $path.part" | sha256sum -c -
    mv "$path.part" "$path"
fi
