"""Customer fields and validation for progress updates from chat."""
from __future__ import annotations

import re
import unicodedata
from datetime import timedelta, timezone

MAIL_TABLE = "邮件信息表"
PROGRESS_TABLE = "开户进度表"
LATEST_RECEIVED_TIME = "最新收件时间"
SHANGHAI = timezone(timedelta(hours=8))
ONBOARDING_STATUSES = (
    "开户前沟通", "已发开户包／指引", "客户备料／补件／验证", "销售团队跟进中",
    "KYC 审核中", "补件意见待转达", "已通知客户补件", "开户完成", "已关闭",
)
IDENTITY_FIELDS = ("公司名称", "客户名称", "邮件")


def normalized(value: str) -> str:
    return unicodedata.normalize("NFKC", str(value or "")).strip().casefold()


class ManualReviewRequired(ValueError):
    def __init__(self, message: str, reason: str):
        super().__init__(message)
        self.reason = reason


def unique_customer(matches: list[dict]) -> dict | None:
    if len(matches) > 1:
        record_ids = ", ".join(record["record_id"] for record in matches)
        raise ManualReviewRequired("Customer match conflicts across records: " + record_ids,
                                   f"命中多笔开户进度记录（{record_ids}）。")
    return matches[0] if matches else None


def find_customer(records: list[dict], result: dict) -> dict | None:
    """Any nonblank same-field exact match counts. Never choose a conflicting row."""
    wanted = {field: normalized(result[field]) for field in IDENTITY_FIELDS if normalized(result[field])}
    if not wanted:
        raise ManualReviewRequired("Onboarding mail has no identifiable company, customer name or email",
                                   "无法识别开户公司、客户姓名或客户邮箱。")
    matches = [record for record in records if any(
        normalized(record["fields"].get(field)) == value for field, value in wanted.items())]
    return unique_customer(matches)


def progress_patch(result: dict, current: dict | None = None, *, fields, clearable=()) -> dict:
    patch = {}
    for field in fields:
        value = result[field]
        if value is None:
            continue
        if field in IDENTITY_FIELDS:
            if not value or (current is not None and normalized(value) == normalized(current.get(field))):
                continue
        elif not value and field not in clearable:
            continue
        patch[field] = value
    return patch


def validate_result(value: object, *, fields) -> dict:
    if not isinstance(value, dict):
        raise ValueError("AI output must be a JSON object")
    if set(value) != {"is_onboarding", *fields}:
        raise ValueError("AI output must contain exactly is_onboarding and the expected fields")
    if type(value["is_onboarding"]) is not bool:
        raise ValueError("Invalid AI boolean field: is_onboarding")
    for key in fields:
        if value[key] is not None and not isinstance(value[key], str):
            raise ValueError(f"Invalid AI nullable text field: {key}")
        if isinstance(value[key], str):
            value[key] = value[key].strip()
    if value["球在谁方"] not in (None, "", "球在我方", "球在客户", "球在合规"):
        raise ValueError("Invalid 球在谁方")
    if value.get("状态") not in (None, *ONBOARDING_STATUSES):
        raise ValueError("Invalid 状态")
    if value["邮件"] and not re.fullmatch(r"[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+", value["邮件"]):
        raise ValueError("AI email must contain one actual email address")
    return value
