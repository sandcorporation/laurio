#!/bin/bash
# GitHub 호스팅 실행기의 docker 를 시험 잡에 맞춘다(#1615). docker 를 쓰는 잡이 받기·굽기 전에 부른다. 실행기 밖에서는 아무것도 하지 않는다.
#
# 1. Docker Hub 이미지는 거울(mirror.gcr.io)에서 먼저 받는다 — 거울에 없거나 거울이 안 되면 docker 가 Docker Hub 로 간다.
#    기본 `docker` 드라이버의 굽기(base 이미지)에도 같은 설정이 쓰인다. `registry-mirrors` 는 reload 로 읽힌다(재시작 없음).
# 2. buildx 컨테이너 빌더(moby/buildkit 이미지)를 만들지 않는다. 층 캐시(`type=local` 읽기·쓰기)는 docker 의 containerd
#    이미지 저장소가 있으면 기본 `docker` 드라이버가 한다 — 실행기 이미지가 바뀌어 없어지면 여기서 멈춘다.
#    층 캐시를 안 쓰는 잡은 `--no-layer-cache` 로 이 확인을 뺀다(ubuntu-24.04-arm 의 docker 는 containerd 저장소가 아니다).
# 3. 기본 증명(provenance)을 끈다 — containerd 저장소에서는 구운 이미지에 증명이 붙어 올리는 것이 index 가 된다.
set -euo pipefail
[ "${GITHUB_ACTIONS:-}" = true ] || { echo "GitHub 실행기가 아니다 — docker 설정을 건드리지 않는다"; exit 0; }

mirror=https://mirror.gcr.io
conf=/etc/docker/daemon.json
current=$(sudo cat "$conf" 2>/dev/null || true)
[ -n "$current" ] || current='{}'
jq --arg m "$mirror" '."registry-mirrors" = ((."registry-mirrors" // []) + [$m] | unique)' <<<"$current" | sudo tee "$conf" >/dev/null
sudo systemctl reload docker
# reload 는 신호만 보내고 돌아온다 — 설정이 읽힌 것을 보고 넘어간다
for _ in $(seq 1 50); do
  mirrors=$(docker info --format '{{json .RegistryConfig.Mirrors}}')
  [[ "$mirrors" == *mirror.gcr.io* ]] && break
  sleep 0.2
done
[[ "$mirrors" == *mirror.gcr.io* ]] || { echo "::error::docker 가 거울 설정을 읽지 못했다: $mirrors"; exit 1; }
echo "Docker Hub 거울: $mirrors"

store=$(docker info --format '{{json .DriverStatus}}')
[ "${1:-}" = --no-layer-cache ] || [[ "$store" == *io.containerd.snapshotter* ]] || {
  echo "::error::docker 가 containerd 이미지 저장소가 아니다 — 기본 드라이버가 층 캐시(type=local)를 못 쓴다: $store"
  exit 1
}
if [ -n "${GITHUB_ENV:-}" ]; then echo "BUILDX_NO_DEFAULT_ATTESTATIONS=1" >>"$GITHUB_ENV"; fi
