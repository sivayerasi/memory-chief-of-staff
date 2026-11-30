#!/usr/bin/env bash
# Deploy the whole stack with safety checks.
#
#   scripts/deploy.sh            checks, shows the target, asks "yes", deploys, prints the website link
#   scripts/deploy.sh --yes      same, without the question
#   scripts/deploy.sh --smoke    also run the 2 smoke tests against the new site (sends one chat message)
#
# Checks: tools installed, Docker running, AWS login valid, account is the expected one.
# Retries up to 3 times if the 1.7 GB image upload times out. Keeps the Mac awake (caffeinate).
set -euo pipefail
cd "$(dirname "$0")/.."

PROFILE="${AWS_PROFILE_NAME:-infinitra-build}"
EXPECTED_ACCOUNT="705229834629"
REGION="us-east-1"
STACK="SivaCosChiefOfStaff"
MAX_ATTEMPTS=3
ASSUME_YES=0
SMOKE=0

for arg in "$@"; do
  case "$arg" in
    -y|--yes) ASSUME_YES=1 ;;
    --smoke) SMOKE=1 ;;
    -h|--help) sed -n '2,9p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "Unknown option: $arg (try --help)" >&2; exit 2 ;;
  esac
done

fail() { echo "ERROR: $*" >&2; exit 1; }

# ---- 1. tools -------------------------------------------------------------------------------
for tool in aws cdk docker; do
  command -v "$tool" >/dev/null 2>&1 || fail "'$tool' is not installed."
done
[[ -x .venv/bin/python ]] || fail "Python environment missing. Run: python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt"
docker info >/dev/null 2>&1 || fail "Docker is not running. Open Docker Desktop, wait until it says 'running', then try again."

# ---- 2. AWS login and account ------------------------------------------------------------------
creds="$(aws configure export-credentials --profile "$PROFILE" --format env 2>/dev/null)" \
  || fail "AWS login missing or expired. Run: aws sso login --profile $PROFILE"
eval "$creds"   # temporary keys for this script only (also avoids a stale ~/.aws/credentials entry)
export AWS_REGION="$REGION"
account="$(aws sts get-caller-identity --query Account --output text 2>/dev/null)" \
  || fail "Could not read the AWS identity. Run: aws sso login --profile $PROFILE"
[[ "$account" == "$EXPECTED_ACCOUNT" ]] \
  || fail "Credentials point to account $account but this project deploys to $EXPECTED_ACCOUNT. Nothing was changed."
identity="$(aws sts get-caller-identity --query Arn --output text)"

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
awake=()
command -v caffeinate >/dev/null 2>&1 && awake=(caffeinate -i)
start=$(date +%s)

attempt=1
while true; do
  echo "--- cdk deploy, attempt $attempt of $MAX_ATTEMPTS (full log: $LOG)"
  set +e
  (cd infra && "${awake[@]+"${awake[@]}"}" cdk deploy "$STACK" --require-approval never \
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
elapsed=$(( $(date +%s) - start ))
url="$(aws cloudformation describe-stacks --stack-name "$STACK" \
  --query "Stacks[0].Outputs[?OutputKey=='AppUrl'].OutputValue" --output text)"
printf '\nDeployed in %dm %ds.\nWebsite: %s\n' $((elapsed / 60)) $((elapsed % 60)) "$url"
echo "If this is a NEW stack: the alarm emails need a fresh confirmation. Click the AWS link sent to the alarm address."

if [[ "$SMOKE" -eq 1 ]]; then
  echo "--- smoke tests"
  CHIEF_URL="$url" .venv/bin/pytest tests/integration/test_smoke.py -q
fi
