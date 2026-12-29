#!/usr/bin/env bash
set -euo pipefail
TS=$(date -u +%Y%m%dT%H%M%SZ)
project-doctor > ".workstate/logs/${TS}-doctor.log"
echo "Saved evidence to .workstate/logs/${TS}-doctor.log"
