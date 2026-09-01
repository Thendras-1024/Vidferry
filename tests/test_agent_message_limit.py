import pytest

from app.backend.runtime import create_backend_module


def test_agent_message_limit_applies_to_routes_and_orchestrator():
    backend = create_backend_module("test_agent_message_limit")
    accepted = "问" * 1000
    rejected = "问" * 1001
    run_agent_chat = backend.run_agent_chat
    run_agent_chat_stream = backend.run_agent_chat_stream
    backend.run_agent_chat = lambda message, **_kwargs: {"sessionId": "session-1", "answer": message}
    backend.run_agent_chat_stream = lambda _message, **_kwargs: iter(["event: result\ndata: {}\n\n"])

    with backend.app.test_request_context("/agents/chat", method="POST", json={"message": accepted}):
        response, status = backend.agent_chat()
        assert status == 200
        assert response.get_json()["data"]["answer"] == accepted

    with backend.app.test_request_context("/agents/chat", method="POST", json={"message": rejected}):
        response, status = backend.agent_chat()
        assert status == 400
        assert "1000" in response.get_json()["msg"]

    with backend.app.test_request_context("/agents/chat/stream", method="POST", json={"message": rejected}):
        response, status = backend.agent_chat_stream()
        assert status == 400
        assert "1000" in response.get_json()["msg"]

    assert backend.validate_agent_chat_message(accepted) == accepted
    with pytest.raises(ValueError, match="1000"):
        run_agent_chat(rejected)
    with pytest.raises(ValueError, match="1000"):
        next(run_agent_chat_stream(rejected))
