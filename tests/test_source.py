import logging

import pytest
from unittest.mock import MagicMock

from arcam.fmj.client import Client
from arcam.fmj.state import State
from arcam.fmj.codecs import AnswerCodes, SourceCodes
from arcam.fmj.commands import CommandCodes
from arcam.fmj.models import ApiModel
from arcam.fmj.packets import AmxDuetResponse, ResponsePacket
from arcam.fmj.rc5 import RC5CODE_SOURCE


MODEL_FOR_API = {
    ApiModel.API450_SERIES: "AVR450",
    ApiModel.API860_SERIES: "AVR850",
    ApiModel.APIHDA_SERIES: "AVR30",
    ApiModel.APISA_SERIES: "SA30",
    ApiModel.APIPA_SERIES: "PA720",
    ApiModel.APIST_SERIES: "ST60",
}


def make_state(client, zn, api_model):
    state = State(client, zn)
    state.client.amxduet = AmxDuetResponse({"Device-Model": MODEL_FOR_API[api_model]})
    return state


@pytest.mark.parametrize(
    "zn, api_model, source, data",
    [
        (1, ApiModel.API450_SERIES, SourceCodes.AUX, bytes([0x08])),
        (1, ApiModel.API860_SERIES, SourceCodes.AUX, bytes([0x08])),
        (1, ApiModel.APIHDA_SERIES, SourceCodes.AUX, bytes([0x08])),
        (1, ApiModel.APIHDA_SERIES, SourceCodes.UHD, bytes([0x06])),
        (1, ApiModel.APISA_SERIES, SourceCodes.AUX, bytes([0x02])),
        (1, ApiModel.APIST_SERIES, SourceCodes.DIG1, bytes([0x01])),
        (1, ApiModel.APIPA_SERIES, None, bytes([0x02])),
        (2, ApiModel.API450_SERIES, SourceCodes.AUX, bytes([0x08])),
        (2, ApiModel.API860_SERIES, SourceCodes.AUX, bytes([0x08])),
        (2, ApiModel.APIHDA_SERIES, SourceCodes.AUX, bytes([0x08])),
        (2, ApiModel.APIHDA_SERIES, SourceCodes.UHD, bytes([0x06])),
        (2, ApiModel.APISA_SERIES, SourceCodes.AUX, bytes([0x02])),
        (2, ApiModel.APIPA_SERIES, None, bytes([0x02])),
        (2, ApiModel.APIST_SERIES, None, bytes([0x01])),
    ],
)
async def test_get_source(zn, api_model, source, data):
    client = MagicMock(spec=Client, amxduet=None)
    state = make_state(client, zn, api_model)
    state._state[CommandCodes.CURRENT_SOURCE] = data

    assert state.get_source() == source


@pytest.mark.parametrize(
    "zn, api_model, source, ir, data",
    [
        (1, ApiModel.API450_SERIES, SourceCodes.AUX, True, bytes([16, 8])),
        (1, ApiModel.API860_SERIES, SourceCodes.AUX, True, bytes([16, 99])),
        (1, ApiModel.APIHDA_SERIES, SourceCodes.AUX, True, bytes([16, 99])),
        (1, ApiModel.APIHDA_SERIES, SourceCodes.UHD, True, bytes([16, 125])),
        (1, ApiModel.APISA_SERIES, SourceCodes.AUX, False, bytes([0x02])),
        (2, ApiModel.API450_SERIES, SourceCodes.AUX, True, bytes([23, 13])),
        (2, ApiModel.API860_SERIES, SourceCodes.AUX, True, bytes([23, 13])),
        (2, ApiModel.APIHDA_SERIES, SourceCodes.AUX, True, bytes([23, 13])),
        (2, ApiModel.APIHDA_SERIES, SourceCodes.UHD, True, bytes([23, 23])),
        (2, ApiModel.APISA_SERIES, SourceCodes.AUX, False, bytes([0x02])),
    ],
)
async def test_set_source(zn, api_model, source, ir, data):
    client = MagicMock(spec=Client, amxduet=None)
    state = make_state(client, zn, api_model)

    if ir:
        command_code = CommandCodes.SIMULATE_RC5_IR_COMMAND
    else:
        command_code = CommandCodes.CURRENT_SOURCE

    client.request.return_value = ResponsePacket(
        zn,
        command_code,
        AnswerCodes.STATUS_UPDATE,
        bytes([0x01]),
    )

    await state.set_source(source)

    client.request.assert_called_with(zn, command_code, data, 0)


@pytest.mark.parametrize(
    "zn, api_model, source",
    [
        (1, ApiModel.APIPA_SERIES, SourceCodes.AUX),
        (2, ApiModel.APIPA_SERIES, SourceCodes.AUX),
    ],
)
async def test_set_source_invalid(zn, api_model, source):
    client = MagicMock(spec=Client, amxduet=None)
    state = make_state(client, zn, api_model)

    with pytest.raises(ValueError):
        await state.set_source(source)


SA10_SA20_SOURCES = [
    SourceCodes.PHONO,
    SourceCodes.CD,
    SourceCodes.BD,
    SourceCodes.SAT,
    SourceCodes.PVR,
    SourceCodes.AV,
    SourceCodes.AUX,
    SourceCodes.STB,
]

SA750_SOURCES = [
    *SA10_SA20_SOURCES,
    SourceCodes.NET,
    SourceCodes.USB,
    SourceCodes.GAME,
]

SA30_SOURCES = [*SA750_SOURCES, SourceCodes.ARC_ERC]


@pytest.mark.parametrize("zn", [1, 2])
@pytest.mark.parametrize(
    "model, sources",
    [
        ("SA10", SA10_SA20_SOURCES),
        ("SA20", SA10_SA20_SOURCES),
        ("SA30", SA30_SOURCES),
        ("SA750", SA750_SOURCES),
    ],
)
def test_get_source_list_sa_series(zn, model, sources):
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, zn)
    state.client.amxduet = AmxDuetResponse({"Device-Model": model})

    assert state.get_source_list() == sources


def test_get_source_list_unknown_model():
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)

    assert state.get_source_list() == list(
        RC5CODE_SOURCE[(ApiModel.API450_SERIES, 1)]
    )


@pytest.mark.parametrize("model", ["SA10", "SA20"])
@pytest.mark.parametrize(
    "source",
    [SourceCodes.NET, SourceCodes.USB, SourceCodes.GAME, SourceCodes.ARC_ERC],
)
async def test_set_source_missing_on_model(model, source):
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    state.client.amxduet = AmxDuetResponse({"Device-Model": model})

    with pytest.raises(ValueError):
        await state.set_source(source)

    client.request.assert_not_called()


async def test_set_source_sa750_no_arc():
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    state.client.amxduet = AmxDuetResponse({"Device-Model": "SA750"})

    with pytest.raises(ValueError):
        await state.set_source(SourceCodes.ARC_ERC)

    client.request.assert_not_called()


async def test_set_source_sa20_available():
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    state.client.amxduet = AmxDuetResponse({"Device-Model": "SA20"})
    client.request.return_value = ResponsePacket(
        1, CommandCodes.CURRENT_SOURCE, AnswerCodes.STATUS_UPDATE, bytes([0x06])
    )

    await state.set_source(SourceCodes.CD)

    client.request.assert_called_with(
        1, CommandCodes.CURRENT_SOURCE, bytes([0x06]), 0
    )
