"""Business rules that handle mail without model analysis."""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

from customer_progress import ManualReviewRequired, normalized, unique_customer
from model import PROGRESS_RESULT_FIELDS

DOCUSIGN_SENDER = "dse_na4@docusign.net"
GOOD_TO_TRADE_TAG = "<hts - good to trade>"
ADDRESS_FIELDS = (
    "from.emailAddress.address", "toRecipients.addresses", "ccRecipients.addresses", "bccRecipients.addresses",
)


@dataclass(frozen=True)
class MailRuleResult:
    result: dict
    target: dict | None = None
    review_reason: str = ""


def apply_mail_rules(mail: dict, load_customers: Callable[[], list[dict]]) -> MailRuleResult | None:
    """Return the first matching rule's result, or None to request model analysis."""
    if normalized(mail.get("from.emailAddress.address")) == DOCUSIGN_SENDER:
        return MailRuleResult(dict.fromkeys(PROGRESS_RESULT_FIELDS) | {"is_onboarding": False})

    subject = normalized(mail.get("subject"))
    if GOOD_TO_TRADE_TAG in subject:
        result = dict.fromkeys(PROGRESS_RESULT_FIELDS) | {"is_onboarding": True, "状态": "开户完成"}
        try:
            target = _find_completion_customer(load_customers(), mail, subject.replace(GOOD_TO_TRADE_TAG, " "))
        except ManualReviewRequired as review:
            return MailRuleResult(result, review_reason=review.reason)
        if target is None:
            return MailRuleResult(result, review_reason="GOOD TO TRADE 邮件未匹配到已有开户进度。")
        return MailRuleResult(result, target=target)

    return None


def _find_completion_customer(records: list[dict], mail: dict, subject: str) -> dict | None:
    addresses = {normalized(address)
                 for field in ADDRESS_FIELDS
                 for address in str(mail.get(field) or "").split(",")}
    addresses.discard("")
    matches = []
    for record in records:
        fields = record["fields"]
        names = (normalized(fields.get(field)) for field in ("公司名称", "客户名称"))
        if normalized(fields.get("邮件")) in addresses or any(
            name and re.search(rf"(?<!\w){re.escape(name)}(?!\w)", subject) for name in names
        ):
            matches.append(record)
    return unique_customer(matches)
