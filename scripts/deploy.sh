#!/usr/bin/env bash
# Deploy the whole stack with safety checks.
#
#   scripts/deploy.sh            checks, shows the target, asks "yes", deploys, prints the website link
#   scripts/deploy.sh --yes      same, without the question
#   scripts/deploy.sh --smoke    also run the 2 smoke tests against the new site (sends one chat message)
#   scripts/deploy.sh --skip-tests   skip the local tests that normally run first
#
# Checks: tools installed, Docker running, AWS login valid, account is the expected one, local tests pass.
# Retries up to 3 times if the 1.7 GB image upload times out. Keeps the Mac awake (caffeinate).
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR/.."

# shellcheck source=scripts/_common.sh
source "$SCRIPT_DIR/_common.sh"
MAX_ATTEMPTS=3
ASSUME_YES=0
SMOKE=0
SKIP_TESTS=0

for arg in "$@"; do
  case "$arg" in
    -y|--yes) ASSUME_YES=1 ;;
    --smoke) SMOKE=1 ;;
    --skip-tests) SKIP_TESTS=1 ;;
    -h|--help) sed -n '2,11p' "$SCRIPT_DIR/deploy.sh" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "Unknown option: $arg (try --help)" >&2; exit 2 ;;
  esac
done

# ---- 1. tools and local tests ---------------------------------------------------------------
require_tools aws cdk docker
require_venv
docker info >/dev/null 2>&1 || fail "Docker is not running. Open Docker Desktop, wait until it says 'running', then try again."
if [[ "$SKIP_TESTS" -ne 1 ]]; then
  echo "--- running the unit tests first (use --skip-tests to skip)"
  .venv/bin/python -m pytest -q || fail "Unit tests failed. Nothing was deployed."
fi

# ---- 2. AWS login and account ------------------------------------------------------------------
aws_login_and_account
account="$ACCOUNT"
identity="$IDENTITY"

# ---- 3. confirm --------------------------------------------------------------------------------
if aws cloudformation describe-stacks --stack-name "$STACK" >/dev/null 2>&1; then
  mode="UPDATE the existing stack (nothing is deleted)"
else
  mode="CREATE a new stack from scratch (about 20-35 min: the 1.7 GB memory image uploads, CloudFront takes ~10 min)"
fi
cat <<EOF

  Live deployment
  Account : $account  (matches the project)
  Region  : $REGION
  Identity: $identity
  Stack   : $STACK
  Action  : $mode

EOF
if [[ "$ASSUME_YES" -ne 1 ]]; then
  read -r -p "Type 'yes' to deploy: " answer
  [[ "$answer" == "yes" ]] || { echo "Cancelled. Nothing was changed."; exit 0; }
fi

# ---- 4. deploy (with retries for image-upload timeouts) -----------------------------------------
mkdir -p test-output
LOG="test-output/deploy-$(date +%Y%m%d-%H%M%S).log"
export JSII_SILENCE_WARNING_UNTESTED_NODE_VERSION=1
keep_awake
start=$(date +%s)

attempt=1
while true; do
  echo "--- cdk deploy, attempt $attempt of $MAX_ATTEMPTS (full log: $LOG)"
  set +e
  (cd infra && "${AWAKE[@]+"${AWAKE[@]}"}" cdk deploy "$STACK" --require-approval never \
      --outputs-file ../test-output/outputs.json) 2>&1 \
    | tee "$LOG" \
    | grep --line-buffered -v -E 'Waiting|Preparing|Layer already exists|^[[:space:]]*$|ipv4IgnoreEgressRule|allowAllOutbound|Acknowledge with'
  rc=${PIPESTATUS[0]}
  set -e
  [[ $rc -eq 0 ]] && break
  if grep -q 'Failed to publish asset' "$LOG" && [[ $attempt -lt $MAX_ATTEMPTS ]]; then
    echo "Image upload failed (usually a network timeout). Retrying; layers already uploaded are skipped."
    attempt=$((attempt + 1))
    continue
  fi
  fail "cdk deploy failed (exit $rc). See $LOG"
done

# ---- 5. result ---------------------------------------------------------------------------------
url="$(aws cloudformation describe-stacks --stack-name "$STACK" \
  --query "Stacks[0].Outputs[?OutputKey=='AppUrl'].OutputValue" --output text)"
printf '\nDeployed in %s.\nWebsite: %s\n' "$(report_duration "$start")" "$url"
echo "If this is a NEW stack: the alarm emails need a fresh confirmation. Click the AWS link sent to the alarm address."

if [[ "$SMOKE" -eq 1 ]]; then
  echo "--- smoke tests"
  CHIEF_URL="$url" .venv/bin/pytest tests/integration/test_smoke.py -q
fi
