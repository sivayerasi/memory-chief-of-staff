#!/usr/bin/env bash
# Replace the chaos token with a new random value. Any token that leaked into logs stops working.
# Run after every chaos test (scripts/run_gate2.sh does this automatically).
set -euo pipefail

PROFILE="${AWS_PROFILE_NAME:-infinitra-build}"
EXPECTED_ACCOUNT="705229834629"
SECRET_ID="siva-cos/chaos-token"

eval "$(aws configure export-credentials --profile "$PROFILE" --format env)"
export AWS_REGION=us-east-1
account="$(aws sts get-caller-identity --query Account --output text)"
if [[ "$account" != "$EXPECTED_ACCOUNT" ]]; then
  echo "STOP: credentials point to $account, expected $EXPECTED_ACCOUNT" >&2
  exit 1
fi

new_value="$(aws secretsmanager get-random-password --password-length 40 --exclude-punctuation \
  --query RandomPassword --output text)"
aws secretsmanager put-secret-value --secret-id "$SECRET_ID" --secret-string "$new_value" \
  --query VersionId --output text >/dev/null
echo "chaos token rotated (new value not printed)"
