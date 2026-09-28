from contextlib import contextmanager

from app.backend.runtime import create_backend_module


def _make_memory_db():
    state = {
        "jobs": {},
        "items": {},
        "titles": [],
    }

    class Cursor:
        def __init__(self):
            self.rows = []
            self.rowcount = 0

        def execute(self, sql, params=()):
            normalized = " ".join(sql.split()).lower()
            self.rows = []
            self.rowcount = 0

            if normalized.startswith("insert into youtube_url_import_jobs"):
                job_id, owner_user_id, group_id, group_name, requested, message, source, created_at, updated_at = params
                state["jobs"][job_id] = {
                    "id": job_id,
                    "owner_user_id": owner_user_id,
                    "group_id": group_id,
                    "group_name_snapshot": group_name,
                    "requested": requested,
                    "found": 0,
                    "created_count": 0,
                    "duplicate_count": 0,
                    "failed_count": 0,
                    "blacklisted_count": 0,
                    "status": "queued",
                    "message": message,
                    "source": source,
                    "created_at": created_at,
                    "started_at": None,
                    "finished_at": None,
                    "updated_at": updated_at,
                }
                self.rowcount = 1
                return self

            if normalized.startswith("insert into youtube_url_import_job_items"):
                if len(params) == 4:
                    job_id, ordinal, url, created_at = params
                    video_id = ""
                    title = ""
                    author_name = ""
                    decision = "queued"
                    error = ""
                else:
                    job_id, ordinal, url, video_id, title, author_name, decision, error, created_at = params
                state["items"][(job_id, int(ordinal))] = {
                    "id": len(state["items"]) + 1,
                    "job_id": job_id,
                    "ordinal": int(ordinal),
                    "url": url,
                    "video_id": video_id,
                    "title": title,
                    "author_name": author_name,
                    "decision": decision,
                    "error": error,
                    "created_at": created_at,
                }
                self.rowcount = 1
                return self

            if normalized.startswith("select * from youtube_url_import_jobs where id = %s and owner_user_id = %s"):
                job_id, owner_user_id = params
                job = state["jobs"].get(job_id)
                if job and int(job["owner_user_id"]) == int(owner_user_id):
                    self.rows = [dict(job)]
                return self

            if normalized.startswith("select * from youtube_url_import_jobs where id = %s"):
                (job_id,) = params
                job = state["jobs"].get(job_id)
                if job:
                    self.rows = [dict(job)]
                return self

            if normalized.startswith("select * from youtube_url_import_job_items where job_id = %s order by ordinal asc, id asc"):
                (job_id,) = params
                self.rows = [
                    dict(item)
                    for (_job_id, _ordinal), item in sorted(state["items"].items(), key=lambda pair: pair[0][1])
                    if _job_id == job_id
                ]
                return self

            if normalized.startswith("select ordinal, url from youtube_url_import_job_items where job_id = %s order by ordinal asc, id asc"):
                (job_id,) = params
                self.rows = [
                    {"ordinal": item["ordinal"], "url": item["url"]}
                    for (_job_id, _ordinal), item in sorted(state["items"].items(), key=lambda pair: pair[0][1])
                    if _job_id == job_id
                ]
                return self

            if normalized.startswith("update youtube_url_import_job_items"):
                url, video_id, title, author_name, decision, error, job_id, ordinal = params
                item = state["items"].get((job_id, int(ordinal)))
                if item:
                    item.update(
                        {
                            "url": url,
                            "video_id": video_id,
                            "title": title,
                            "author_name": author_name,
                            "decision": decision,
                            "error": error,
                        }
                    )
                    self.rowcount = 1
                return self

            if normalized.startswith("update youtube_url_import_jobs") and "set status = 'running'" in normalized:
                message, started_at, updated_at, job_id = params
                job = state["jobs"].get(job_id)
                if job and job["status"] == "queued":
                    job.update({"status": "running", "message": message, "started_at": started_at, "updated_at": updated_at})
                    self.rowcount = 1
                return self

            if normalized.startswith("update youtube_url_import_jobs") and "set found = found + 1" in normalized:
                created_delta, duplicate_delta, failed_delta, blacklisted_delta, message, updated_at, job_id = params
                job = state["jobs"].get(job_id)
                if job:
                    job["found"] += 1
                    job["created_count"] += int(created_delta)
                    job["duplicate_count"] += int(duplicate_delta)
                    job["failed_count"] += int(failed_delta)
                    job["blacklisted_count"] += int(blacklisted_delta)
                    job["message"] = message
                    job["updated_at"] = updated_at
                    self.rowcount = 1
                return self

            if normalized.startswith("update youtube_url_import_jobs"):
                values = list(params)
                job_id = values[-1]
                job = state["jobs"].get(job_id)
                if job:
                    for key, value in zip([part.split(" = ")[0] for part in normalized.split("set ", 1)[1].split(" where ", 1)[0].split(", ")], values[:-1]):
                        job[key] = value
                    self.rowcount = 1
                return self

            if normalized.startswith("select title from youtube_videos"):
                self.rows = [{"title": title} for title in state["titles"]]
                return self

            raise AssertionError(f"unexpected sql: {sql}")

        def fetchone(self):
            return self.rows[0] if self.rows else None

        def fetchall(self):
            return list(self.rows)

    class Connection:
        def __init__(self):
            self.cursor_instance = Cursor()

        def cursor(self):
            return self.cursor_instance

        def execute(self, sql, params=()):
            return self.cursor_instance.execute(sql, params)

        def commit(self):
            return None

        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

    @contextmanager
    def connect(**_kwargs):
        yield Connection()

    return state, connect


