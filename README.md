# Shortly — Serverless URL Shortener

A fully serverless URL shortener built on AWS for the SkillMe Cloud / AWS internship (4 weekly milestones). Paste a long URL, get a short link, share it, and track how many times it was clicked. Custom aliases are supported too.

**Live demo:** http://shortly-aditya-048506327857.s3-website-ap-southeast-2.amazonaws.com (API: https://is8qcpyufd.execute-api.ap-southeast-2.amazonaws.com)
**API base URL:** https://is8qcpyufd.execute-api.ap-southeast-2.amazonaws.com

## What was built

| Week | Milestone | What it covers |
|------|-----------|----------------|
| 1 | S3 static website | Landing page (`index.html`) hosted on Amazon S3 static website hosting, with the project name, pitch and shorten form |
| 2 | Lambda + API Gateway | `POST /shorten` and `GET /{code}` Lambda functions behind an API Gateway HTTP API with CORS, landing form wired to the API, least-privilege IAM roles |
| 3 | DynamoDB storage | On-demand DynamoDB table keyed by short code, input validation with clean JSON errors, IAM scoped to only this table |
| 4 | Stats, aliases, polish | Atomic click counting, `GET /stats/{code}`, custom aliases with conflict handling, polished mobile-friendly landing page with copy-to-clipboard |

## Architecture

```
Browser
   |
   |  loads index.html
   v
Amazon S3 (static website hosting)
   |
   |  fetch() POST /shorten
   v
API Gateway (HTTP API, CORS enabled)
   |-- POST /shorten ------> Lambda: shorten.py ----> DynamoDB PutItem
   |-- GET  /{code} -------> Lambda: redirect.py ---> DynamoDB UpdateItem (ADD clicks 1)
   |-- GET  /stats/{code} -> Lambda: stats.py ------> DynamoDB GetItem
                                                            |
                                                     DynamoDB table
                                                     UrlShortener (on-demand)
                                                     partition key: code
```

- **S3** serves the single-file landing page. No build step, no external dependencies.
- **API Gateway HTTP API** exposes three routes and handles CORS for the browser form.
- **Lambda (Python 3.12, boto3)** runs three small handlers, one per route. Each function has its own IAM role with only the DynamoDB action it needs, plus basic CloudWatch Logs access.
- **DynamoDB** stores one item per short link: `code` (partition key), `original_url`, `created_at`, `clicks`. On-demand billing, so there is no capacity to manage.

## API reference

Base URL: `https://is8qcpyufd.execute-api.ap-southeast-2.amazonaws.com`

| Method | Route | Description | Success | Errors |
|--------|-------|-------------|---------|--------|
| POST | `/shorten` | Create a short link. Body: `{"url": "...", "alias": "optional"}` | `201` with code + short URL | `400` invalid input, `409` alias taken |
| GET | `/{code}` | Redirect to the original URL and count the click | `302` with `Location` header | `404` unknown code |
| GET | `/stats/{code}` | Click stats for a short link | `200` with URL, created date, clicks | `404` unknown code |

### POST /shorten

Request:

```bash
curl -X POST https://is8qcpyufd.execute-api.ap-southeast-2.amazonaws.com/shorten \
  -H "Content-Type: application/json" \
  -d '{"url": "https://example.com/some/very/long/page"}'
```

Response `201 Created`:

```json
{
  "code": "aB3x9Kq",
  "short_url": "https://is8qcpyufd.execute-api.ap-southeast-2.amazonaws.com/aB3x9Kq",
  "original_url": "https://example.com/some/very/long/page",
  "created_at": "2026-12-12T14:30:00Z"
}
```

With a custom alias:

```bash
curl -X POST https://is8qcpyufd.execute-api.ap-southeast-2.amazonaws.com/shorten \
  -H "Content-Type: application/json" \
  -d '{"url": "https://example.com/docs", "alias": "my-docs"}'
```

Response `201 Created`:

```json
{
  "code": "my-docs",
  "short_url": "https://is8qcpyufd.execute-api.ap-southeast-2.amazonaws.com/my-docs",
  "original_url": "https://example.com/docs",
  "created_at": "2026-12-12T14:31:00Z"
}
```

