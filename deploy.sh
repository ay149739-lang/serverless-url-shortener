#!/bin/bash
set -e
export AWS_REGION=ap-south-1
export AWS_DEFAULT_REGION=ap-south-1
ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)
echo "Account: $ACCOUNT_ID  Region: $AWS_REGION"

echo "=== 1. Billing budget with email alerts ==="
cat > /tmp/budget.json <<EOF
{"BudgetName":"shortly-budget","BudgetLimit":{"Amount":"5","Unit":"USD"},"TimeUnit":"MONTHLY","BudgetType":"COST"}
EOF
cat > /tmp/notifications.json <<EOF
[{"Notification":{"NotificationType":"ACTUAL","ComparisonOperator":"GREATER_THAN","Threshold":80,"ThresholdType":"PERCENTAGE"},"Subscribers":[{"SubscriptionType":"EMAIL","Address":"adiiipy123@gmail.com"}]},{"Notification":{"NotificationType":"FORECASTED","ComparisonOperator":"GREATER_THAN","Threshold":100,"ThresholdType":"PERCENTAGE"},"Subscribers":[{"SubscriptionType":"EMAIL","Address":"adiiipy123@gmail.com"}]}]
EOF
aws budgets create-budget --account-id "$ACCOUNT_ID" --budget file:///tmp/budget.json --notifications-with-subscribers file:///tmp/notifications.json 2>/dev/null && echo "Budget created: \$5/month, alerts to adiiipy123@gmail.com" || echo "Budget already exists or skipped"

echo "=== 2. DynamoDB table UrlShortener ==="
if aws dynamodb describe-table --table-name UrlShortener >/dev/null 2>&1; then
  echo "Table already exists"
else
  aws dynamodb create-table --table-name UrlShortener \
    --attribute-definitions AttributeName=code,AttributeType=S \
    --key-schema AttributeName=code,KeyType=HASH \
    --billing-mode PAY_PER_REQUEST --query 'TableDescription.TableStatus' --output text
  aws dynamodb wait table-exists --table-name UrlShortener
  echo "Table created"
fi
TABLE_ARN="arn:aws:dynamodb:$AWS_REGION:$ACCOUNT_ID:table/UrlShortener"

echo "=== 3. IAM role for Lambda ==="
cat > /tmp/trust.json <<EOF
{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"lambda.amazonaws.com"},"Action":"sts:AssumeRole"}]}
EOF
if aws iam get-role --role-name shortly-lambda-role >/dev/null 2>&1; then
  echo "Role already exists"
else
  aws iam create-role --role-name shortly-lambda-role --assume-role-policy-document file:///tmp/trust.json --query 'Role.RoleName' --output text
