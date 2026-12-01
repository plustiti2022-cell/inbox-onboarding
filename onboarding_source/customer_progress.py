"""Identity matching and field updates shared by onboarding workflows."""
from __future__ import annotations

import unicodedata

from model import PROGRESS_RESULT_FIELDS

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


def progress_patch(result: dict, current: dict | None = None, *, fields=PROGRESS_RESULT_FIELDS, clearable=()) -> dict:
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
