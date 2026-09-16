from app.backend.runtime import create_backend_module


def test_project_skill_catalog_exposes_only_public_metadata():
    backend = create_backend_module()
    loaded = backend.load_skill("project-skill-catalog")
    result = backend.list_project_skills()

    assert loaded["name"] == "project-skill-catalog"
    assert result["readOnly"] is True
    assert result["total"] == len(result["items"])
    assert any(item["name"] == "project-skill-catalog" for item in result["items"])
    assert all(set(item) == {"name", "description"} for item in result["items"])
    assert all("instructions" not in item and "path" not in item for item in result["items"])


def test_skill_catalog_route_is_deterministic_when_orchestration_is_disabled():
    backend = create_backend_module()
    backend.AGENT_INTENT_ORCHESTRATION_ENABLED = False

    expected = [
        ("load_skill", {"name": "project-skill-catalog"}),
        ("list_project_skills", {}),
    ]
    assert backend._select_agent_tools("你有哪些技能？") == expected
    assert backend._select_agent_tools("What skills are available?") == expected


def test_fallback_delta_chunks_preserve_unicode_and_size():
    backend = create_backend_module()
    answer = "你" * 25 + "🌟"
    chunks = backend._agent_fallback_delta_chunks(answer, 24)

    assert "".join(chunks) == answer
    assert all(0 < len(chunk) <= 24 for chunk in chunks)
