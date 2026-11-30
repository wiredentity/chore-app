from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from bson import ObjectId
from bson.errors import InvalidId
from flask import Blueprint, jsonify, request, session

from db import (
    get_activity_collection,
    get_chores_collection,
    get_groups_collection,
    get_users_collection,
)


chores = Blueprint("chores", __name__)
FREQUENCIES = {"weekly", "monthly"}


def _request_context():
    user_id = session.get("user_id")
    if not user_id:
        return None, (jsonify(error="Authentication required"), 401)

    try:
        user_object_id = ObjectId(user_id)
    except (InvalidId, TypeError, ValueError):
        session.clear()
        return None, (jsonify(error="Authentication required"), 401)

    user = get_users_collection().find_one({"_id": user_object_id})
    if user is None:
        session.clear()
        return None, (jsonify(error="Authentication required"), 401)

    group_id = user.get("group_id")
    if group_id is None:
        return None, (jsonify(error="Join or create a household first"), 403)

    group = get_groups_collection().find_one(
        {"_id": group_id, "members": user_object_id}
    )
    if group is None:
        return None, (jsonify(error="Household membership is invalid"), 403)

    return {"user_id": user_object_id, "group": group}, None


def _period_start(frequency, group):
    zone = ZoneInfo(group.get("timezone", "America/Los_Angeles"))
    now = datetime.now(zone)
    if frequency == "weekly":
        period_date = now.date() - timedelta(days=now.weekday())
    else:
        period_date = now.date().replace(day=1)
    local_start = datetime.combine(period_date, time.min, tzinfo=zone)
    return local_start.astimezone(timezone.utc)


