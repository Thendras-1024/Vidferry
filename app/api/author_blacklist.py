"""当前用户的原作者黑名单 API。"""

from flask import g


@app.route("/author-blacklist", methods=["GET"])
def author_blacklist_list():
    return _json_response(data={"items": list_author_blacklist(g.current_user["id"])})


@app.route("/author-blacklist", methods=["POST"])
def author_blacklist_create():
    payload = request.get_json(silent=True) or {}
    try:
        item = create_author_blacklist_entry(g.current_user["id"], payload.get("authorName"), payload.get("note"))
        return _json_response(201, "黑名单已添加", item, 201)
    except ValueError as exc:
        return _json_response(409 if "已在" in str(exc) else 400, str(exc), None, 409 if "已在" in str(exc) else 400)


@app.route("/author-blacklist/<int:entry_id>", methods=["PATCH"])
def author_blacklist_update(entry_id):
    payload = request.get_json(silent=True) or {}
    try:
        return _json_response(data=update_author_blacklist_entry(g.current_user["id"], entry_id, payload.get("authorName"), payload.get("note")))
    except ValueError as exc:
        return _json_response(409 if "已在" in str(exc) else 400, str(exc), None, 409 if "已在" in str(exc) else 400)
    except LookupError as exc:
        return _json_response(404, str(exc), None, 404)


@app.route("/author-blacklist/<int:entry_id>", methods=["DELETE"])
def author_blacklist_delete(entry_id):
    try:
        return _json_response(data=delete_author_blacklist_entry(g.current_user["id"], entry_id))
    except LookupError as exc:
        return _json_response(404, str(exc), None, 404)
