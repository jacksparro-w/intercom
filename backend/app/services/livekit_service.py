from datetime import timedelta
import uuid

from livekit import api as lk_api

from app.core.config import get_settings


def mint_livekit_token(
    *,
    user_id: uuid.UUID,
    display_name: str,
    room_name: str,
    is_admin: bool = False,
    can_publish: bool = True,
    ttl_minutes: int = 30,
) -> str:
    """Mints an authenticated, short-lived LiveKit JWT without exposing API secrets."""
    settings = get_settings()
    grants = lk_api.VideoGrants(
        room_join=True,
        room=room_name,
        can_publish=can_publish,
        can_subscribe=True,
        can_publish_data=True,
        room_admin=is_admin,
    )
    token = (
        lk_api.AccessToken(settings.livekit_api_key, settings.livekit_api_secret)
        .with_identity(str(user_id))
        .with_name(display_name)
        .with_grants(grants)
        .with_ttl(timedelta(minutes=ttl_minutes))
    )
    return token.to_jwt()
