"""Plan one reviewed callback on the official BotFather's private menu."""

from __future__ import annotations

from typing import Any, cast

from pydantic import BaseModel, Field

from ..context import OperationContext
from ..errors import InvalidInput, PlanPreconditionFailed
from ..plans import Plan
from ..render import quote_for_review
from ..safety import Capability
from ._common import require_peer
from ._serialize import BOTFATHER_ID, menu_version, safe_message_text
from .write import (
    MAX_MESSAGE_ID,
    WriteInput,
    _create,
    _register,
    open_writer,
    reference,
    require_planning_profile,
)


class BotFatherClick(WriteInput):
    account: str = Field(min_length=1, description="Explicit account label.")
    message_id: int = Field(gt=0, le=MAX_MESSAGE_ID, description="BotFather menu message id.")
    button_text: str = Field(min_length=1, max_length=128, description="Exact visible caption.")
    menu_version: str = Field(pattern=r"^[a-p]{64}$", description="Version from chat read.")


async def inspect_choice(
    ctx: OperationContext, client: Any, p: BotFatherClick
) -> tuple[int, Any, Any]:
    action = "botfather.click"
    require_planning_profile(ctx, Capability.SEND, action=action)
    entity = await client.get_entity("@BotFather")
    chat = reference(entity, target=BOTFATHER_ID)
    if chat.ref.peer_id != BOTFATHER_ID or not getattr(entity, "bot", False):
        raise InvalidInput("Expected the official BotFather")
    for capability in (Capability.READ_DM, Capability.SEND):
        require_peer(ctx, capability, chat.ref, action=action)
    messages = await client.get_messages(entity, ids=[p.message_id])
    if not messages or messages[0] is None:
        raise PlanPreconditionFailed("BotFather message is no longer available")
    msg = messages[0]
    if (
        msg.id != p.message_id
        or msg.chat_id != BOTFATHER_ID
        or msg.sender_id != BOTFATHER_ID
        or menu_version(msg) != p.menu_version
    ):
        raise PlanPreconditionFailed("BotFather menu changed. Read it again before planning.")
    matches = [b for row in msg.buttons or [] for b in row if b.text == p.button_text]
    if len(matches) != 1 or getattr(matches[0], "data", None) is None:
        raise InvalidInput("Expected one uniquely named callback button")
    return int((await client.get_me()).id), msg, matches[0]


async def plan_click(ctx: OperationContext, params: BaseModel) -> Plan:
    p = cast(BotFatherClick, params)
    require_planning_profile(ctx, Capability.SEND, action="botfather.click")
    async with open_writer(ctx, p.account) as (label, client):
        owner, msg, _ = await inspect_choice(ctx, client, p)
    return await _create(
        ctx,
        operation="botfather.click",
        account=label,
        params=p,
        preconditions={"account_id": owner},
        summary=(
            f"Press {quote_for_review(p.button_text, limit=128)} as {label} "
            f"in @BotFather message {p.message_id}. This may change a bot immediately.\n"
            f"{quote_for_review(safe_message_text(msg) or '', limit=500)}"
        ),
    )


BOTFATHER_CLICK = _register(
    name="botfather.click",
    cli=("botfather", "click"),
    plan_tool="telegram_plan_botfather_click",
    summary="Plan one callback button press in the official BotFather chat.",
    description="Reads the current menu. Only a person applying the plan can press the button.",
    input_model=BotFatherClick,
    capability=Capability.SEND,
    planner=plan_click,
)
