"""Test with a fake server"""

import asyncio
import contextlib
import logging
import pytest
from datetime import timedelta

from arcam.fmj.utils import cancel_and_wait
from arcam.fmj.codecs import AnswerCodes
from arcam.fmj.commands import CommandCodes
from arcam.fmj.errors import (
    CommandNotRecognised,
    ConnectionFailed,
    InvalidZoneException,
    NotConnectedException,
    UnsupportedZone,
)
from arcam.fmj.client import Client, ClientContext
from arcam.fmj.server import Server, ServerContext
from arcam.fmj.state import State
from arcam.fmj.packets import (
    AmxDuetRequest,
    ResponsePacket,
    read_command,
    write_packet,
)

_LOGGER = logging.getLogger(__name__)

# pylint: disable=redefined-outer-name


@pytest.fixture
async def server(request):
    s = Server("localhost", 8888, "AVR450")
    async with ServerContext(s):
        s.register_handler(
            0x01, CommandCodes.POWER, bytes([0xF0]), lambda **kwargs: bytes([0x00])
        )
        s.register_handler(
            0x01, CommandCodes.VOLUME, bytes([0xF0]), lambda **kwargs: bytes([0x01])
        )
        yield s


@pytest.fixture
async def silent_server(request):
    s = Server("localhost", 8888, "AVR450")

    async def process(reader, writer):
        while True:
            if await reader.read(1) == bytes([]):
                break

    s.process_runner = process
    async with ServerContext(s):
        yield s


@pytest.fixture
async def mute_server(request):
    """Answers the AMX probe, then never replies to anything else."""
    s = Server("localhost", 8888, "AVR450")

    async def process(reader, writer):
        while (packet := await read_command(reader)) is not None:
            if isinstance(packet, AmxDuetRequest):
                await write_packet(writer, s._amxduet)

    s.process_runner = process
    async with ServerContext(s):
        yield s


async def _wait_connected(c: Client, timeout: float = 2.0) -> None:
    async with asyncio.timeout(timeout):
        while not c.connected:
            await asyncio.sleep(0.01)


@pytest.fixture
async def client(request):
    c = Client("localhost", 8888)
    async with ClientContext(c):
        with contextlib.suppress(TimeoutError):
            await _wait_connected(c)
        yield c


@pytest.fixture
async def speedy_client(mocker):
    mocker.patch("arcam.fmj.client._HEARTBEAT_INTERVAL", new=timedelta(seconds=1))
    mocker.patch("arcam.fmj.client._HEARTBEAT_TIMEOUT", new=timedelta(seconds=2))
    mocker.patch("arcam.fmj.client._REQUEST_TIMEOUT", new=timedelta(milliseconds=250))


async def test_power(server, client):
    data = await client.request(0x01, CommandCodes.POWER, bytes([0xF0]))
    assert data == bytes([0x00])


async def test_multiple(server, client):
    data = await asyncio.gather(
        client.request(0x01, CommandCodes.POWER, bytes([0xF0])),
        client.request(0x01, CommandCodes.VOLUME, bytes([0xF0])),
    )
    assert data[0] == bytes([0x00])
    assert data[1] == bytes([0x01])


async def test_invalid_command(server, client):
    with pytest.raises(CommandNotRecognised):
        await client.request(0x01, CommandCodes.from_int(0xFF), bytes([0xF0]))


async def test_state(server, client):
    state = State(client, 0x01)
    await asyncio.gather(*await state.get_update_tasks())
    assert state.get(CommandCodes.POWER) == bytes([0x00])
    assert state.get(CommandCodes.VOLUME) == bytes([0x01])


async def test_request_amxduet(server, client):
    amx = await client.request_amxduet()
    assert amx.device_model == "AVR450"
    assert client.amxduet is amx


async def test_not_connected_until_identified(silent_server, client):
    """A device that doesn't answer the probe is never sent anything else."""
    assert not client.connected
    assert client.amxduet is None
    with pytest.raises(NotConnectedException):
        await client.request(0x01, CommandCodes.POWER, bytes([0xF0]))


