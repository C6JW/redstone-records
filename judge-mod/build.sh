#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
CACHE="$ROOT/.cache"
JAVA_BIN="${JAVA_HOME:-/usr/lib/jvm/java-25-openjdk}/bin"
if [ ! -x "$JAVA_BIN/javac" ]; then
  JAVA_BIN="$(dirname "$(command -v javac)")"
fi

CP="$CACHE/server-26.4.jar"
for j in "$CACHE"/fapi/META-INF/jars/*.jar; do CP="$CP:$j"; done
for j in $(find "$CACHE/run/libraries" -name "*.jar"); do CP="$CP:$j"; done

BUILD="$ROOT/judge-mod/build"
rm -rf "$BUILD"
mkdir -p "$BUILD/classes"

"$JAVA_BIN/javac" -cp "$CP" -d "$BUILD/classes" "$ROOT/judge-mod/src/main/java/wrjudge/WrJudgeMod.java"
cp -r "$ROOT/judge-mod/src/main/resources/"* "$BUILD/classes/"

mkdir -p "$CACHE/run/mods"
"$JAVA_BIN/jar" cf "$CACHE/run/mods/wrjudge-1.0.0.jar" -C "$BUILD/classes" .
cp "$CACHE/fabric-api.jar" "$CACHE/run/mods/fabric-api.jar"
echo "Built $CACHE/run/mods/wrjudge-1.0.0.jar"
