#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CACHE="$ROOT/.cache"
mkdir -p "$CACHE/run" "$CACHE/mc" "$CACHE/fapi"

JAVA_BIN="${JAVA_HOME:-/usr/lib/jvm/java-25-openjdk}/bin"
if [ ! -x "$JAVA_BIN/java" ]; then
  JAVA_BIN="$(dirname "$(command -v java)")"
fi
echo "[setup] Using Java: $($JAVA_BIN/java -version 2>&1 | head -1)"

if [ ! -f "$CACHE/server.jar" ]; then
  echo "[setup] Downloading Minecraft 26.4 server.jar..."
  URL=$(curl -sSf https://piston-meta.mojang.com/mc/game/version_manifest_v2.json | python3 -c '
import json, sys, urllib.request
m = json.load(sys.stdin)
v = next(x for x in m["versions"] if x["id"] == "26.4")
d = json.loads(urllib.request.urlopen(v["url"]).read())
print(d["downloads"]["server"]["url"])
')
  curl -sSfL -o "$CACHE/server.jar" "$URL"
fi

if [ ! -f "$CACHE/server-26.4.jar" ]; then
  echo "[setup] Extracting inner server-26.4.jar..."
  (cd "$CACHE/mc" && unzip -o -q ../server.jar META-INF/versions/26.4/server-26.4.jar && cp META-INF/versions/26.4/server-26.4.jar ../server-26.4.jar)
fi

if [ ! -f "$CACHE/fabric-server-launch.jar" ]; then
  echo "[setup] Downloading Fabric Server Launcher (MC 26.4, Loader 0.20.1)..."
  curl -sSfL -o "$CACHE/fabric-server-launch.jar" \
    "https://meta.fabricmc.net/v2/versions/loader/26.4/0.20.1/1.0.3/server/jar"
fi

if [ ! -f "$CACHE/fabric-api.jar" ]; then
  echo "[setup] Downloading Fabric API (0.169.4+26.4)..."
  curl -sSfL -o "$CACHE/fabric-api.jar" \
    "https://maven.fabricmc.net/net/fabricmc/fabric-api/fabric-api/0.169.4%2B26.4/fabric-api-0.169.4%2B26.4.jar"
  (cd "$CACHE/fapi" && unzip -o -q ../fabric-api.jar 'META-INF/jars/*')
fi

if [ ! -d "$CACHE/run/libraries" ]; then
  echo "[setup] Bootstrapping Fabric server libraries..."
  cp "$CACHE/server.jar" "$CACHE/run/server.jar"
  cp "$CACHE/fabric-server-launch.jar" "$CACHE/run/fabric-server-launch.jar"
  echo "eula=true" > "$CACHE/run/eula.txt"
  (cd "$CACHE/run" && (echo stop | timeout 180 "$JAVA_BIN/java" -Xmx2G -jar fabric-server-launch.jar nogui || true))
fi

echo "[setup] Building wrjudge-1.0.0.jar..."
bash "$ROOT/judge-mod/build.sh"
echo "[setup] Ready! Run: python3 tools/rr.py list"
