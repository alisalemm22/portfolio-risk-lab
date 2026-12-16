#!/usr/bin/env bash
# Scan the loaded Compose images without giving the scanner a Docker socket.
set -euo pipefail

if [[ $# -ne 1 ]]; then
  printf 'Usage: bash scripts/scan_images.sh REPORT_DIRECTORY\n' >&2
  exit 2
fi

trivy='ghcr.io/aquasecurity/trivy:0.77.0@sha256:6c905f47039ccead7e05e9c452b9a880e02d5a410d7eb6b70fa71fd9f7f54a36'
mkdir -p "$1"
reports=$(cd "$1" && pwd)
scratch=$(mktemp -d)
cache_volume=
cleanup() {
  if [[ -n "$cache_volume" ]]; then
    docker volume rm "$cache_volume" > /dev/null
  fi
  rm -rf "$scratch"
}
trap cleanup EXIT
cache_volume=$(docker volume create "portfolio-trivy-$(basename "$scratch")")

scanner=(docker run --rm --read-only --cap-drop ALL --security-opt no-new-privileges
  --tmpfs /tmp:rw,nosuid,nodev,noexec --mount "type=volume,source=$cache_volume,target=/cache")
if [[ -r /etc/ssl/certs/ca-certificates.crt ]]; then
  # Reuse the host's trusted CA bundle for registries behind an enterprise proxy.
  scanner+=(--mount type=bind,source=/etc/ssl/certs/ca-certificates.crt,target=/scan-ca.pem,readonly
    -e SSL_CERT_FILE=/scan-ca.pem)
fi

status=0
for service in api dashboard; do
  docker image save --output "$scratch/image.tar" "portfolio-risk-lab-$service:local"
  chmod 0444 "$scratch/image.tar"
  scan="$reports/$service.json"
  "${scanner[@]}" --mount "type=bind,source=$scratch/image.tar,target=/image.tar,readonly" \
    "$trivy" image --no-progress --timeout 5m --cache-dir /cache \
    --db-repository ghcr.io/aquasecurity/trivy-db:2 --input /image.tar \
    --scanners vuln --list-all-pkgs --format json > "$scan"
  rm "$scratch/image.tar"
  printf '\n%s vulnerability totals\n' "$service"
  if ! python3 scripts/image_scan_summary.py "$scan"; then
    printf '%s did not pass the release scan policy. Review %s.\n' "$service" "$scan" >&2
    status=1
  fi
done
exit "$status"
