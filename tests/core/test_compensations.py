import logging

import pytest

from core.compensations import Compensations


@pytest.mark.asyncio
async def test_compensations_undo_in_reverse_order_even_when_a_step_fails() -> None:
    state = ["channel", "record", "view"]
    events = []
    undo = Compensations(logging.getLogger(__name__))
    undo.defer("remove channel", state.remove, "channel")

    async def fail_removing_record() -> None:
        events.append(tuple(state))
        raise RuntimeError("record removal failed")

    async def stop_view() -> None:
        state.remove("view")

    undo.defer("remove record", fail_removing_record)
    undo.defer("stop view", stop_view)

    assert await undo.rollback() == 1
    assert events == [("channel", "record")]
    assert state == ["record"]
    assert await undo.rollback() == 0
