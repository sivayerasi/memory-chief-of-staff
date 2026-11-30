#!/usr/bin/env bash
# Shared helpers for deploy.sh and destroy.sh. Not run directly: it is sourced by them.
#   require_tools aws cdk ...   every tool must be installed
#   require_venv                the Python environment (.venv) must exist
#   aws_login_and_account       valid AWS login, and the account must be the project's account
#                               (sets ACCOUNT and IDENTITY; exports temporary credentials for this script only)
#   keep_awake                  sets AWAKE=(caffeinate -i) on macOS so a long deploy is not interrupted by sleep
#   report_duration <start>     prints "m s" elapsed since <start> (seconds since epoch)

PROFILE="${AWS_PROFILE_NAME:-infinitra-build}"
EXPECTED_ACCOUNT="705229834629"
REGION="us-east-1"
STACK="SivaCosChiefOfStaff"

fail() { echo "ERROR: $*" >&2; exit 1; }

require_tools() {
  local tool
  for tool in "$@"; do
    command -v "$tool" >/dev/null 2>&1 || fail "'$tool' is not installed."
  done
}

require_venv() {
  [[ -x .venv/bin/python ]] \
    || fail "Python environment missing. Run: python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt"
}

aws_login_and_account() {
  local creds
  creds="$(aws configure export-credentials --profile "$PROFILE" --format env 2>/dev/null)" \
    || fail "AWS login missing or expired. Run: aws sso login --profile $PROFILE"
  eval "$creds"   # temporary keys for this script only (also avoids a stale ~/.aws/credentials entry)
  export AWS_REGION="$REGION"
  ACCOUNT="$(aws sts get-caller-identity --query Account --output text 2>/dev/null)" \
    || fail "Could not read the AWS identity. Run: aws sso login --profile $PROFILE"
  [[ "$ACCOUNT" == "$EXPECTED_ACCOUNT" ]] \
    || fail "Credentials point to account $ACCOUNT but this project uses $EXPECTED_ACCOUNT. Nothing was changed."
  IDENTITY="$(aws sts get-caller-identity --query Arn --output text)"
}

keep_awake() {
  AWAKE=()
  command -v caffeinate >/dev/null 2>&1 && AWAKE=(caffeinate -i)
  return 0
}

report_duration() {
  local elapsed=$(( $(date +%s) - $1 ))
  printf '%dm %ds' $((elapsed / 60)) $((elapsed % 60))
}
