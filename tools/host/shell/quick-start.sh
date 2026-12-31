#!/bin/sh
# Run the trusted server and AI CLIs on the host, Linux code inside Docker.
set -eu
model=${1-none}
case "$#:$model" in
    0:none|1:codex|1:claude) ;;
    1:muse.ai) model=muse-cloud ;;
    *) echo "usage: sh $0 [codex|claude|muse.ai]" >&2; exit 2 ;;
esac
cd "$(dirname "$0")/../../.."
if ! command -v node >/dev/null || ! node -e 'process.exit(Number(process.versions.node.split(".")[0]) >= 22 ? 0 : 1)'; then
    echo 'Install Node.js 22 or later.' >&2
    exit 1
fi
if ! command -v docker >/dev/null || ! docker info >/dev/null; then
    echo 'Start Docker Engine or Docker Desktop with Linux containers and check docker info.' >&2
    exit 1
fi
if [ "$model" = none ]; then
    echo "AI off. To enable chat, append codex, claude or muse.ai to sh $0."
else
    echo 'AI変換 sends drafts as you type. Select IME before typing to keep drafts local.'
    if [ "$model" != muse-cloud ] && ! command -v "$model" >/dev/null; then
        echo "$model CLI not found. Local commands such as /panel still work." >&2
    fi
fi

base=tools/host/shell
lab=$(mktemp -d /tmp/xangios.XXXXXXXX)
# macOS aliases /tmp to /private/tmp. Node compares the real entry path.
lab=$(cd "$lab" && pwd -P)
echo "Workspace: $lab"
# Only send the Dockerfile, never the checkout, to the image builder.
if ! docker image inspect node:22-slim >/dev/null 2>&1; then
    docker pull node:22-slim
fi
image=$(docker image inspect node:22-slim --format '{{.Id}}')
docker build --load --iidfile "$lab/builder" - < "$base/Dockerfile"
docker run --rm --network=none --user "$(id -u):$(id -g)" \
    --mount "type=bind,src=$(pwd -P),dst=/src,readonly" \
    --mount "type=bind,src=$lab,dst=/out" --workdir /src \
    "$(cat "$lab/builder")" sh -eu -c '
        sh tools/host/shell/build.sh /out --samples
        mkdir /out/rom
        python3 -B -m tools.xang.lexicon /out/rom/words.rom --terms tools/host/shell/terms.tsv > /out/rom/words.sha256
        python3 -B -m tools.host.external.font /out/rom/font.rom
        chmod -R a+rX /out/rom
    '

export XOS_DEVICE="$lab/device" XOS_ROM="$lab/rom" XOS_IMAGE_NODE=1
exec node "$lab/tree/$base/server/main.mjs" --image "$image" --versions "$lab/versions" --model "$model"