def _as_utc(value):
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _refresh_period(chore, group):
    collection = get_chores_collection()
    for _ in range(5):
        current_start = _period_start(chore["frequency"], group)
        old_start = chore.get("period_start")
        try:
            old_utc = _as_utc(old_start) if old_start else None
        except (AttributeError, TypeError, ValueError):
            # Treat a malformed stored period like an uninitialized period.
            old_utc = None
        if old_utc is not None and old_utc >= current_start:
            return chore

        updates = {
            "period_start": current_start,
            "completed": False,
            "completed_at": None,
            "completed_by": [],
        }
        if chore["frequency"] == "weekly" and old_utc is not None:
            zone = ZoneInfo(group.get("timezone", "America/Los_Angeles"))
            old_local_date = old_utc.astimezone(zone).date()
            current_local_date = current_start.astimezone(zone).date()
            weeks_elapsed = max(0, (current_local_date - old_local_date).days // 7)
            members = group["members"]
            if members and weeks_elapsed:
                try:
                    current_index = members.index(chore.get("assigned_to"))
                except ValueError:
                    current_index = -1
                next_index = (current_index + weeks_elapsed) % len(members)
                updates["assigned_to"] = members[next_index]

        result = collection.update_one(
            {
                "_id": chore["_id"],
                "group_id": group["_id"],
                "period_start": old_start,
            },
            {"$set": updates},
        )
        if result.matched_count == 1:
            chore.update(updates)
            return chore

        # Another request may have advanced the period first. Re-read and retry
        # against that value so skipped weeks are still accounted for once.
        latest = collection.find_one({"_id": chore["_id"], "group_id": group["_id"]})
        if latest is None:
            return None
        chore = latest

    return chore


def _period_iso(chore):
    return _as_utc(chore["period_start"]).isoformat()


def _json_body():
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return None, (jsonify(error="Send a JSON object"), 400)
    return body, None


def _find_chore(chore_id, group_id):
    try:
        object_id = ObjectId(chore_id)
    except (InvalidId, TypeError, ValueError):
        return None
    return get_chores_collection().find_one({"_id": object_id, "group_id": group_id})


def _serialize_chore(chore, group):
    member_ids = group["members"]
    users = get_users_collection()
    usernames = {}
    for member_id in member_ids:
        member = users.find_one({"_id": member_id})
        if member:
            usernames[str(member_id)] = member["username"]

    completed_by = [str(member_id) for member_id in chore.get("completed_by", [])]
    assigned_to = chore.get("assigned_to")
    monthly_done = (
        chore["frequency"] == "monthly"
        and bool(member_ids)
        and all(str(member_id) in completed_by for member_id in member_ids)
    )

    return {
        "id": str(chore["_id"]),
        "name": chore["name"],
        "frequency": chore["frequency"],
        "assigned_to": str(assigned_to) if assigned_to else None,
        "assignee_name": usernames.get(str(assigned_to)) if assigned_to else None,
        "completed": chore.get("completed", False),
        "completed_by": completed_by,
        "completed_by_usernames": [usernames[item] for item in completed_by if item in usernames],
        "is_complete": chore.get("completed", False) if chore["frequency"] == "weekly" else monthly_done,
        "period_start": _period_iso(chore),
    }


def _owner_error(context):
    if context["group"].get("owner_id") != context["user_id"]:
        return jsonify(error="Only the household owner can manage chores"), 403
    return None


def _record_activity(context, chore):
    user = get_users_collection().find_one({"_id": context["user_id"]})
    if user is None:
        return
    get_activity_collection().insert_one(
        {
            "group_id": context["group"]["_id"],
            "user_id": context["user_id"],
            "username": user["username"],
            "chore_name": chore["name"],
            "timestamp": datetime.now(timezone.utc),
        }
    )


def _validate_chore_fields(body, context, existing=None):
    name = body.get("name", existing["name"] if existing else "")
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 100:
        return None, (jsonify(error="Chore name must be between 1 and 100 characters"), 400)

    frequency = body.get("frequency", existing["frequency"] if existing else None)
    if not isinstance(frequency, str) or frequency not in FREQUENCIES:
        return None, (jsonify(error="Frequency must be weekly or monthly"), 400)

    assigned_to = None
    if frequency == "weekly":
        raw_assignee = body.get(
            "assigned_to",
            str(existing["assigned_to"]) if existing and existing.get("assigned_to") else None,
        )
        try:
            assigned_to = ObjectId(raw_assignee)
        except (InvalidId, TypeError, ValueError):
            return None, (jsonify(error="Choose a household member for this weekly chore"), 400)
        if assigned_to not in context["group"]["members"]:
            return None, (jsonify(error="Assignee must be a household member"), 400)

    return {
        "name": name.strip(),
        "frequency": frequency,
        "assigned_to": assigned_to,
    }, None


@chores.route("/api/chores", methods=["GET"])
def list_chores():
    context, error = _request_context()
    if error:
        return error

    collection = get_chores_collection()
    items = collection.find({"group_id": context["group"]["_id"]})
    current_items = []
    for item in items:
        current_item = _refresh_period(item, context["group"])
        if current_item is not None:
            current_items.append(current_item)
    return jsonify(
        chores=[_serialize_chore(item, context["group"]) for item in current_items],
        members=[
            {
                "id": str(member_id),
                "username": (get_users_collection().find_one({"_id": member_id}) or {}).get("username", "Unknown"),
            }
            for member_id in context["group"]["members"]
        ],
        is_owner=context["group"].get("owner_id") == context["user_id"],
        current_user_id=str(context["user_id"]),
    )


@chores.route("/api/activity", methods=["GET"])
def list_activity():
    context, error = _request_context()
    if error:
        return error

    events = (
        get_activity_collection()
        .find({"group_id": context["group"]["_id"]})
        .sort("timestamp", -1)
        .limit(1)
    )
    return jsonify(
        activity=[
            {
                "username": event["username"],
                "chore_name": event["chore_name"],
                "timestamp": _as_utc(event["timestamp"]).isoformat(),
            }
            for event in events
        ]
    )


@chores.route("/api/chores", methods=["POST"])
def create_chore():
    context, error = _request_context()
    if error:
        return error
    error = _owner_error(context)
    if error:
        return error
    body, error = _json_body()
    if error:
        return error
    fields, error = _validate_chore_fields(body, context)
    if error:
        return error

    chore = {
        **fields,
        "group_id": context["group"]["_id"],
        "period_start": _period_start(fields["frequency"], context["group"]),
        "completed": False,
        "completed_at": None,
        "completed_by": [],
    }
    result = get_chores_collection().insert_one(chore)
    chore["_id"] = result.inserted_id
    return jsonify(chore=_serialize_chore(chore, context["group"])), 201


@chores.route("/api/chores/<chore_id>", methods=["PATCH"])
def edit_chore(chore_id):
    context, error = _request_context()
    if error:
        return error
    error = _owner_error(context)
    if error:
        return error
    body, error = _json_body()
    if error:
        return error
    chore = _find_chore(chore_id, context["group"]["_id"])
    if chore is None:
        return jsonify(error="Chore not found"), 404
    fields, error = _validate_chore_fields(body, context, chore)
    if error:
        return error

    changed_assignment = fields["assigned_to"] != chore.get("assigned_to")
    changed_frequency = fields["frequency"] != chore["frequency"]
    update = {
        "name": fields["name"],
        "frequency": fields["frequency"],
        "assigned_to": fields["assigned_to"],
    }
    if changed_assignment or changed_frequency:
        update.update(
            completed=False,
            completed_at=None,
            completed_by=[],
            period_start=_period_start(fields["frequency"], context["group"]),
        )
    result = get_chores_collection().update_one(
        {"_id": chore["_id"], "group_id": context["group"]["_id"]}, {"$set": update}
    )
    if result.matched_count != 1:
        return jsonify(error="Chore not found"), 404
    chore.update(update)
    return jsonify(chore=_serialize_chore(chore, context["group"]))


@chores.route("/api/chores/<chore_id>", methods=["DELETE"])
def delete_chore(chore_id):
    context, error = _request_context()
    if error:
        return error
    error = _owner_error(context)
    if error:
        return error
    chore = _find_chore(chore_id, context["group"]["_id"])
    if chore is None:
        return jsonify(error="Chore not found"), 404
    result = get_chores_collection().delete_one(
        {"_id": chore["_id"], "group_id": context["group"]["_id"]}
    )
    if result.deleted_count != 1:
        return jsonify(error="Chore not found"), 404
    return jsonify(deleted=True)


@chores.route("/api/chores/<chore_id>/complete", methods=["PATCH"])
def complete_chore(chore_id):
    context, error = _request_context()
    if error:
        return error
    body, error = _json_body()
    if error:
        return error
    completed = body.get("completed")
    if not isinstance(completed, bool):
        return jsonify(error="completed must be true or false"), 400
    submitted_period = body.get("period_start")
    if not isinstance(submitted_period, str):
        return jsonify(error="period_start is required"), 400

    chore = _find_chore(chore_id, context["group"]["_id"])
    if chore is None:
        return jsonify(error="Chore not found"), 404
    chore = _refresh_period(chore, context["group"])
    if chore is None:
        return jsonify(error="Chore not found"), 404
    if submitted_period != _period_iso(chore):
        return jsonify(error="The chore period changed; refresh and try again"), 409

    collection = get_chores_collection()
    if chore["frequency"] == "weekly":
        if chore.get("assigned_to") != context["user_id"]:
            return jsonify(error="Only the assigned member can complete this weekly chore"), 403
        was_completed = chore.get("completed", False)
        result = collection.update_one(
            {"_id": chore["_id"], "group_id": context["group"]["_id"], "assigned_to": context["user_id"]},
            {"$set": {"completed": completed, "completed_at": datetime.now(timezone.utc) if completed else None}},
        )
        if result.matched_count != 1:
            return jsonify(error="Chore assignment changed; refresh and try again"), 409
        if result.modified_count and completed and not was_completed:
            _record_activity(context, chore)
    else:
        was_completed = context["user_id"] in chore.get("completed_by", [])
        operation = "$addToSet" if completed else "$pull"
        result = collection.update_one(
            {"_id": chore["_id"], "group_id": context["group"]["_id"], "frequency": "monthly"},
            {operation: {"completed_by": context["user_id"]}},
        )
        if result.matched_count != 1:
            return jsonify(error="Chore not found"), 404
        if result.modified_count and completed and not was_completed:
            _record_activity(context, chore)

    updated = _find_chore(chore_id, context["group"]["_id"])
    return jsonify(chore=_serialize_chore(updated, context["group"]))
