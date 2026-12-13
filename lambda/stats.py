import json
import os
from urllib.parse import unquote

import boto3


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


def get_code(event):
    params = event.get("pathParameters") or {}
    if params.get("code"):
        return unquote(params["code"])
    path = event.get("rawPath") or event.get("path") or ""
    return unquote(path.strip("/").split("/")[-1])


def lambda_handler(event, context):
    code = get_code(event)
    if not code:
        return reply(404, {"error": "Short link not found."})

    item = get_table().get_item(Key={"code": code}).get("Item")
    if not item:
        return reply(404, {"error": "Short link not found."})

    return reply(200, {
        "code": item["code"],
        "original_url": item["original_url"],
        "created_at": item["created_at"],
        "clicks": int(item.get("clicks", 0)),
    })