### GET /{code}

```bash
curl -i https://is8qcpyufd.execute-api.ap-southeast-2.amazonaws.com/my-docs
```

Response:

```http
HTTP/2 302
location: https://example.com/docs
```

Opening the short link in a browser redirects straight to the original URL. Each successful redirect atomically increments the click counter in DynamoDB (`ADD clicks 1`), so concurrent clicks are never lost.

### GET /stats/{code}

```bash
curl https://is8qcpyufd.execute-api.ap-southeast-2.amazonaws.com/stats/my-docs
```

Response `200 OK`:

```json
{
  "code": "my-docs",
  "original_url": "https://example.com/docs",
  "created_at": "2026-12-12T14:31:00Z",
  "clicks": 42
}
```

### Error responses

All errors are clean JSON with a single `error` message — never a stack trace.

Invalid or missing URL — `400`:

```json
{ "error": "Please provide a valid http or https URL." }
```

Malformed JSON body — `400`:

```json
{ "error": "Request body must be valid JSON." }
```

Invalid alias format — `400`:

```json
{ "error": "Alias must be 3-30 characters using only letters, numbers and hyphens, and must not start or end with a hyphen." }
```

Alias already taken — `409`:

```json
{ "error": "That alias is already taken. Please choose another one." }
```

Unknown short code (redirect or stats) — `404`:

```json
{ "error": "Short link not found." }
```

## Validation rules

- `url` is required and must be a non-empty string.
- Only `http://` and `https://` URLs with a host are accepted. Other schemes (`ftp:`, `javascript:`, etc.), plain text and URLs containing spaces are rejected with `400`.
- `alias` is optional. When given it must be 3–30 characters, letters/numbers/hyphens only, and must not start or end with a hyphen. Reserved words (`shorten`, `stats`, `api`, `index`) are rejected so they can never clash with API routes.
- A malformed JSON body returns `400`, not `500`.
- Unknown codes return `404` JSON on both the redirect and stats routes.

## Duplicate-handling choice

Shortening the same long URL twice **creates a new short code each time**. This keeps every link independent — each code has its own click count, and one user shortening a URL never affects another user's link or stats. The only uniqueness rule is on the code itself: random codes are retried on the rare collision, and a custom alias that is already taken returns `409` instead of overwriting the existing link. Writes use a DynamoDB condition (`attribute_not_exists(code)`), so an existing link can never be silently overwritten.

## Project structure

```
.
├── index.html              Landing page (S3 static website)
├── lambda/
│   ├── shorten.py          POST /shorten handler
│   ├── redirect.py         GET /{code} handler (302 + click count)
│   └── stats.py            GET /stats/{code} handler
├── tests/
│   └── test_handlers.py    Local tests with an in-memory DynamoDB fake
└── README.md
```

## Running the tests locally

No AWS account or credentials needed — the test stubs DynamoDB with an in-memory fake and exercises the full flow: shorten → redirect → stats, alias conflict `409`, bad input `400`, unknown code `404`, malformed JSON `400`, and click counting.

```bash
python3 tests/test_handlers.py
```

Expected output ends with `All 26 checks passed.`

## Deploying to AWS (console, step by step)

Pick one region and use it for everything (for example `ap-south-1` Mumbai). Resource names below match the code defaults.

### 1. Create an IAM user (do not use the root account day to day)

1. Sign in to the AWS Console as root only for this first setup.
2. Go to **IAM → Users → Create user**. Name it e.g. `aditya-admin`.
3. Enable **console access** with a strong password, and require a password reset if you like.
4. Attach the **AdministratorAccess** managed policy for this learning project (a real production setup would scope this down).
5. Finish, then sign out of root and sign in as the new IAM user for every step below.
6. Turn on **MFA** for both the root account and the IAM user (IAM → Users → Security credentials).

### 2. Set a billing alarm before creating anything

1. Go to **Billing and Cost Management → Budgets → Create budget**.
2. Choose a **monthly cost budget** with a small amount, e.g. **$1** (or ₹100).
3. Add an email alert at 80% and 100% of the budget, addressed to your email.
4. Confirm the subscription email AWS sends you, otherwise alerts will not arrive.

