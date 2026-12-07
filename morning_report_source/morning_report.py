"""Read the progress table and send morning-report cards through the Lark bot."""
import argparse
import hashlib
import json
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from zoneinfo import ZoneInfo

if __package__:
    from .config import read_env
    from .lark_client import LarkAPI, LarkHTTP, PROJECT
else:
    from config import read_env
    from lark_client import LarkAPI, LarkHTTP, PROJECT

ROOT = Path(__file__).resolve().parent
HK = ZoneInfo("Asia/Hong_Kong")
BALLS = ("球在我方", "球在客户", "球在合规", "球权待确认")
LABELS = ("球在我方", "球在客户", "球在合规", "球权待确认")
COLORS = ("orange", "blue", "green", "purple")
TEXT_FIELDS = ("公司名称", "客户名称", "邮件", "球在谁方", "卡点", "简要描述", "经办人", "状态")


def text(value):
    if isinstance(value, list):
        return "".join(item["text"] for item in value).strip()
    return (value or "").strip()


def read_progress(env):
    api = LarkAPI(env)
    path = f"/open-apis/bitable/v1/apps/{env['LARK_BASE_TOKEN']}/tables/{env['LARK_PROGRESS_TABLE_ID']}/records"
    records = api.paged(path, query={"page_size": 50})
    api.http.session.close()
    return [
        {**{name: text(record["fields"].get(name)) for name in TEXT_FIELDS},
         "最新收件时间": record["fields"].get("最新收件时间")}
        for record in records
    ]


def ball(row):
    return row["球在谁方"] if row["球在谁方"] in BALLS[:3] else BALLS[3]


def counts(rows):
    return [sum(ball(row) == key for row in rows) for key in BALLS]


def count_line(rows, personal=False):
    own, customer, compliance, unknown = counts(rows)
    return (f"{'需你跟进' if personal else '需我方跟进'}：{own}｜等客户：{customer}｜"
            f"等合规：{compliance}｜球权待确认：{unknown}")


def entry_title(row, index):
    identity = " ｜ ".join(row[name] for name in TEXT_FIELDS[:3] if row[name])
    return f"**{index}. {identity}**"


def entry(row, index, now):
    lines = [entry_title(row, index)]
    if row["最新收件时间"]:
        received = datetime.fromtimestamp(row["最新收件时间"] / 1000, tz=HK)
        days = (now - received).days
        age = f"距今 {days} 天" if days else "距今不足 1 天"
        if days > 7:
            age = f"<font color='red'>{age}</font>"
        lines.append(f"最新邮件：{received:%Y-%m-%d %H:%M}｜{age}")
    lines.append(f"摘要：{row['简要描述']}")
    if row["卡点"]:
        lines.append(row["卡点"])
    return "\n".join(lines)


def div(content):
    return {"tag": "div", "text": {"tag": "lark_md", "content": content}}


def card(title, color, elements):
    return {"config": {"wide_screen_mode": True},
            "header": {"template": color, "title": {"tag": "plain_text", "content": title}},
            "elements": elements}


def progress_url(env):
    parsed = urlsplit(env["LARK_BASE_URL"])
    query = dict(parse_qsl(parsed.query))
    query.pop("view", None)
    query.pop("record", None)
    query["table"] = env["LARK_PROGRESS_TABLE_ID"]
    return urlunsplit(parsed._replace(query=urlencode(query), fragment=""))


def handler_groups(rows):
    groups = {}
    for row in rows:
        groups.setdefault(row["经办人"] or "未分配", []).append(row)
    for handler in sorted(groups, key=lambda name: (name == "未分配", name.casefold(), name)):
        yield handler, groups[handler]


