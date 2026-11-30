#!/usr/bin/env bash
# Delete the whole stack, including ALL data (facts, tasks, chats, audit log). Asks you to type the stack name.
#
#   scripts/destroy.sh
#
# Checks the AWS login and account first, then verifies afterwards that nothing from this project is left.
# Not part of the stack, so NOT deleted: the verified SES email address, the CDK bootstrap, the image in ECR.
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR/.."

# shellcheck source=scripts/_common.sh
source "$SCRIPT_DIR/_common.sh"

for arg in "$@"; do
  case "$arg" in
    -h|--help) sed -n '2,7p' "$SCRIPT_DIR/destroy.sh" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "Unknown option: $arg (try --help)" >&2; exit 2 ;;
  esac
done

require_tools aws cdk
require_venv
aws_login_and_account
account="$ACCOUNT"
identity="$IDENTITY"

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
keep_awake
start=$(date +%s)

echo "--- cdk destroy (full log: $LOG)"
set +e
(cd infra && "${AWAKE[@]+"${AWAKE[@]}"}" cdk destroy "$STACK" --force) 2>&1 \
  | tee "$LOG" \
  | grep --line-buffered -E 'DELETE_COMPLETE|DELETE_FAILED|destroyed|ERROR|Error'
rc=${PIPESTATUS[0]}
set -e
[[ $rc -eq 0 ]] || fail "cdk destroy failed (exit $rc). See $LOG. Re-running this script is safe."

printf '\nDestroyed in %s.\n' "$(report_duration "$start")"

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
