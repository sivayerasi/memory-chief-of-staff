# Compliance & Data Landscape

**Date**: 2026-11-29 | **Author**: Siva Yerasi | **Status**: Complete

## Applicable Frameworks

None. Course demo (Infinitra Studio ADV08), with no real customers and no regulated industry.

**Compliance review:** not needed (non-regulated demo project). This is an engineering baseline, not a formal compliance assessment.

## Data Handled

| Data | Example | Sensitivity | Where |
|---|---|---|---|
| Long-term facts / preferences | "Ravi moved to Mumbai" | Low–medium (may include names) | ChromaDB (EFS or EC2 disk) |
| Episodes (action, outcome, success) | "Emailed Ravi Friday → no reply" | Low | DynamoDB |
| Open tasks | "Book hotel for Delhi trip" | Low | DynamoDB |
| Audit log | Query, memory type used, timestamps | Low | DynamoDB |
| Follow-up email address | Demo user's verified email | Medium (personal) | DynamoDB / SES |

Not handled: passwords, payment, health, government IDs. Real personal data: **no**, test data only.

## Known Exposure

- **No authentication** (spec requirement). Anyone with the URL who guesses a user id can read that user's facts and tasks. Accepted for the demo.
- Residency: AWS `us-east-1` only.

## Baseline Controls (engineering, not regulatory)

| ID | Control | How it's met | Evidence |
|---|---|---|---|
| CR-1 | Encryption at rest | DynamoDB default encryption; EFS `encrypted=True` / EBS encryption on EC2 | CDK code |
| CR-2 | No secrets in code or logs | Bedrock via Lambda IAM role, no API keys; logs exclude credentials | CDK IAM policy, code review |
| CR-3 | Least-privilege IAM | Each Lambda gets only the actions and resources it uses | CDK policy statements |
| CR-4 | User notice | UI banner: "Demo only — don't enter real personal or sensitive information" | `index.html` |
| CR-5 | No unsolicited email | SES sandbox, verified recipients only; follow-up frequency cap | SES config, cap test |
| CR-6 | Data disposal | All stores have `RemovalPolicy.DESTROY`; `cdk destroy` after grading | CDK code |
| CR-7 | Input validation | Lengths and required fields checked at the API boundary | Handler code, tests |

## Excluded

- GDPR, HIPAA, SOC2, PCI-DSS: no regulated data or customers.
- EU AI Act: demo not offered to the public.
- Physical and data-centre security: AWS responsibility.

## Open Questions

None.