async def test_no_heartbeat_before_identified(speedy_client, silent_server, mocker):
    c = Client("localhost", 8888)
    request_raw = mocker.spy(c, "request_raw")
    async with ClientContext(c):
        await asyncio.sleep(1.5)
    sent = {type(call.args[0]).__name__ for call in request_raw.call_args_list}
    assert sent == {"AmxDuetRequest"}


async def test_identified_again_after_reconnect(server):
    c = Client("localhost", 8888)
    async with ClientContext(c):
        await _wait_connected(c)
    async with ClientContext(c):
        assert c.amxduet is not None
        assert not c.connected
        await _wait_connected(c)


async def test_silent_server_request(speedy_client, mute_server, client):
    with pytest.raises(asyncio.TimeoutError):
        await client.request(0x01, CommandCodes.POWER, bytes([0xF0]))


async def test_slow_rc5_command_sent_once(speedy_client, server):
    received = []

    async def process(reader, writer):
        while (packet := await read_command(reader)) is not None:
            if isinstance(packet, AmxDuetRequest):
                await write_packet(writer, server._amxduet)
            elif packet.cc == CommandCodes.SIMULATE_RC5_IR_COMMAND:
                received.append(packet.data)
                await asyncio.sleep(0.4)
                await write_packet(
                    writer,
                    ResponsePacket(
                        packet.zn, packet.cc, AnswerCodes.STATUS_UPDATE, packet.data
                    ),
                )

    server.process_runner = process
    c = Client("localhost", 8888)
    async with ClientContext(c):
        await _wait_connected(c)
        data = bytes([0x10, 0x52])
        assert await c.request(1, CommandCodes.SIMULATE_RC5_IR_COMMAND, data) == data
    assert received == [data]


async def test_unsupported_zone(speedy_client, mute_server, client):
    with pytest.raises(UnsupportedZone):
        await client.request(0x02, CommandCodes.DECODE_MODE_STATUS_2CH, bytes([0xF0]))


async def test_silent_server_disconnect(speedy_client, silent_server):
    from arcam.fmj.client import _HEARTBEAT_TIMEOUT

    c = Client("localhost", 8888)
    async with ClientContext(c):
        await asyncio.sleep(_HEARTBEAT_TIMEOUT.total_seconds() + 0.5)
        connected = c.connected
    assert not connected


async def test_process_runs_update_providers(server):
    """When a State is started before process(), the client's update loop
    drives it via get_update_tasks() until state is populated."""
    c = Client("localhost", 8888)
    state = State(c, 0x01)

    await c.start()
    await state.start()
    try:
        process_task = asyncio.create_task(c.process())
        try:
            async with asyncio.timeout(5):
                while state.get_power() is None or state.get_volume() is None:
                    await asyncio.sleep(0.05)
            assert state.get_power() is False  # bytes([0x00]) → False
            assert state.get_volume() == 0x01
        finally:
            await cancel_and_wait(process_task)
    finally:
        await state.stop()
        await c.stop()


async def test_process_updates_paces_passes(server, monkeypatch):
    """Providers that keep returning tasks must not spin the update loop."""
    interval = timedelta(milliseconds=50)
    monkeypatch.setattr("arcam.fmj.client._UPDATE_IDLE_INTERVAL", interval)

    c = Client("localhost", 8888)
    passes = 0

    async def _noop():
        pass

    async def provider():
        nonlocal passes
        passes += 1
        return [_noop()]

    c.register_update_provider(provider)
    await c.start()
    try:
        process_task = asyncio.create_task(c.process())
        try:
            await asyncio.sleep(interval.total_seconds() * 5)
        finally:
            await cancel_and_wait(process_task)
    finally:
        await c.stop()

    assert 1 <= passes <= 6


