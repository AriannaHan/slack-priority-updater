import os
import json
from datetime import datetime
from zoneinfo import ZoneInfo
from urllib.request import Request, urlopen


TOKEN = os.environ["SLACK_TOKEN"]
LIST_ID = os.environ["SLACK_LIST_ID"]

TIMEZONE = "America/Detroit"


def slack_api(method, payload):
    request = Request(
        f"https://slack.com/api/{method}",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {TOKEN}",
            "Content-Type": "application/json; charset=utf-8",
        },
        method="POST",
    )

    with urlopen(request) as response:
        result = json.load(response)

    if not result.get("ok"):
        raise RuntimeError(
            f"Slack API error: {result.get('error', 'unknown_error')}"
        )

    return result


# 1. Read Slack List
data = slack_api(
    "slackLists.items.list",
    {
        "list_id": LIST_ID,
        "include_list": True,
        "limit": 5000,
    },
)

items = data.get("items", [])

list_data = data.get("list", {})
list_metadata = list_data.get("list_metadata", {})
schema = list_metadata.get("schema", [])


# 2. Find columns by their exact names
def find_column(column_name):
    for column in schema:
        name = column.get("name", "").strip().lower()

        if name == column_name.strip().lower():
            return column

    raise RuntimeError(
        f"Could not find column: {column_name}"
    )


due_column = find_column("Due Date")
priority_column = find_column("Priority Level")
status_column = find_column("Status")


# 3. Read Select options
def get_select_options(column):
    options = {}

    choices = (
        column
        .get("options", {})
        .get("choices", [])
    )

    for choice in choices:
        label = choice.get("label", "").strip().lower()
        value = choice.get("value")

        if label and value:
            options[label] = value

    return options


priority_options = get_select_options(priority_column)
status_options = get_select_options(status_column)


# Make sure these options exist
for required_priority in ["p0", "p1", "p2"]:
    if required_priority not in priority_options:
        raise RuntimeError(
            f"Priority Level is missing option: {required_priority.upper()}"
        )


if "completed" not in status_options:
    raise RuntimeError(
        "Status is missing the Completed option."
    )


P0 = priority_options["p0"]
P1 = priority_options["p1"]
P2 = priority_options["p2"]

COMPLETED = status_options["completed"]


# 4. Today's date
today = datetime.now(
    ZoneInfo(TIMEZONE)
).date()


updates = []


# 5. Check every List item
for item in items:

    fields = {}

    for field in item.get("fields", []):
        column_id = field.get("column_id")

        if column_id:
            fields[column_id] = field


    # -------------------------
    # Check Status
    # -------------------------

    status_field = fields.get(status_column["id"])

    if status_field:
        current_status = status_field.get("select", [])

        # If Completed, do nothing
        if COMPLETED in current_status:
            continue


    # -------------------------
    # Check Due Date
    # -------------------------

    due_field = fields.get(due_column["id"])

    if not due_field:
        continue

    due_dates = due_field.get("date", [])

    if not due_dates:
        continue


    due_date = datetime.strptime(
        due_dates[0],
        "%Y-%m-%d"
    ).date()


    days_left = (due_date - today).days


    # -------------------------
    # Calculate Priority
    # -------------------------

    if days_left <= 3:
        target_priority = P0

    elif days_left <= 7:
        target_priority = P1

    else:
        target_priority = P2


    # -------------------------
    # Check current Priority
    # -------------------------

    priority_field = fields.get(priority_column["id"])

    if priority_field:
        current_priority = priority_field.get(
            "select",
            []
        )
    else:
        current_priority = []


    # Already correct → skip
    if current_priority == [target_priority]:
        continue


    # Add to update list
    updates.append(
        {
            "row_id": item["id"],
            "column_id": priority_column["id"],
            "select": [target_priority],
        }
    )


# 6. Update Slack
# Slack allows max 100 cells per request
for i in range(0, len(updates), 100):

    batch = updates[i:i + 100]

    slack_api(
        "slackLists.items.update",
        {
            "list_id": LIST_ID,
            "cells": batch,
        },
    )


print(
    f"Success. Updated {len(updates)} item(s)."
)