This project should stay inside the AWS Free Tier / a few cents, but the alarm means a surprise is impossible.

### 3. Create the DynamoDB table

1. Go to **DynamoDB → Tables → Create table**.
2. Table name: `UrlShortener`
3. Partition key: `code`, type **String**. No sort key.
4. Table settings: **Customize settings** → capacity mode **On-demand**.
5. Create the table and note its ARN (table page → Additional info) — the IAM policies below need it.

### 4. Create the three Lambda functions

Repeat for each function:

| Function name | Code file | Handler setting |
|---------------|-----------|-----------------|
| `url-shortener-shorten` | `lambda/shorten.py` | `shorten.lambda_handler` |
| `url-shortener-redirect` | `lambda/redirect.py` | `redirect.lambda_handler` |
| `url-shortener-stats` | `lambda/stats.py` | `stats.lambda_handler` |

1. Go to **Lambda → Create function → Author from scratch**.
2. Runtime: **Python 3.12**. Architecture: x86_64 is fine.
3. Under **Permissions**, choose "Create a new role with basic Lambda permissions" for now — you will tighten it in the next step.
4. Create the function, then in the **Code** tab replace the default file: rename it to match the table above (or upload a zip containing the file), paste the code from this repo, and click **Deploy**.
5. In **Configuration → General configuration**, set the handler to the value in the table above.
6. In **Configuration → Environment variables**, add `TABLE_NAME` = `UrlShortener`. (Optionally add `BASE_URL` later, once the API URL exists, so `short_url` in responses uses it. Without it, the handler builds the short URL from the API Gateway domain automatically.)

### 5. Scope each Lambda IAM role to only this table

For each function, open **Configuration → Permissions**, click the execution role name to open it in IAM, then **Add permissions → Create inline policy → JSON** and paste the matching policy. Replace `REGION`, `ACCOUNT_ID` with your table ARN from step 3. The basic execution policy (CloudWatch Logs) is already attached from creation — keep it, it only allows writing logs.

`url-shortener-shorten` — write only:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": ["dynamodb:PutItem"],
      "Resource": "arn:aws:dynamodb:REGION:ACCOUNT_ID:table/UrlShortener"
    }
  ]
}
```

`url-shortener-redirect` — atomic click increment only:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": ["dynamodb:UpdateItem"],
      "Resource": "arn:aws:dynamodb:REGION:ACCOUNT_ID:table/UrlShortener"
    }
  ]
}
```

`url-shortener-stats` — read only:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": ["dynamodb:GetItem"],
      "Resource": "arn:aws:dynamodb:REGION:ACCOUNT_ID:table/UrlShortener"
    }
  ]
}
```

No function can touch any other table, and no function has an action it does not use. That is the least-privilege setup.

### 6. Create the API Gateway HTTP API

1. Go to **API Gateway → Create API → HTTP API → Build**.
2. Name it `url-shortener-api`. Add three Lambda integrations, one per function.
3. Define these routes:
   - `POST /shorten` → `url-shortener-shorten`
   - `GET /{code}` → `url-shortener-redirect`
   - `GET /stats/{code}` → `url-shortener-stats`
4. Stage: use the `$default` stage with **auto-deploy** enabled.
5. After creation, open **CORS** in the left menu and configure:
   - Access-Control-Allow-Origin: `*` (or your S3 website origin once known, which is tighter)
   - Access-Control-Allow-Methods: `GET, POST, OPTIONS`
   - Access-Control-Allow-Headers: `content-type`
   - Max age: `86400`
6. Copy the **Invoke URL** from the API dashboard, e.g. `https://is8qcpyufd.execute-api.ap-southeast-2.amazonaws.com`. This is the API base URL.
7. Optional: set `BASE_URL` on the shorten Lambda to this invoke URL (step 4.6) so returned short URLs are exact.

Quick smoke test before wiring the page:

```bash
curl -X POST https://is8qcpyufd.execute-api.ap-southeast-2.amazonaws.com/shorten \
  -H "Content-Type: application/json" \
  -d '{"url": "https://example.com", "alias": "test-link"}'
curl -i https://is8qcpyufd.execute-api.ap-southeast-2.amazonaws.com/test-link
curl https://is8qcpyufd.execute-api.ap-southeast-2.amazonaws.com/stats/test-link
```