async def test_heartbeat_keeps_connection_alive(speedy_client, server):
    """With no providers registered, _process_updates falls back to
    sleeping — the heartbeat task keeps the connection alive past
    _RECEIVE_TIMEOUT."""
    from arcam.fmj.client import _HEARTBEAT_TIMEOUT

    c = Client("localhost", 8888)
    await c.start()
    try:
        process_task = asyncio.create_task(c.process())
        try:
            await asyncio.sleep(_HEARTBEAT_TIMEOUT.total_seconds() + 0.5)
            assert c.connected
        finally:
            await cancel_and_wait(process_task)
    finally:
        await c.stop()


async def test_cancellation(silent_server):
    e = asyncio.Event()
    c = Client("localhost", 8888)

    async def runner():
        await c.start()
        try:
            e.set()
            await c.process()
        finally:
            await c.stop()

    task = asyncio.create_task(runner())
    async with asyncio.timeout(5):
        await e.wait()
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task


async def test_update_raises_when_never_connected():
    state = State(Client("localhost", 8888), 0x01)
    with pytest.raises(NotConnectedException):
        await state.update()


async def test_update_raises_when_connection_drops(server):
    """A disconnect while update() is waiting must raise rather than hang."""
    c = Client("localhost", 8888)
    await c.start()
    state = State(c, 0x01)

    update_task = asyncio.create_task(state.update())
    await asyncio.sleep(0.05)
    assert not update_task.done()

    await c.stop()
    with pytest.raises(NotConnectedException):
        async with asyncio.timeout(2):
            await update_task


async def test_update_raises_when_server_goes_silent(speedy_client, silent_server):
    """A process() teardown (missed pings) must wake a blocked update() with an error."""
    c = Client("localhost", 8888)
    await c.start()
    state = State(c, 0x01)
    await state.start()
    try:
        process_task = asyncio.create_task(c.process())
        try:
            with pytest.raises(NotConnectedException):
                async with asyncio.timeout(5):
                    await state.update()
        finally:
            with pytest.raises(ConnectionFailed):
                await process_task
    finally:
        await state.stop()
        await c.stop()


async def test_update_returns_after_loop_pass(server):
    """update() returns once the provider-driven loop completes a pass."""
    c = Client("localhost", 8888)
    state = State(c, 0x01)
    await c.start()
    await state.start()
    try:
        process_task = asyncio.create_task(c.process())
        try:
            async with asyncio.timeout(5):
                await state.update()
            assert state.get_power() is False
            assert state.get_volume() == 0x01
        finally:
            await cancel_and_wait(process_task)
    finally:
        await state.stop()
        await c.stop()


async def test_invalid_zone_presets_keep_connection(server):
    """A zone rejecting preset queries must not tear down the shared client."""

    def invalid_zone(**kwargs):
        raise InvalidZoneException()

    server.register_handler(
        0x02, CommandCodes.POWER, bytes([0xF0]), lambda **kwargs: bytes([0x01])
    )
    server.register_handler(0x02, CommandCodes.PRESET_DETAIL, None, invalid_zone)

    c = Client("localhost", 8888)
    zone1 = State(c, 0x01)
    zone2 = State(c, 0x02)
    await c.start()
    await zone1.start()
    await zone2.start()
    try:
        process_task = asyncio.create_task(c.process())
        try:
            async with asyncio.timeout(5):
                await asyncio.gather(zone1.update(), zone2.update())
            assert c.connected
            assert zone1.get_volume() == 0x01
            assert zone2.get_power() is True
            assert zone2.get_preset_details() == {}
        finally:
            await cancel_and_wait(process_task)
    finally:
        await zone2.stop()
        await zone1.stop()
        await c.stop()


async def test_amxduet_seed_replaced_by_answer(server):
    c = Client("localhost", 8888, amxduet={"Device-Model": "AVR450", "Device-Revision": "old"})
    async with ClientContext(c):
        await _wait_connected(c)
        assert c.amxduet.device_revision == "x.y.z"


async def test_amxduet_seed_used_when_probe_fails(speedy_client, silent_server):
    c = Client("localhost", 8888, amxduet={"Device-Model": "AVR30"})
    async with ClientContext(c):
        await _wait_connected(c)
        assert c.amxduet.device_model == "AVR30"
