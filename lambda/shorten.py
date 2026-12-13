import base64
import json
import os
import re
import secrets
import string
from datetime import datetime, timezone
from urllib.parse import urlparse

import boto3

RESERVED = {"shorten", "stats", "api", "index", "favicon.ico"}
ALIAS_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{1,28}[A-Za-z0-9]$")


def get_table():
    dynamodb = boto3.resource("dynamodb")
    return dynamodb.Table(os.environ.get("TABLE_NAME", "UrlShortener"))


def reply(status, body):
    return {
        "statusCode": status,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": "*",
        },
        "body": json.dumps(body),
    }


def read_body(event):
    raw = event.get("body") or ""
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode("utf-8")
    return json.loads(raw)


def valid_url(url):
    if not isinstance(url, str) or not url.strip():
        return False
    if any(char.isspace() for char in url.strip()):
        return False
    parsed = urlparse(url.strip())
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


def make_code():
    alphabet = string.ascii_letters + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(7))


def short_url(event, code):
    base = os.environ.get("BASE_URL", "").rstrip("/")
    if not base:
        domain = event.get("requestContext", {}).get("domainName", "")
        base = "https://" + domain if domain else ""
    return base + "/" + code if base else "/" + code


def save(table, code, url, created_at):
    table.put_item(
        Item={
            "code": code,
            "original_url": url,
            "created_at": created_at,
            "clicks": 0,
        },
        ConditionExpression="attribute_not_exists(code)",
    )


def is_conflict(error):
    response = getattr(error, "response", {}) or {}
    return response.get("Error", {}).get("Code") == "ConditionalCheckFailedException"


def lambda_handler(event, context):
    try:
        data = read_body(event)
    except (ValueError, UnicodeDecodeError):
        return reply(400, {"error": "Request body must be valid JSON."})

    if not isinstance(data, dict):
        return reply(400, {"error": "Request body must be a JSON object."})

    url = data.get("url")
    if not valid_url(url):
        return reply(400, {"error": "Please provide a valid http or https URL."})
    url = url.strip()

    alias = data.get("alias")
    if alias is not None and alias != "":
        if not isinstance(alias, str) or not ALIAS_PATTERN.match(alias.strip()):
            return reply(400, {"error": "Alias must be 3-30 characters using only letters, numbers and hyphens, and must not start or end with a hyphen."})
        alias = alias.strip()
        if alias.lower() in RESERVED:
            return reply(400, {"error": "That alias is reserved. Please choose another one."})

    created_at = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    table = get_table()

    if alias:
        try:
            save(table, alias, url, created_at)
        except Exception as error:
            if is_conflict(error):
                return reply(409, {"error": "That alias is already taken. Please choose another one."})
            raise
        code = alias
    else:
        code = None
        for _ in range(5):
            candidate = make_code()
            try:
                save(table, candidate, url, created_at)
                code = candidate
                break
            except Exception as error:
                if not is_conflict(error):
                    raise
        if code is None:
            return reply(500, {"error": "Could not create a short code. Please try again."})

    return reply(201, {
        "code": code,
        "short_url": short_url(event, code),
        "original_url": url,
        "created_at": created_at,
    })
