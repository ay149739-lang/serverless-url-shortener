import importlib.util
import json
import os
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


class FakeConflict(Exception):
    def __init__(self):
        self.response = {"Error": {"Code": "ConditionalCheckFailedException"}}


class FakeTable:
    def __init__(self):
        self.items = {}

    def put_item(self, Item, ConditionExpression=None):
        if ConditionExpression and Item["code"] in self.items:
            raise FakeConflict()
        self.items[Item["code"]] = dict(Item)

    def get_item(self, Key):
        item = self.items.get(Key["code"])
        return {"Item": dict(item)} if item else {}

    def update_item(self, Key, UpdateExpression, ConditionExpression=None,
                    ExpressionAttributeValues=None, ReturnValues=None):
        if Key["code"] not in self.items:
            raise FakeConflict()
        item = self.items[Key["code"]]
        item["clicks"] = int(item.get("clicks", 0)) + ExpressionAttributeValues[":one"]
        return {"Attributes": dict(item)}


TABLE = FakeTable()
fake_boto3 = types.ModuleType("boto3")
fake_boto3.resource = lambda service: types.SimpleNamespace(Table=lambda name: TABLE)
sys.modules["boto3"] = fake_boto3
os.environ["TABLE_NAME"] = "UrlShortener"
os.environ["BASE_URL"] = "https://api.example.com"


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "lambda" / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


shorten = load("shorten")
redirect = load("redirect")
stats = load("stats")

passed = 0


def check(label, condition):
    global passed
    assert condition, "FAILED: " + label
    passed += 1
    print("PASS:", label)


def post(body):
    raw = body if isinstance(body, str) else json.dumps(body)
    return shorten.lambda_handler({"body": raw}, None)


created = post({"url": "https://example.com/a/very/long/page"})
created_body = json.loads(created["body"])
check("shorten returns 201", created["statusCode"] == 201)
check("shorten returns a code", bool(created_body.get("code")))
check("short_url uses BASE_URL", created_body["short_url"] == "https://api.example.com/" + created_body["code"])
code = created_body["code"]

again = post({"url": "https://example.com/a/very/long/page"})
check("duplicate URL gets a fresh code", json.loads(again["body"])["code"] != code)

aliased = post({"url": "https://example.org/docs", "alias": "my-docs"})
check("custom alias returns 201", aliased["statusCode"] == 201)
check("custom alias is used as code", json.loads(aliased["body"])["code"] == "my-docs")

conflict = post({"url": "https://example.org/other", "alias": "my-docs"})
check("taken alias returns 409", conflict["statusCode"] == 409)
check("409 body has error message", "error" in json.loads(conflict["body"]))

bad_alias = post({"url": "https://example.org", "alias": "no spaces!"})
check("invalid alias returns 400", bad_alias["statusCode"] == 400)

for label, payload in [
    ("missing url returns 400", {}),
    ("empty url returns 400", {"url": "   "}),
    ("non-URL returns 400", {"url": "not a url"}),
    ("ftp scheme returns 400", {"url": "ftp://example.com/file"}),
    ("javascript scheme returns 400", {"url": "javascript:alert(1)"}),
]:
    response = post(payload)
    check(label, response["statusCode"] == 400 and "error" in json.loads(response["body"]))

malformed = post("{this is not json")
check("malformed JSON returns 400, not 500", malformed["statusCode"] == 400)

first = redirect.lambda_handler({"pathParameters": {"code": code}}, None)
check("redirect returns 302", first["statusCode"] == 302)
check("redirect Location is original URL", first["headers"]["Location"] == "https://example.com/a/very/long/page")

second = redirect.lambda_handler({"pathParameters": {"code": code}}, None)
check("second redirect returns 302", second["statusCode"] == 302)

unknown = redirect.lambda_handler({"pathParameters": {"code": "nope123"}}, None)
check("unknown code redirect returns 404", unknown["statusCode"] == 404)
check("404 body is clean JSON error", json.loads(unknown["body"]) == {"error": "Short link not found."})

stats_response = stats.lambda_handler({"pathParameters": {"code": code}}, None)
stats_body = json.loads(stats_response["body"])
check("stats returns 200", stats_response["statusCode"] == 200)
check("stats has original URL", stats_body["original_url"] == "https://example.com/a/very/long/page")
check("stats has created_at", bool(stats_body.get("created_at")))
check("stats click count is 2 after two redirects", stats_body["clicks"] == 2)

alias_stats = stats.lambda_handler({"pathParameters": {"code": "my-docs"}}, None)
check("alias stats clicks start at 0", json.loads(alias_stats["body"])["clicks"] == 0)

unknown_stats = stats.lambda_handler({"pathParameters": {"code": "nope123"}}, None)
check("unknown code stats returns 404", unknown_stats["statusCode"] == 404)

print()
print("All", passed, "checks passed.")
