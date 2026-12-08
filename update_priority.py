import os
import json
from datetime import date, datetime
from urllib.request import Request, urlopen

TOKEN = os.environ["SLACK_TOKEN"]
LIST_ID = os.environ["SLACK_LIST_ID"]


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


# --------------------------------------------------
# 1. Read the Slack List
# --------------------------------------------------

data = slack_api(
    "slackLists.items.list",
    {
        "list_id": LIST_ID,
        "include_list": True,
        "limit": 5000,
    },
)

items = data.get("items", [])

list_object = data.get("list", {})
metadata = list_object.get("list_metadata", {})
schema = metadata.get("schema", [])

if not schema:
    raise RuntimeError(
        "Could not read List schema. "
        "Check that the token has access to this List."
    )


# --------------------------------------------------
# 2. Find Due Date / Priority / Completed columns
# --------------------------------------------------

due_column = None
priority_column = None
completed_column = None

for column in schema:
    name = column.get("name", "").strip().lower()
    column_type = column.get("type", "")

    if (
        name == "due date"
        or column_type in ("todo_due_date", "due_date")
    ):
        due_column = column

    if name == "priority":
        priority_column = column

    if (
        name == "completed"
        or column_type == "todo_completed"
    ):
        completed_column = column


if not due_column:
    raise RuntimeError("Could not find a Due Date column.")

if not priority_column:
    raise RuntimeError(
        "Could not find a Priority column. "
        "Create a single-select field named exactly 'Priority'."
    )


# --------------------------------------------------
# 3. Find P0 / P1 / P2 option values
# --------------------------------------------------

choices = priority_column.get("options", {}).get("choices", [])

priority_options = {}

for choice in choices:
    label = choice.get("label", "").strip().upper()
    value = choice.get("value")

    if label in ("P0", "P1", "P2"):
        priority_options[label] = value


for required in ("P0", "P1", "P2"):
    if required not in priority_options:
        raise RuntimeError(
            f"Priority field is missing option {required}."
        )


due_column_id = due_column["id"]
priority_column_id = priority_column["id"]

completed_column_id = (
    completed_column["id"]
    if completed_column
    else None
)


# --------------------------------------------------
# 4. Calculate priority for every active item
# --------------------------------------------------

today = date.today()

updates = []

for item in items:

    fields = {
        field.get("column_id"): field
        for field in item.get("fields", [])
        if field.get("column_id")
    }

    # Skip completed items
    if completed_column_id:
        completed_field = fields.get(completed_column_id)

        if completed_field:
            checkbox = completed_field.get("checkbox", [])

            if checkbox and checkbox[0] is True:
                continue

            if completed_field.get("value") is True:
                continue

    # Find Due Date
    due_field = fields.get(due_column_id)

    if not due_field:
        continue

    dates = due_field.get("date", [])

    if not dates:
        continue

    due_date = datetime.strptime(
        dates[0],
        "%Y-%m-%d"
    ).date()

    days_left = (due_date - today).days

    # Priority rules
    if days_left <= 3:
        target_label = "P0"

    elif days_left <= 7:
        target_label = "P1"

    else:
        target_label = "P2"

    target_value = priority_options[target_label]

    # Avoid unnecessary updates
    current_field = fields.get(priority_column_id)
    current_values = (
        current_field.get("select", [])
        if current_field
        else []
    )

    if current_values == [target_value]:
        continue

    updates.append(
        {
            "row_id": item["id"],
            "column_id": priority_column_id,
            "select": [target_value],
        }
    )


# --------------------------------------------------
# 5. Update Slack
# Slack accepts max 100 cells per request
# --------------------------------------------------

for index in range(0, len(updates), 100):

    batch = updates[index:index + 100]

    slack_api(
        "slackLists.items.update",
        {
            "list_id": LIST_ID,
            "cells": batch,
        },
    )


print(
    f"Finished. Updated {len(updates)} "
    f"priority field(s)."
)