### 7. Host the landing page on S3

1. First, edit `index.html`: set the `API_BASE_URL` constant at the top of the script to your API invoke URL from step 6.
2. Go to **S3 → Create bucket**. Bucket names are globally unique, e.g. `aditya-url-shortener-site`. Same region as everything else.
3. Uncheck **Block all public access** and acknowledge the warning (the page must be publicly readable; nothing private goes in this bucket).
4. Create the bucket, open it, and upload `index.html`.
5. Go to **Properties → Static website hosting → Edit**: enable it, index document `index.html`, save.
6. Go to **Permissions → Bucket policy** and paste this, with your bucket name:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "PublicReadGetObject",
      "Effect": "Allow",
      "Principal": "*",
      "Action": "s3:GetObject",
      "Resource": "arn:aws:s3:::aditya-url-shortener-site/*"
    }
  ]
}
```

7. Back in **Properties → Static website hosting**, copy the **bucket website endpoint** — that is the live landing page URL. Open it and shorten a link end to end.

Note: the S3 website endpoint is HTTP only. That is fine for this project; a custom domain with HTTPS would need CloudFront + ACM in front, which is out of scope here. The API itself is HTTPS, so the form calls work from the page.

### 8. Final checks

- [ ] Landing page loads from the S3 website URL
- [ ] Shortening a URL from the page returns a short link
- [ ] Opening the short link redirects to the original URL
- [ ] `/stats/{code}` shows the click count going up
- [ ] A taken alias shows the "already taken" error on the page
- [x] README live URLs at the top of this file are filled in

## Cost note

This stack is designed to cost effectively nothing at internship/demo scale:

- **Lambda** — 1M free requests and 400,000 GB-seconds per month, every month (always free). These handlers run in milliseconds.
- **API Gateway HTTP API** — $1.00 per million requests after the first 12 months' free tier (1M calls/month). A demo will not come close.
- **DynamoDB on-demand** — pay per request ($0.25 per million writes, $0.25 per million reads in most regions, roughly) plus $0.25/GB-month storage. A few thousand links is a fraction of a cent. The always-free tier also covers 25 GB storage.
- **S3** — a single small HTML file and light traffic sit well inside the free tier; after that it is cents per month.
- **CloudWatch Logs** — small volumes; set log retention to 7 days on each function's log group if you want to keep it at zero.

Realistic total for this project: **$0/month** inside free tier, and under $1/month even outside it at demo traffic. The billing alarm from step 2 guards against surprises either way.

## Teardown checklist

Delete in this order so nothing is left billing or dangling. Everything here is in the one region you chose, except IAM and the budget.

- [ ] **API Gateway** — API Gateway → select `url-shortener-api` → Delete. (This also removes its routes, stage and CORS config.)
- [ ] **Lambda functions** — Lambda → select each of `url-shortener-shorten`, `url-shortener-redirect`, `url-shortener-stats` → Delete.
- [ ] **CloudWatch log groups** — CloudWatch → Log groups → delete `/aws/lambda/url-shortener-shorten`, `/aws/lambda/url-shortener-redirect`, `/aws/lambda/url-shortener-stats`.
- [ ] **DynamoDB table** — DynamoDB → Tables → `UrlShortener` → Delete (this deletes all stored links; export first if you want to keep them).
- [ ] **S3 bucket** — S3 → open the site bucket → Empty it (delete `index.html` and any versions) → then Delete the bucket.
- [ ] **Lambda IAM roles** — IAM → Roles → delete the three execution roles created for the functions (names look like `url-shortener-shorten-role-xxxx`). Delete their inline policies when prompted.
- [ ] **Budget / billing alarm** — Billing → Budgets → delete the budget you created (or keep it if you still use the account for other things).
- [ ] **IAM user** — IAM → Users → `aditya-admin` → delete access keys and console password if any, detach policies, then delete the user. Do this last, signed in as root, only if the account itself is being retired.
- [ ] **Verify** — Billing → Bills shows no new charges after a day or two, and the S3 website URL and API URL no longer respond.

## Author

Aditya Yadav — SkillMe Cloud / AWS internship project.
