#!/usr/bin/env python3
"""List this Mini Program account's public subscription-message templates.

The access token is read only from WECHAT_MINIPROGRAM_ACCESS_TOKEN.  It is
never accepted as a command-line value, written to disk, or included in error
messages.  This script only calls the documented template-listing endpoints.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import dataclass
from typing import Any, Callable
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


API_ORIGIN = "https://api.weixin.qq.com"
CATEGORY_PATH = "/wxaapi/newtmpl/getcategory"
PUBLIC_TITLES_PATH = "/wxaapi/newtmpl/getpubtemplatetitles"
PAGE_LIMIT = 30
MAX_PAGES_PER_CATEGORY = 100
TOKEN_ENVIRONMENT_NAME = "WECHAT_MINIPROGRAM_ACCESS_TOKEN"


class SubscriptionTemplateError(RuntimeError):
    """给调用方的安全查询失败提示，不包含访问令牌。"""


@dataclass(frozen=True)
class Category:
    category_id: str
    name: str


Opener = Callable[..., Any]


class RejectRedirectHandler(HTTPRedirectHandler):
    """在 urllib 发起重定向的下一跳前终止请求，令牌不会随跳转带出。"""

    def redirect_request(
        self,
        req: Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> Request:
        raise SubscriptionTemplateError("微信接口发生跳转，已停止查询。")


DEFAULT_OPENER: Opener = build_opener(RejectRedirectHandler()).open


def access_token_from_environment(environment: dict[str, str] | None = None) -> str:
    """只从既有环境变量取令牌；为空时在联网前停止，异常中不回显令牌。"""

    source = os.environ if environment is None else environment
    token = source.get(TOKEN_ENVIRONMENT_NAME, "").strip()
    if not token:
        raise SubscriptionTemplateError(
            f"缺少环境变量 {TOKEN_ENVIRONMENT_NAME}，未发起查询。"
        )
    return token


def _official_url(path: str, parameters: dict[str, Any]) -> str:
    """只拼接两个允许的官方 HTTPS 接口，避免调用方传入任意地址。"""
    if path not in {CATEGORY_PATH, PUBLIC_TITLES_PATH}:
        raise SubscriptionTemplateError("拒绝未知的微信接口路径。")
    return f"{API_ORIGIN}{path}?{urlencode(parameters)}"


def _read_official_json(
    path: str,
    parameters: dict[str, Any],
    opener: Opener = DEFAULT_OPENER,
) -> dict[str, Any]:
    """读取单次官方响应，并把网络或接口错误转成不泄密的统一提示。"""
    url = _official_url(path, parameters)
    request = Request(url, headers={"User-Agent": "miniapp-subscription-template-list/1.0"})
    try:
        with opener(request, timeout=15) as response:
            final_url = response.geturl()
            parsed = urlsplit(final_url)
            if parsed.scheme != "https" or parsed.hostname != "api.weixin.qq.com":
                raise SubscriptionTemplateError("微信接口发生跳转，已停止查询。")
            if response.status != 200:
                raise SubscriptionTemplateError(f"微信接口返回 HTTP {response.status}。")
            payload = json.loads(response.read().decode("utf-8"))
    except SubscriptionTemplateError:
        raise
    except Exception as error:
        raise SubscriptionTemplateError(
            f"无法读取微信模板接口结果（{type(error).__name__}）。"
        ) from None

    if not isinstance(payload, dict):
        raise SubscriptionTemplateError("微信模板接口返回格式异常。")
    errcode = payload.get("errcode")
    if errcode not in (None, 0):
        raise SubscriptionTemplateError(f"微信模板接口返回错误码 {errcode}。")
    return payload


def _categories(payload: dict[str, Any]) -> list[Category]:
    """校验类目列表；缺失或畸形时停止，不能把它误当成空类目。"""
    data = payload.get("data")
    if not isinstance(data, list):
        raise SubscriptionTemplateError("类目接口缺少 data，无法判断可查询类目。")
    result: list[Category] = []
    for item in data:
        if not isinstance(item, dict) or item.get("id") is None:
            raise SubscriptionTemplateError("类目接口存在无效类目，已停止查询。")
        category_id = str(item["id"])
        name = str(item.get("name", "未命名类目"))
        result.append(Category(category_id=category_id, name=name))
    return result


def _count(payload: dict[str, Any], category: Category) -> int:
    """读取分页总量，后续依靠它检测提前结束或遗漏。"""
    value = payload.get("count")
    if not isinstance(value, int) or value < 0:
        raise SubscriptionTemplateError(
            f"类目“{category.name}”缺少有效 count，无法判断模板是否完整。"
        )
    return value


def _page_data(payload: dict[str, Any], category: Category) -> list[dict[str, Any]]:
    """校验单页模板必须是对象列表，防止异常响应被静默忽略。"""
    data = payload.get("data")
    if not isinstance(data, list) or any(not isinstance(item, dict) for item in data):
        raise SubscriptionTemplateError(
            f"类目“{category.name}”缺少有效 data，无法判断模板是否完整。"
        )
    return data


def _validate_templates(
    templates: list[dict[str, Any]], category: Category, seen_template_ids: set[str]
) -> None:
    """确保每条模板都有可用 tid 与标题，且跨分页不重复，避免漏项被掩盖。"""

    for template in templates:
        template_id = template.get("tid")
        title = template.get("title")
        if not isinstance(template_id, (str, int)) or not str(template_id).strip():
            raise SubscriptionTemplateError(
                f"类目“{category.name}”存在缺少 tid 的模板，结果不完整。"
            )
        if not isinstance(title, str) or not title.strip():
            raise SubscriptionTemplateError(
                f"类目“{category.name}”存在缺少 title 的模板，结果不完整。"
            )
        normalized_id = str(template_id)
        if normalized_id in seen_template_ids:
            raise SubscriptionTemplateError(
                f"类目“{category.name}”模板分页出现重复 tid，结果不完整。"
            )
        seen_template_ids.add(normalized_id)


def list_templates(
    token: str,
    title_keyword: str | None = None,
    opener: Opener = DEFAULT_OPENER,
) -> dict[str, Any]:
    """按类目读取全部公共模板；保留空类目，分页异常时不输出假阴性的空结果。"""

    categories = _categories(
        _read_official_json(CATEGORY_PATH, {"access_token": token}, opener)
    )
    normalized_keyword = (title_keyword or "").casefold()
    output_categories: list[dict[str, Any]] = []

    for category in categories:
        first = _read_official_json(
            PUBLIC_TITLES_PATH,
            {"access_token": token, "ids": category.category_id, "start": 0, "limit": PAGE_LIMIT},
            opener,
        )
        expected_count = _count(first, category)
        raw_templates = _page_data(first, category)
        if len(raw_templates) > min(PAGE_LIMIT, expected_count):
            raise SubscriptionTemplateError(
                f"类目“{category.name}”首个模板分页超出 count，已停止查询。"
            )

        seen_template_ids: set[str] = set()
        _validate_templates(raw_templates, category, seen_template_ids)
        pages_used = 1
        while len(raw_templates) < expected_count:
            if pages_used >= MAX_PAGES_PER_CATEGORY:
                raise SubscriptionTemplateError(
                    f"类目“{category.name}”模板超过安全分页上限，结果不完整。"
                )
            start = len(raw_templates)
            page = _read_official_json(
                PUBLIC_TITLES_PATH,
                {
                    "access_token": token,
                    "ids": category.category_id,
                    "start": start,
                    "limit": min(PAGE_LIMIT, expected_count - start),
                },
                opener,
            )
            if _count(page, category) != expected_count:
                raise SubscriptionTemplateError(
                    f"类目“{category.name}”分页 count 前后不一致，结果不完整。"
                )
            page_templates = _page_data(page, category)
            if not page_templates:
                raise SubscriptionTemplateError(
                    f"类目“{category.name}”模板分页提前结束，结果不完整。"
                )
            if len(page_templates) > min(PAGE_LIMIT, expected_count - start):
                raise SubscriptionTemplateError(
                    f"类目“{category.name}”模板分页超出请求范围，已停止查询。"
                )
            _validate_templates(page_templates, category, seen_template_ids)
            raw_templates.extend(page_templates)
            pages_used += 1

        if len(raw_templates) != expected_count:
            raise SubscriptionTemplateError(
                f"类目“{category.name}”模板数量与 count 不一致，结果不完整。"
            )

        templates = [
            item
            for item in raw_templates
            if not normalized_keyword
            or normalized_keyword in str(item.get("title", "")).casefold()
        ]
        output_categories.append(
            {
                "category_id": category.category_id,
                "category_name": category.name,
                "total_count": expected_count,
                "templates": templates,
            }
        )

    return {
        "source": "official_wechat_public_subscription_templates",
        "title_keyword": title_keyword or None,
        "categories": output_categories,
    }


def main(argv: list[str] | None = None) -> int:
    """提供命令行入口；密钥不作为参数，而是仅从服务器环境读取。"""
    parser = argparse.ArgumentParser(
        description="只读列出当前小程序账号可用的公共订阅消息模板。"
    )
    parser.add_argument("--title-keyword", help="仅保留标题包含此关键词的模板。")
    args = parser.parse_args(argv)
    try:
        result = list_templates(
            access_token_from_environment(),
            title_keyword=args.title_keyword,
        )
    except SubscriptionTemplateError as error:
        print(f"查询未完成：{error}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
