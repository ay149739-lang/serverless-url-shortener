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


def is_missing(error):
    response = getattr(error, "response", {}) or {}
    return response.get("Error", {}).get("Code") == "ConditionalCheckFailedException"


def lambda_handler(event, context):
    code = get_code(event)
    if not code:
        return reply(404, {"error": "Short link not found."})

    try:
        result = get_table().update_item(
            Key={"code": code},
            UpdateExpression="ADD clicks :one",
            ConditionExpression="attribute_exists(code)",
            ExpressionAttributeValues={":one": 1},
            ReturnValues="ALL_NEW",
        )
    except Exception as error:
        if is_missing(error):
            return reply(404, {"error": "Short link not found."})
        raise

    item = result.get("Attributes") or {}
    if not item.get("original_url"):
        return reply(404, {"error": "Short link not found."})

    return {
        "statusCode": 302,
        "headers": {
            "Location": item["original_url"],
            "Access-Control-Allow-Origin": "*",
        },
        "body": "",
    }
