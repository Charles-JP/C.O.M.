# Redeploy notes

| Item | Value |
|---|---|
| Stack name | `my-partyrock-app-app` |
| Region | `ap-southeast-5` (Malaysia) |
| AWS profile | `sandbox` (SSO) |
| Account used for the first deploy | `656628132980` |
| Model | `global.anthropic.claude-haiku-4-5-20251001-v1:0` |
| Deployed | 2026-12-05 |

**To redeploy in a new sandbox, paste Prompt 2 again.** A new sandbox has a new Account ID, so the assistant will ask for it and update the `sandbox` profile. The stack, bucket, API address and API key are all new in each sandbox.

## Commands that were run

The API key value is never written here. Run these from the project folder.

```powershell
# 0. Tools
aws --version
sam --version

# 1. Sign-in (profile "sandbox" is in ~/.aws/config, SSO session "sandbox")
aws sso login --profile sandbox
aws sts get-caller-identity --profile sandbox

# 2. Model check (Claude Haiku 4.5, 20 tokens, message "hi")
aws bedrock-runtime converse --profile sandbox --region ap-southeast-5 `
  --model-id global.anthropic.claude-haiku-4-5-20251001-v1:0 `
  --messages file://msgs.json --inference-config file://inf.json
#   msgs.json: [{"role":"user","content":[{"text":"hi"}]}]
#   inf.json : {"maxTokens":20}

# 3. Validate and deploy (no "sam build": the functions have no extra packages)
sam validate --lint --template infra/template.yaml --region ap-southeast-5 --profile sandbox
sam deploy --template-file infra/template.yaml --stack-name my-partyrock-app-app `
  --resolve-s3 --capabilities CAPABILITY_IAM --region ap-southeast-5 --profile sandbox `
  --no-confirm-changeset --no-fail-on-empty-changeset

# 4. Website
#    frontend/config.js is written with the ApiUrl output and the key from this call.
aws apigateway get-api-key --api-key <ApiKeyId> --include-value --query value --output text `
  --region ap-southeast-5 --profile sandbox
aws s3 sync frontend/ s3://<FrontendBucketName>/ --delete --cache-control no-cache `
  --region ap-southeast-5 --profile sandbox
aws cloudfront create-invalidation --distribution-id <DistributionId> --paths "/*" --profile sandbox
```

## Stack outputs from the first deploy

| Output | Value |
|---|---|
| FrontendUrl | https://d1pnjqg4lgxyrt.cloudfront.net |
| ApiUrl | https://os4pil9gpi.execute-api.ap-southeast-5.amazonaws.com/prod |
| ApiKeyId | 2gee5w84d6 |
| FrontendBucketName | my-partyrock-app-app-frontendbucket-5hy5wv2lpgek |
| DistributionId | EQ3RZNJDX1YH |

## Notes

- `sam validate --lint` reported no errors and no warnings.
- `frontend/config.js` holds the API key and is listed in `.gitignore`. Do not commit it.
- To change only the website, repeat step 4 (sync, then invalidate).
- To remove everything: empty the bucket first (`aws s3 rm s3://<FrontendBucketName>/ --recursive`), then delete the stack `my-partyrock-app-app`.
