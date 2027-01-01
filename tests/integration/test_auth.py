"""JWT authentication and user isolation for chat endpoints."""
from datetime import timedelta
from unittest.mock import patch

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.db import ChatSession
from tests.conftest import auth_header, create_test_token


async def _mock_agent(message: str, history: list):
    yield "delta", {"text": "ok"}
    yield "done", {"full_response": "ok"}


def _assert_unauthorized(response) -> None:
    assert response.status_code == 401
    assert response.headers.get("www-authenticate") == "Bearer"


async def _session_count(test_engine) -> int:
    SessionLocal = async_sessionmaker(
        test_engine, class_=AsyncSession, expire_on_commit=False
    )
    async with SessionLocal() as db:
        result = await db.execute(select(ChatSession))
        return len(result.scalars().all())


@pytest.mark.asyncio
async def test_health_is_public(anon_client):
    response = await anon_client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": "Bearer not-a-jwt"},
        {"Authorization": "Bearer "},
        {"Authorization": "Basic abc"},
    ],
)
async def test_chat_endpoints_require_valid_bearer_token(
    anon_client, sample_session_id, headers
):
    stream = await anon_client.post(
        "/api/v1/chat/stream",
        json={"session_id": str(sample_session_id), "message": "Hello"},
        headers=headers,
    )
    history = await anon_client.get(
        f"/api/v1/sessions/{sample_session_id}/history",
        headers=headers,
    )
    delete = await anon_client.delete(
        f"/api/v1/sessions/{sample_session_id}",
        headers=headers,
    )

    _assert_unauthorized(stream)
    _assert_unauthorized(history)
    _assert_unauthorized(delete)


@pytest.mark.asyncio
async def test_expired_token_returns_401(anon_client, sample_session_id, sample_user_id):
    headers = auth_header(sample_user_id, expires_delta=timedelta(seconds=-5))
    response = await anon_client.post(
        "/api/v1/chat/stream",
        json={"session_id": str(sample_session_id), "message": "Hello"},
        headers=headers,
    )
    _assert_unauthorized(response)

    history = await anon_client.get(
        f"/api/v1/sessions/{sample_session_id}/history",
        headers=headers,
    )
    delete = await anon_client.delete(
        f"/api/v1/sessions/{sample_session_id}",
        headers=headers,
    )
    _assert_unauthorized(history)
    _assert_unauthorized(delete)


@pytest.mark.asyncio
async def test_token_signed_with_wrong_secret_returns_401(
    anon_client, sample_session_id, sample_user_id
):
    headers = {
        "Authorization": (
            "Bearer "
            + create_test_token(
                sample_user_id,
                secret="another-jwt-secret-that-is-32chars!",
            )
        )
    }
    response = await anon_client.get(
        f"/api/v1/sessions/{sample_session_id}/history",
        headers=headers,
    )
    _assert_unauthorized(response)


@pytest.mark.asyncio
@pytest.mark.parametrize("missing_claim", ["sub", "exp"])
async def test_missing_required_claim_returns_401(
    anon_client, sample_session_id, sample_user_id, missing_claim
):
    token = create_test_token(sample_user_id, omit_claims=(missing_claim,))
    response = await anon_client.post(
        "/api/v1/chat/stream",
        json={"session_id": str(sample_session_id), "message": "Hello"},
        headers={"Authorization": f"Bearer {token}"},
    )
    _assert_unauthorized(response)


@pytest.mark.asyncio
async def test_non_hs256_token_returns_401(
    anon_client, sample_session_id, sample_user_id
):
    token = create_test_token(sample_user_id, algorithm="HS512")
    response = await anon_client.delete(
        f"/api/v1/sessions/{sample_session_id}",
        headers={"Authorization": f"Bearer {token}"},
    )
    _assert_unauthorized(response)