def completed_card(rows, now):
    today = now.astimezone(HK).replace(hour=0, minute=0, second=0, microsecond=0)
    month_start_ms = int(today.replace(day=1).timestamp() * 1000)
    tomorrow_ms = int((today + timedelta(days=1)).timestamp() * 1000)
    completed = [row for row in rows if row.get("状态") == "开户完成"
                 and row["最新收件时间"] and month_start_ms <= row["最新收件时间"] < tomorrow_ms]
    if not completed:
        return None

    elements = []
    for handler, group in handler_groups(completed):
        if elements:
            elements.append({"tag": "hr"})
        elements.append(div(f"**{handler}（{len(group)} 笔）**"))
        items = sorted(group, key=lambda row: row["最新收件时间"], reverse=True)
        for index, row in enumerate(items, 1):
            received = datetime.fromtimestamp(row["最新收件时间"] / 1000, tz=HK)
            elements.append(div(f"{entry_title(row, index)}\n开户成功时间：{received:%Y-%m-%d %H:%M}"))
    return card(f"本月开户完成｜{len(completed)} 笔", "green", elements)


def active_progress(rows):
    return [row for row in rows if row.get("状态") not in ("已关闭", "开户完成")]


def handler_card(handler, rows, now):
    elements = [div(count_line(rows, personal=True))]
    for key, label in zip(BALLS, LABELS):
        items = sorted((row for row in rows if ball(row) == key),
                       key=lambda row: row["最新收件时间"] or 0, reverse=True)
        if items:
            elements.extend([{"tag": "hr"}, div(f"**{label}（{len(items)}）**")])
            elements.extend(div(entry(row, index, now)) for index, row in enumerate(items, 1))
    color = COLORS[int.from_bytes(hashlib.sha256(handler.encode()).digest()[:2], "big") % len(COLORS)]
    return card(f"{handler}｜{len(rows)} 笔进度记录", color, elements)


def build_cards(rows, now, table_url):
    active_rows = active_progress(rows)
    overview = [div(f"表格读取时间：{now:%Y-%m-%d %H:%M:%S}（香港时间）"),
                div(f"**共 {len(active_rows)} 笔进度记录**\n{count_line(active_rows)}"),
                {"tag": "action", "actions": [{"tag": "button", "type": "default",
                 "text": {"tag": "plain_text", "content": "查看开户进度表"}, "url": table_url}]}]
    cards = [card(f"开户跟进晨报｜{now:%Y-%m-%d}", "blue", overview)]
    cards.extend(handler_card(handler, group, now) for handler, group in handler_groups(active_rows))
    completed = completed_card(rows, now)
    if completed is not None:
        cards.append(completed)
    return cards


def build_deliveries(rows, now, table_url, config):
    full_report = build_cards(rows, now, table_url)
    deliveries = {email.strip().casefold(): full_report for email in config["recipients"]}
    active_rows = active_progress(rows)
    for email, handler in config.get("personal_recipients", {}).items():
        handler_key = handler.strip().casefold()
        group = [row for row in active_rows if row["经办人"].casefold() == handler_key]
        deliveries[email.strip().casefold()] = [handler_card(handler, group, now)] if group else []
    return deliveries


def send_cards(env, deliveries):
    http = LarkHTTP(env)
    token = http.send("POST", http.domain + "/open-apis/auth/v3/tenant_access_token/internal",
                      payload={"app_id": env["LARK_APP_ID"], "app_secret": env["LARK_APP_SECRET"]})["tenant_access_token"]
    for recipient, cards in deliveries.items():
        for item in cards:
            result = http.send("POST", http.domain + "/open-apis/im/v1/messages?receive_id_type=email",
                               payload={"receive_id": recipient, "msg_type": "interactive",
                                        "content": json.dumps(item, ensure_ascii=False)},
                               headers={"Authorization": "Bearer " + token})
            print(json.dumps({"recipient": recipient, "message_id": result["data"]["message_id"]}, ensure_ascii=False))
    http.session.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env", type=Path, default=PROJECT / ".env")
    parser.add_argument("--config", type=Path, default=ROOT / "morning_report_config.json")
    args = parser.parse_args()
    env = read_env(args.env)
    config = json.loads(args.config.read_text(encoding="utf-8"))
    rows = read_progress(env)
    deliveries = build_deliveries(rows, datetime.now(HK), progress_url(env), config)
    send_cards(env, deliveries)


if __name__ == "__main__":
    main()
