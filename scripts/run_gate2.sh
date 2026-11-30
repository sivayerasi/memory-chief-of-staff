#!/usr/bin/env bash
# Run the Gate 2 evidence tests against the deployed stack and save transcripts to docs/evidence/.
# Usage: scripts/run_gate2.sh            (3 repeats per scenario)
#        GATE2_REPEATS=1 scripts/run_gate2.sh
set -euo pipefail
cd "$(dirname "$0")/.."

PROFILE="${AWS_PROFILE_NAME:-infinitra-build}"
EXPECTED_ACCOUNT="705229834629"

eval "$(aws configure export-credentials --profile "$PROFILE" --format env)"
export AWS_REGION=us-east-1
account="$(aws sts get-caller-identity --query Account --output text)"
if [[ "$account" != "$EXPECTED_ACCOUNT" ]]; then
  echo "STOP: credentials point to $account, expected $EXPECTED_ACCOUNT" >&2
  exit 1
fi

CHIEF_URL="$(aws cloudformation describe-stacks --stack-name SivaCosChiefOfStaff \
  --query "Stacks[0].Outputs[?OutputKey=='AppUrl'].OutputValue" --output text)"
SWEEP_FUNCTION="$(aws cloudformation describe-stacks --stack-name SivaCosChiefOfStaff \
  --query "Stacks[0].Outputs[?OutputKey=='SweepFunctionName'].OutputValue" --output text)"
export CHIEF_URL SWEEP_FUNCTION
echo "Testing $CHIEF_URL (account $account)"

# shellcheck disable=SC2086 # word-splitting of the test list is intended
set +e
.venv/bin/pytest ${GATE2_TESTS:-tests/integration/test_gate2_conflict.py tests/integration/test_gate2_followup_cap.py} \
  -v -s -rs "$@"
status=$?
set -e

# Chaos tests send the token inside requests, which Step Functions records in its logs. Rotate it so
# any logged value is dead.
if [[ "${GATE2_TESTS:-}" == *chaos* ]]; then
  scripts/rotate_chaos_token.sh
fi
exit $status