@pytest.mark.asyncio
@pytest.mark.parametrize("subject", ["", "   ", 123, "u" * 256])
async def test_invalid_sub_claim_returns_401(
    anon_client, sample_session_id, subject
):
    token = create_test_token("placeholder", extra_claims={"sub": subject})
    response = await anon_client.get(
        f"/api/v1/sessions/{sample_session_id}/history",
        headers={"Authorization": f"Bearer {token}"},
    )
    _assert_unauthorized(response)


@pytest.mark.asyncio
async def test_unauthenticated_request_does_not_write_or_call_agent(
    anon_client, test_engine, sample_session_id
):
    with patch("app.services.chat.stream_agent_response") as agent:
        response = await anon_client.post(
            "/api/v1/chat/stream",
            json={"session_id": str(sample_session_id), "message": "Hello"},
        )

    _assert_unauthorized(response)
    agent.assert_not_called()
    assert await _session_count(test_engine) == 0


@pytest.mark.asyncio
async def test_valid_token_allows_chat_history_and_delete_without_user_id(
    client, sample_session_id
):
    with patch("app.services.chat.stream_agent_response", side_effect=_mock_agent):
        created = await client.post(
            "/api/v1/chat/stream",
            json={
                "session_id": str(sample_session_id),
                "message": "Hello",
            },
        )
        assert created.status_code == 200
        _ = created.text

    history = await client.get(f"/api/v1/sessions/{sample_session_id}/history")
    assert history.status_code == 200
    assert [m["content"] for m in history.json()["messages"]] == ["Hello", "ok"]

    deleted = await client.delete(f"/api/v1/sessions/{sample_session_id}")
    assert deleted.status_code == 204

    missing = await client.get(f"/api/v1/sessions/{sample_session_id}/history")
    assert missing.status_code == 404


@pytest.mark.asyncio
async def test_mismatched_user_id_returns_403(
    client, sample_session_id, other_user_id
):
    with patch("app.services.chat.stream_agent_response") as agent:
        stream = await client.post(
            "/api/v1/chat/stream",
            json={
                "session_id": str(sample_session_id),
                "user_id": other_user_id,
                "message": "Hello",
            },
        )
    assert stream.status_code == 403
    agent.assert_not_called()

    history = await client.get(
        f"/api/v1/sessions/{sample_session_id}/history",
        params={"user_id": other_user_id},
    )
    delete = await client.delete(
        f"/api/v1/sessions/{sample_session_id}",
        params={"user_id": other_user_id},
    )
    assert history.status_code == 403
    assert delete.status_code == 403


@pytest.mark.asyncio
async def test_user_cannot_access_another_users_session(
    client, other_auth_headers, sample_session_id
):
    with patch("app.services.chat.stream_agent_response", side_effect=_mock_agent):
        created = await client.post(
            "/api/v1/chat/stream",
            json={"session_id": str(sample_session_id), "message": "Hello"},
        )
        assert created.status_code == 200
        _ = created.text

        stolen = await client.post(
            "/api/v1/chat/stream",
            json={"session_id": str(sample_session_id), "message": "Steal"},
            headers=other_auth_headers,
        )

    history = await client.get(
        f"/api/v1/sessions/{sample_session_id}/history",
        headers=other_auth_headers,
    )
    delete = await client.delete(
        f"/api/v1/sessions/{sample_session_id}",
        headers=other_auth_headers,
    )

    assert stolen.status_code == 404
    assert history.status_code == 404
    assert delete.status_code == 404

    owner_history = await client.get(
        f"/api/v1/sessions/{sample_session_id}/history"
    )
    assert owner_history.status_code == 200


@pytest.mark.asyncio
async def test_openapi_exposes_bearer_authorize_scheme(anon_client):
    response = await anon_client.get("/openapi.json")
    assert response.status_code == 200
    schema = response.json()
    schemes = schema["components"]["securitySchemes"]
    assert any(
        item.get("type") == "http" and item.get("scheme") == "bearer"
        for item in schemes.values()
    )
    stream_security = schema["paths"]["/api/v1/chat/stream"]["post"].get("security")
    health_security = schema["paths"]["/api/v1/health"]["get"].get("security")
    assert stream_security
    assert not health_security