def test_travel_preset_query_prefers_saved_titles_and_defaults_when_empty(monkeypatch):
    backend = create_backend_module("test_youtube_research_presets_backend")
    state, connect = _make_memory_db()
    state["titles"] = [
        "China travel vlog documentary",
        "China technology cars phones drones robots",
    ]
    monkeypatch.setattr(backend, "init_youtube_video_table", lambda: None)
    monkeypatch.setattr(backend, "_db_connect", connect)

    query = backend.build_youtube_search_preset_query("travel_china", 7, None)
    assert query.split()[0] == "china"
    assert query != "china travel vlog"

    state["titles"] = []
    assert backend.build_youtube_search_preset_query("travel_china", 7, None) == "china travel vlog"


def test_batch_import_job_persists_items_and_updates_each_result(monkeypatch):
    backend = create_backend_module("test_youtube_research_batch_backend")
    state, connect = _make_memory_db()
    state["titles"] = []
    monkeypatch.setattr(backend, "init_youtube_video_table", lambda: None)
    monkeypatch.setattr(backend, "_db_connect", connect)
    monkeypatch.setattr(backend, "_resolve_youtube_group", lambda _cursor, owner_user_id, group_id=None: {"id": 11, "name": "未分类"})
    def validate(url):
        if not str(url).startswith("http"):
            raise ValueError("无效的 YouTube 链接")
        return url

    monkeypatch.setattr(backend, "_validate_youtube_url", validate)
    monkeypatch.setattr(
        backend,
        "_import_youtube_video_by_url",
        lambda url, quick_metadata=True: {"id": url.rsplit("/", 1)[-1], "title": f"title:{url.rsplit('/', 1)[-1]}"},
    )

    def fake_save_one(video, _source, _owner_user_id, job_created_at="", group_id=None):
        if video["id"] == "dup":
            return {"decision": "duplicate", "item": {**video, "groupId": group_id}}
        return {"decision": "created", "item": {**video, "groupId": group_id}}

    monkeypatch.setattr(backend, "save_one_youtube_video", fake_save_one)

    job = backend.create_youtube_url_import_job(
        {"urlsText": "https://youtu.be/one\nhttps://youtu.be/dup\nbad-url"},
        7,
        11,
    )
    assert job["requested"] == 3
    assert len(job["items"]) == 3
    assert [item["decision"] for item in job["items"]] == ["queued", "queued", "queued"]

    finished = backend.run_youtube_url_import_job(job["jobId"])
    assert finished["found"] == 3
    assert finished["created"] == 1
    assert finished["duplicate"] == 1
    assert finished["failed"] == 1
    assert [item["decision"] for item in finished["items"]] == ["created", "duplicate", "failed"]
    assert finished["items"][2]["error"]


def test_video_group_summary_includes_active_history_and_total_counts():
    backend = create_backend_module("test_youtube_research_group_summary_backend")

    group = backend._row_to_youtube_video_group(
        {
            "id": 3,
            "name": "旅行",
            "description": "记录旅行素材",
            "is_default": 0,
            "video_count": 7,
            "active_video_count": 4,
            "history_video_count": 3,
            "total_video_count": 7,
        }
    )

    assert group["videoCount"] == 7
    assert group["description"] == "记录旅行素材"
    assert group["activeVideoCount"] == 4
    assert group["historyVideoCount"] == 3
    assert group["totalVideoCount"] == 7
