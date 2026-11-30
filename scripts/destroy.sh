#!/usr/bin/env bash
# Delete the whole stack, including ALL data (facts, tasks, chats, audit log). Asks you to type the stack name.
#
#   scripts/destroy.sh
#
# Checks the AWS login and account first, then verifies afterwards that nothing from this project is left.
# Not part of the stack, so NOT deleted: the verified SES email address, the CDK bootstrap, the image in ECR.
set -euo pipefail
cd "$(dirname "$0")/.."

PROFILE="${AWS_PROFILE_NAME:-infinitra-build}"
EXPECTED_ACCOUNT="705229834629"
REGION="us-east-1"
STACK="SivaCosChiefOfStaff"

for arg in "$@"; do
  case "$arg" in
    -h|--help) sed -n '2,7p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "Unknown option: $arg (try --help)" >&2; exit 2 ;;
  esac
done

fail() { echo "ERROR: $*" >&2; exit 1; }

for tool in aws cdk; do
  command -v "$tool" >/dev/null 2>&1 || fail "'$tool' is not installed."
done
[[ -x .venv/bin/python ]] || fail "Python environment missing. Run: python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt"

creds="$(aws configure export-credentials --profile "$PROFILE" --format env 2>/dev/null)" \
  || fail "AWS login missing or expired. Run: aws sso login --profile $PROFILE"
eval "$creds"
export AWS_REGION="$REGION"
account="$(aws sts get-caller-identity --query Account --output text 2>/dev/null)" \
  || fail "Could not read the AWS identity. Run: aws sso login --profile $PROFILE"
[[ "$account" == "$EXPECTED_ACCOUNT" ]] \
  || fail "Credentials point to account $account but this project lives in $EXPECTED_ACCOUNT. Nothing was deleted."
identity="$(aws sts get-caller-identity --query Arn --output text)"

if ! aws cloudformation describe-stacks --stack-name "$STACK" >/dev/null 2>&1; then
  echo "Stack $STACK does not exist in account $account. Nothing to destroy."
  exit 0
fi
tagged="$(aws resourcegroupstaggingapi get-resources --tag-filters Key=project,Values=siva-cos \
  --query 'length(ResourceTagMappingList)' --output text 2>/dev/null || echo '?')"

cat <<EOF

  DESTRUCTIVE: this deletes the stack and ALL its data
  Account : $account  (matches the project)
  Region  : $REGION
  Identity: $identity
  Stack   : $STACK  ($tagged resources tagged project=siva-cos)
  Deletes : facts (ChromaDB), tasks, episodes, chat history, audit log, website, alarms, dashboard
  Keeps   : verified SES email, CDK bootstrap, the container image in ECR, your code and git history
  Time    : about 20 minutes (AWS releases the Lambda network interfaces slowly)

EOF
read -r -p "To confirm, type the stack name ($STACK): " answer
[[ "$answer" == "$STACK" ]] || { echo "Cancelled. Nothing was deleted."; exit 0; }

mkdir -p test-output
LOG="test-output/destroy-$(date +%Y%m%d-%H%M%S).log"
export JSII_SILENCE_WARNING_UNTESTED_NODE_VERSION=1
awake=()
command -v caffeinate >/dev/null 2>&1 && awake=(caffeinate -i)
start=$(date +%s)

echo "--- cdk destroy (full log: $LOG)"
set +e
(cd infra && "${awake[@]+"${awake[@]}"}" cdk destroy "$STACK" --force) 2>&1 \
  | tee "$LOG" \
  | grep --line-buffered -E 'DELETE_COMPLETE|DELETE_FAILED|destroyed|ERROR|Error'
rc=${PIPESTATUS[0]}
set -e
[[ $rc -eq 0 ]] || fail "cdk destroy failed (exit $rc). See $LOG. Re-running this script is safe."

elapsed=$(( $(date +%s) - start ))
printf '\nDestroyed in %dm %ds.\n' $((elapsed / 60)) $((elapsed % 60))

# ---- verify nothing is left ---------------------------------------------------------------------
echo "--- verifying"
left="$(aws resourcegroupstaggingapi get-resources --tag-filters Key=project,Values=siva-cos \
  --query 'ResourceTagMappingList[].ResourceARN' --output text 2>/dev/null || true)"
if [[ -z "${left// /}" ]]; then
  echo "OK: no resources tagged project=siva-cos remain."
else
  echo "WARNING: these tagged resources still exist:"; echo "$left" | tr '\t' '\n' | sed 's/^/  /'
fi

status="$(aws secretsmanager describe-secret --secret-id siva-cos/chaos-token \
  --query 'DeletedDate' --output text 2>&1 || true)"
if [[ "$status" == *ResourceNotFoundException* ]]; then
  echo "OK: the chaos secret is gone, so its name is free for a redeploy."
else
  echo "NOTE: the chaos secret still exists or is pending deletion ($status). If a redeploy complains that"
  echo "      the name is in use, run: aws secretsmanager delete-secret --secret-id siva-cos/chaos-token --force-delete-without-recovery"
fi
