import secrets
import string

from bson import ObjectId
from flask import Blueprint, abort, flash, g, redirect, render_template, url_for
from pymongo.errors import DuplicateKeyError

from auth import login_required
from db import get_groups_collection, get_users_collection
from forms import CreateHouseholdForm, JoinHouseholdForm


households = Blueprint("households", __name__)


def generate_join_code():
    alphabet = string.ascii_uppercase + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(8))


def get_household_for_user(user_id):
    user_object_id = ObjectId(user_id)
    user = get_users_collection().find_one({"_id": user_object_id})
    if user is None or user.get("group_id") is None:
        return None

    group = get_groups_collection().find_one(
        {"_id": user["group_id"], "members": user_object_id}
    )
    if group is None:
        # Never show household details if the user's membership is inconsistent.
        raise PermissionError("User is not a member of the assigned household")

    members = []
    for member_id in group["members"]:
        member = get_users_collection().find_one({"_id": member_id})
        if member is not None:
            members.append({"username": member["username"]})

    return {
        "name": group["name"],
        "join_code": group["join_code"],
        "members": members,
        "is_owner": group["owner_id"] == user_object_id,
    }


def _user_record():
    return get_users_collection().find_one({"_id": ObjectId(g.user["id"])})


def _already_in_household():
    user = _user_record()
    return user is None or user.get("group_id") is not None


@households.route("/group-setup")
@login_required
def setup():
    if not _already_in_household():
        return render_template(
            "group_setup.html",
            create_form=CreateHouseholdForm(),
            join_form=JoinHouseholdForm(),
        )
    return redirect(url_for("index"))


@households.route("/groups/create", methods=["POST"])
@login_required
def create():
    form = CreateHouseholdForm()
    if not form.validate_on_submit():
        flash("Enter a household name of at most 60 characters.", "error")
        return redirect(url_for("households.setup"))

    user_id = ObjectId(g.user["id"])
    user = get_users_collection().find_one({"_id": user_id})
    if user is None or user.get("group_id") is not None:
        flash("You already belong to a household.", "error")
        return redirect(url_for("index"))

    groups = get_groups_collection()
    group = {
        "name": form.name.data.strip(),
        "owner_id": user_id,
        "join_code": None,
        "members": [user_id],
        "timezone": "America/Los_Angeles",
    }

    for _ in range(5):
        group["join_code"] = generate_join_code()
        try:
            result = groups.insert_one(group)
            break
        except DuplicateKeyError:
            continue
    else:
        flash("Could not generate a unique join code. Please try again.", "error")
        return redirect(url_for("households.setup"))

    update = get_users_collection().update_one(
        {"_id": user_id, "group_id": None}, {"$set": {"group_id": result.inserted_id}}
    )
    if update.matched_count != 1:
        groups.delete_one({"_id": result.inserted_id})
        flash("You already belong to a household.", "error")
        return redirect(url_for("index"))

    flash("Household created.", "success")
    return redirect(url_for("index"))


@households.route("/groups/join", methods=["POST"])
@login_required
def join():
    form = JoinHouseholdForm()
    if not form.validate_on_submit():
        flash("Enter a valid 8-character join code.", "error")
        return redirect(url_for("households.setup"))

    user_id = ObjectId(g.user["id"])
    user = get_users_collection().find_one({"_id": user_id})
    if user is None:
        abort(403)

    join_code = form.join_code.data.strip().upper()
    group = get_groups_collection().find_one({"join_code": join_code})
    if group is None:
        flash("No household was found for that code.", "error")
        return redirect(url_for("households.setup"))

    if user.get("group_id") is not None and user["group_id"] != group["_id"]:
        flash("You already belong to a household.", "error")
        return redirect(url_for("index"))

    # A retry after an interrupted request can finish adding the member safely.
    if user.get("group_id") is None:
        update = get_users_collection().update_one(
            {"_id": user_id, "group_id": None}, {"$set": {"group_id": group["_id"]}}
        )
        if update.matched_count != 1:
            user = get_users_collection().find_one({"_id": user_id})
            if user is None or user.get("group_id") != group["_id"]:
                flash("You already belong to a household.", "error")
                return redirect(url_for("index"))

    membership = get_groups_collection().update_one(
        {"_id": group["_id"]}, {"$addToSet": {"members": user_id}}
    )
    if membership.matched_count != 1:
        get_users_collection().update_one(
            {"_id": user_id, "group_id": group["_id"]}, {"$set": {"group_id": None}}
        )
        flash("That household no longer exists. Try another code.", "error")
        return redirect(url_for("households.setup"))

    flash("You joined the household.", "success")
    return redirect(url_for("index"))
