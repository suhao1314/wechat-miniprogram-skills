"""Offline tests for the safe subscription-template listing helper."""

from __future__ import annotations

import importlib.util
import json
import sys
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlsplit


SCRIPT = Path(__file__).parents[1] / "scripts" / "list_subscription_templates.py"
SPEC = importlib.util.spec_from_file_location("subscription_templates", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


class FakeResponse:
    def __init__(self, payload, url, status=200, final_url=None):
        self.payload = json.dumps(payload).encode("utf-8")
        self.status = status
        self.url = url
        self.final_url = final_url or url

    def read(self):
        return self.payload

    def geturl(self):
        return self.final_url

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


class FakeOpener:
    def __init__(self, responses):
        self.responses = responses
        self.requests = []

    def __call__(self, request, timeout):
        self.requests.append((request.full_url, timeout))
        path = urlsplit(request.full_url).path
        query = parse_qs(urlsplit(request.full_url).query)
        key = (path, query.get("ids", [""])[0], query.get("start", [""])[0])
        response = self.responses[key]
        return FakeResponse(response, request.full_url)


class SubscriptionTemplateTests(unittest.TestCase):
    def test_paginates_at_thirty_filters_titles_and_preserves_empty_categories(self):
        first_page = [{"tid": str(index), "title": f"报名通知 {index}", "type": 2} for index in range(30)]
        last_page = [{"tid": "30", "title": "审核结果", "type": 3}]
        responses = {
            (MODULE.CATEGORY_PATH, "", ""): {
                "errcode": 0,
                "data": [{"id": 10, "name": "教育"}, {"id": 20, "name": "交通"}],
            },
            (MODULE.PUBLIC_TITLES_PATH, "10", "0"): {
                "errcode": 0, "count": 31, "data": first_page,
            },
            (MODULE.PUBLIC_TITLES_PATH, "10", "30"): {
                "errcode": 0, "count": 31, "data": last_page,
            },
            (MODULE.PUBLIC_TITLES_PATH, "20", "0"): {
                "errcode": 0, "count": 0, "data": [],
            },
        }
        opener = FakeOpener(responses)
        result = MODULE.list_templates("not-printed", "审核", opener)

        self.assertEqual(result["categories"][0]["total_count"], 31)
        self.assertEqual(result["categories"][0]["templates"], last_page)
        self.assertEqual(result["categories"][1]["templates"], [])
        requested_limits = [
            parse_qs(urlsplit(url).query)["limit"][0]
            for url, _ in opener.requests
            if urlsplit(url).path == MODULE.PUBLIC_TITLES_PATH
        ]
        self.assertEqual(requested_limits, ["30", "1", "30"])

    def test_truncated_page_is_an_error_not_an_empty_template_result(self):
        responses = {
            (MODULE.CATEGORY_PATH, "", ""): {
                "errcode": 0, "data": [{"id": 10, "name": "教育"}],
            },
            (MODULE.PUBLIC_TITLES_PATH, "10", "0"): {
                "errcode": 0, "count": 2, "data": [{"tid": "1", "title": "报名通知"}],
            },
            (MODULE.PUBLIC_TITLES_PATH, "10", "1"): {
                "errcode": 0, "count": 2, "data": [],
            },
        }
        with self.assertRaisesRegex(MODULE.SubscriptionTemplateError, "结果不完整"):
            MODULE.list_templates("not-printed", opener=FakeOpener(responses))

    def test_api_error_and_redirect_do_not_leak_the_token(self):
        error_opener = FakeOpener({
            (MODULE.CATEGORY_PATH, "", ""): {
                "errcode": 40001, "errmsg": "token secret-token invalid",
            },
        })
        with self.assertRaises(MODULE.SubscriptionTemplateError) as caught:
            MODULE.list_templates("secret-token", opener=error_opener)
        self.assertNotIn("secret-token", str(caught.exception))
        self.assertIn("40001", str(caught.exception))

        def redirected(request, timeout):
            return FakeResponse(
                {"errcode": 0, "data": []},
                request.full_url,
                final_url="https://example.invalid/redirect",
            )

        with self.assertRaisesRegex(MODULE.SubscriptionTemplateError, "跳转"):
            MODULE.list_templates("secret-token", opener=redirected)

    def test_redirect_handler_blocks_before_following_the_next_url(self):
        handler = MODULE.RejectRedirectHandler()
        with self.assertRaisesRegex(MODULE.SubscriptionTemplateError, "跳转"):
            handler.redirect_request(
                MODULE.Request("https://api.weixin.qq.com/wxaapi/newtmpl/getcategory"),
                None,
                302,
                "Found",
                {},
                "https://example.invalid/next",
            )

    def test_duplicate_pagination_and_missing_required_template_fields_fail(self):
        duplicate_responses = {
            (MODULE.CATEGORY_PATH, "", ""): {
                "errcode": 0, "data": [{"id": 10, "name": "教育"}],
            },
            (MODULE.PUBLIC_TITLES_PATH, "10", "0"): {
                "errcode": 0, "count": 2,
                "data": [{"tid": "same", "title": "报名通知"}],
            },
            (MODULE.PUBLIC_TITLES_PATH, "10", "1"): {
                "errcode": 0, "count": 2,
                "data": [{"tid": "same", "title": "审核通知"}],
            },
        }
        with self.assertRaisesRegex(MODULE.SubscriptionTemplateError, "重复 tid"):
            MODULE.list_templates("not-printed", opener=FakeOpener(duplicate_responses))

        missing_title_responses = {
            (MODULE.CATEGORY_PATH, "", ""): {
                "errcode": 0, "data": [{"id": 10, "name": "教育"}],
            },
            (MODULE.PUBLIC_TITLES_PATH, "10", "0"): {
                "errcode": 0, "count": 1, "data": [{"tid": "one"}],
            },
        }
        with self.assertRaisesRegex(MODULE.SubscriptionTemplateError, "缺少 title"):
            MODULE.list_templates("not-printed", opener=FakeOpener(missing_title_responses))

    def test_missing_token_fails_without_a_request(self):
        with self.assertRaisesRegex(MODULE.SubscriptionTemplateError, "WECHAT_MINIPROGRAM_ACCESS_TOKEN"):
            MODULE.access_token_from_environment({})


if __name__ == "__main__":
    unittest.main()