fi
aws iam attach-role-policy --role-name shortly-lambda-role --policy-arn arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole
cat > /tmp/table-policy.json <<EOF
{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Action":["dynamodb:PutItem","dynamodb:GetItem","dynamodb:UpdateItem"],"Resource":"$TABLE_ARN"}]}
EOF
aws iam put-role-policy --role-name shortly-lambda-role --policy-name shortly-table-access --policy-document file:///tmp/table-policy.json
ROLE_ARN=$(aws iam get-role --role-name shortly-lambda-role --query 'Role.Arn' --output text)
echo "Role: $ROLE_ARN"
sleep 10

echo "=== 4. Lambda functions ==="
for NAME in shorten redirect stats; do
  SRC="$NAME.py"
  [ -f "$SRC" ] || SRC="lambda/$NAME.py"
  zip -q -j "/tmp/$NAME.zip" "$SRC"
  if aws lambda get-function --function-name "shortly-$NAME" >/dev/null 2>&1; then
    aws lambda update-function-code --function-name "shortly-$NAME" --zip-file "fileb:///tmp/$NAME.zip" --query 'FunctionName' --output text
  else
    aws lambda create-function --function-name "shortly-$NAME" --runtime python3.12 \
      --role "$ROLE_ARN" --handler "$NAME.lambda_handler" \
      --zip-file "fileb:///tmp/$NAME.zip" --timeout 10 --memory-size 128 \
      --environment 'Variables={TABLE_NAME=UrlShortener}' \
      --query 'FunctionName' --output text
  fi
done

echo "=== 5. API Gateway HTTP API ==="
API_ID=$(aws apigatewayv2 get-apis --query "Items[?Name=='shortly-api'].ApiId | [0]" --output text)
if [ "$API_ID" = "None" ] || [ -z "$API_ID" ]; then
  API_ID=$(aws apigatewayv2 create-api --name shortly-api --protocol-type HTTP \
    --cors-configuration 'AllowOrigins=*,AllowMethods=GET,POST,OPTIONS,AllowHeaders=content-type' \
    --query 'ApiId' --output text)
  echo "API created: $API_ID"
  for NAME in shorten redirect stats; do
    FN_ARN=$(aws lambda get-function --function-name "shortly-$NAME" --query 'Configuration.FunctionArn' --output text)
    INT_ID=$(aws apigatewayv2 create-integration --api-id "$API_ID" --integration-type AWS_PROXY \
      --integration-uri "$FN_ARN" --payload-format-version 2.0 --query 'IntegrationId' --output text)
    case "$NAME" in
      shorten) ROUTE="POST /shorten" ;;
      redirect) ROUTE="GET /{code}" ;;
      stats) ROUTE="GET /stats/{code}" ;;
    esac
    aws apigatewayv2 create-route --api-id "$API_ID" --route-key "$ROUTE" --target "integrations/$INT_ID" --query 'RouteKey' --output text
    aws lambda add-permission --function-name "shortly-$NAME" --statement-id "apigw-$API_ID" \
      --action lambda:InvokeFunction --principal apigateway.amazonaws.com \
      --source-arn "arn:aws:execute-api:$AWS_REGION:$ACCOUNT_ID:$API_ID/*/*" >/dev/null
  done
  aws apigatewayv2 create-stage --api-id "$API_ID" --stage-name '$default' --auto-deploy --query 'StageName' --output text
else
  echo "API already exists: $API_ID"
fi
API_URL=$(aws apigatewayv2 get-api --api-id "$API_ID" --query 'ApiEndpoint' --output text)
echo "API URL: $API_URL"

echo "=== 6. S3 static website ==="
BUCKET="shortly-aditya-$ACCOUNT_ID"
if aws s3api head-bucket --bucket "$BUCKET" 2>/dev/null; then
  echo "Bucket already exists: $BUCKET"
else
  aws s3api create-bucket --bucket "$BUCKET" --region "$AWS_REGION" \
    --create-bucket-configuration LocationConstraint="$AWS_REGION" --query 'Location' --output text
fi
aws s3api put-public-access-block --bucket "$BUCKET" \
  --public-access-block-configuration BlockPublicAcls=false,IgnorePublicAcls=false,BlockPublicPolicy=false,RestrictPublicBuckets=false
aws s3api put-bucket-website --bucket "$BUCKET" \
  --website-configuration '{"IndexDocument":{"Suffix":"index.html"}}'
cat > /tmp/bucket-policy.json <<EOF
{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":"*","Action":"s3:GetObject","Resource":"arn:aws:s3:::$BUCKET/*"}]}
EOF
aws s3api put-bucket-policy --bucket "$BUCKET" --policy file:///tmp/bucket-policy.json
sed "s|https://YOUR-API-ID.execute-api.YOUR-REGION.amazonaws.com|$API_URL|" index.html > /tmp/index.html
aws s3 cp /tmp/index.html "s3://$BUCKET/index.html" --content-type text/html
SITE_URL="http://$BUCKET.s3-website.$AWS_REGION.amazonaws.com"
echo "Site URL: $SITE_URL"

echo "=== 7. Smoke test ==="
sleep 5
RESP=$(curl -s -X POST "$API_URL/shorten" -H 'Content-Type: application/json' -d '{"url":"https://example.com/very/long/link","alias":"demo-link"}')
echo "POST /shorten -> $RESP"
curl -s -o /dev/null -w "GET /demo-link -> HTTP %{http_code} redirect to %{redirect_url}\n" "$API_URL/demo-link"
echo "GET /stats/demo-link -> $(curl -s "$API_URL/stats/demo-link")"
echo "GET site -> HTTP $(curl -s -o /dev/null -w '%{http_code}' "$SITE_URL")"

echo ""
echo "===== DEPLOY DONE ====="
echo "API_URL=$API_URL"
echo "SITE_URL=$SITE_URL"
echo "BUCKET=$BUCKET"
echo "API_ID=$API_ID"
