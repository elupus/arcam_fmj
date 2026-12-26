import asyncio
import pytest
from unittest.mock import MagicMock
from arcam.fmj.client import Client
from arcam.fmj.state import State, _get_scaled_negative, _set_scaled
from arcam.fmj.codecs import (
    AnswerCodes,
    BluetoothAudioStatus,
    CompressionMode,
    DecodeMode2CH,
    DecodeModeMCH,
    DisplayBrightness,
    DolbyAudioMode,
    HdmiOutput,
    ImaxEnhancedMode,
    IncomingAudioConfig,
    IncomingAudioFormat,
    NetworkPlaybackStatus,
    NowPlayingEncoder,
    NowPlayingInfo,
    RoomEqMode,
    SAVE_RESTORE_CONFIRMATION,
    SaveRestoreSubCommand,
    SourceCodes,
    VideoSelection,
)
from arcam.fmj.commands import CommandCodes, CommandFlags, POWER_WRITE_SUPPORTED
from arcam.fmj.errors import CommandInvalidAtThisTime, UnsupportedCommand
from arcam.fmj.models import ApiModel
from arcam.fmj.packets import AmxDuetResponse, ResponsePacket
from arcam.fmj.rc5 import (
    RC5CODE_BASS,
    RC5CODE_DISPLAY_BRIGHTNESS,
    RC5CODE_HDMI_OUTPUT,
    RC5CODE_NAVIGATION,
    RC5CODE_PLAYBACK,
    RC5CODE_TOGGLE,
    RC5CodeNavigation,
    RC5CodePlayback,
    RC5CodeToggle,
)

# Representative model per family, so a test can seed a State whose _api_model
# derives from a real device-model string the way the running library does.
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


TEST_PARAMS = [
    (1, ApiModel.API450_SERIES),
    (1, ApiModel.API860_SERIES),
    (1, ApiModel.APIHDA_SERIES),
    (1, ApiModel.APISA_SERIES),
    (1, ApiModel.APIPA_SERIES),
    (1, ApiModel.APIST_SERIES),
    (2, ApiModel.API450_SERIES),
    (2, ApiModel.API860_SERIES),
    (2, ApiModel.APIHDA_SERIES),
    (2, ApiModel.APISA_SERIES),
    (2, ApiModel.APIPA_SERIES),
]

# zn, api_model, power
PARAMS_TO_RC5COMMAND = {
    (1, ApiModel.API450_SERIES, True): bytes([16, 123]),
    (1, ApiModel.API450_SERIES, False): bytes([16, 124]),
    (1, ApiModel.API860_SERIES, True): bytes([16, 123]),
    (1, ApiModel.API860_SERIES, False): bytes([16, 124]),
    (1, ApiModel.APIHDA_SERIES, True): bytes([16, 123]),
    (1, ApiModel.APIHDA_SERIES, False): bytes([16, 124]),
    (1, ApiModel.APISA_SERIES, True): bytes([16, 123]),
    (1, ApiModel.APISA_SERIES, False): bytes([16, 124]),
    (2, ApiModel.API450_SERIES, True): bytes([23, 123]),
    (2, ApiModel.API450_SERIES, False): bytes([23, 124]),
    (2, ApiModel.API860_SERIES, True): bytes([23, 123]),
    (2, ApiModel.API860_SERIES, False): bytes([23, 124]),
    (2, ApiModel.APIHDA_SERIES, True): bytes([23, 123]),
    (2, ApiModel.APIHDA_SERIES, False): bytes([23, 124]),
    (2, ApiModel.APISA_SERIES, True): bytes([16, 123]),
    (2, ApiModel.APISA_SERIES, False): bytes([16, 124]),
}


@pytest.mark.parametrize("zn, api_model", TEST_PARAMS)
async def test_power_on(zn, api_model):
    client = MagicMock(spec=Client, amxduet=None)
    state = make_state(client, zn, api_model)
    response = ResponsePacket(
        zn,
        CommandCodes.SIMULATE_RC5_IR_COMMAND,
        AnswerCodes.STATUS_UPDATE,
        bytes([0x01]),
    )
    client.request.return_value = response
    await state.set_power(True)
    if api_model in POWER_WRITE_SUPPORTED:
        client.request.assert_called_with(zn, CommandCodes.POWER, bytes([0x01]), 0)
    else:
        # zn, api_model, power
        code = PARAMS_TO_RC5COMMAND[zn, api_model, True]
        client.request.assert_called_with(
            zn, CommandCodes.SIMULATE_RC5_IR_COMMAND, code, 0)


@pytest.mark.parametrize("zn, api_model", TEST_PARAMS)
async def test_power_off(zn, api_model):
    client = MagicMock(spec=Client, amxduet=None)
    state = make_state(client, zn, api_model)

    assert state.get_power() is None
    await state.set_power(False)
    if api_model in POWER_WRITE_SUPPORTED:
        client.request.assert_called_with(zn, CommandCodes.POWER, bytes([0x00]), 0)
    else:
        # zn, api_model, power
        code = PARAMS_TO_RC5COMMAND[zn, api_model, False]
        client.request.assert_called_with(zn, CommandCodes.SIMULATE_RC5_IR_COMMAND, code)
    assert state.get_power() is False


# --- Scaled value encoding ---


def test_get_scaled_negative_none_input():
    assert _get_scaled_negative(None, -12.0, 12.0, 1.0) is None


@pytest.mark.parametrize("data", [b"", bytes(2)])
def test_get_scaled_negative_invalid_length(data):
    assert _get_scaled_negative(data, -12.0, 12.0, 1.0) is None


def test_get_scaled_negative_zero():
    assert _get_scaled_negative(bytes([0x00]), -12.0, 12.0, 1.0) == 0.0


@pytest.mark.parametrize("byte_val, expected", [
    (1, 1.0),
    (6, 6.0),
    (12, 12.0),
])
def test_get_scaled_negative_positive(byte_val, expected):
    assert _get_scaled_negative(bytes([byte_val]), -12.0, 12.0, 1.0) == expected


@pytest.mark.parametrize("byte_val, expected", [
    (0x81, -1.0),
    (0x86, -6.0),
    (0x8C, -12.0),
])
def test_get_scaled_negative_negative(byte_val, expected):
    assert _get_scaled_negative(bytes([byte_val]), -12.0, 12.0, 1.0) == expected


def test_get_scaled_negative_out_of_range():
    assert _get_scaled_negative(bytes([13]), -12.0, 12.0, 1.0) is None
    assert _get_scaled_negative(bytes([0x80]), -12.0, 12.0, 1.0) is None
    assert _get_scaled_negative(bytes([0x8D]), -12.0, 12.0, 1.0) is None


def test_get_scaled_negative_fractional_scale():
    """With subwoofer trim params (scale=0.5), byte_val=1 should mean 0.5 dB."""
    assert _get_scaled_negative(bytes([1]), -10.0, 10.0, 0.5) == 0.5


def test_set_scaled():
    assert _set_scaled(6.0, -12.0, 12.0, 1.0) == 6


# --- Volume ---


def test_get_volume_none():
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    assert state.get_volume() is None


def test_get_volume():
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    state._state[CommandCodes.VOLUME] = bytes([50])
    assert state.get_volume() == 50


@pytest.mark.parametrize("data", [b"", bytes(2)])
@pytest.mark.parametrize(
    "command,getter",
    [
        (CommandCodes.VOLUME, State.get_volume),
        (CommandCodes.POWER, State.get_power),
        (CommandCodes.MENU, State.get_menu),
        (CommandCodes.MUTE, State.get_mute),
        (CommandCodes.HEADPHONES, State.get_headphones),
        (CommandCodes.DISPLAY_INFORMATION_TYPE, State.get_display_info_type),
        (CommandCodes.DECODE_MODE_STATUS_2CH, State.get_decode_mode_2ch),
        (CommandCodes.DECODE_MODE_STATUS_MCH, State.get_decode_mode_mch),
        (CommandCodes.ROOM_EQUALIZATION, State.get_room_equalization),
        (CommandCodes.DOLBY_AUDIO, State.get_dolby_audio),
        (CommandCodes.COMPRESSION, State.get_compression),
        (CommandCodes.IMAX_ENHANCED, State.get_imax_enhanced),
        (CommandCodes.VIDEO_SELECTION, State.get_video_selection),
        (CommandCodes.TUNER_PRESET, State.get_tuner_preset),
        (CommandCodes.NETWORK_PLAYBACK_STATUS, State.get_network_playback_status),
        (CommandCodes.INCOMING_AUDIO_SAMPLE_RATE, State.get_incoming_audio_sample_rate),
    ],
)
def test_scalar_getter_invalid_length(data, command, getter):
    state = State(MagicMock(spec=Client, amxduet=None), 1)
    state._state[command] = data
    assert getter(state) is None


# --- Mute ---


def test_get_mute_none():
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    assert state.get_mute() is None


@pytest.mark.parametrize("byte_val, expected", [
    (0x00, True),   # 0 = muted
    (0x01, False),  # 1 = unmuted
])
def test_get_mute(byte_val, expected):
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    state._state[CommandCodes.MUTE] = bytes([byte_val])
    assert state.get_mute() == expected


async def test_set_mute_write_supported():
    """SA/PA/ST series use direct MUTE command."""
    client = MagicMock(spec=Client, amxduet=None)
    state = make_state(client, 1, ApiModel.APISA_SERIES)
    await state.set_mute(True)
    client.request.assert_called_with(1, CommandCodes.MUTE, bytes([0x00]), 0)


async def test_set_mute_rc5():
    """450/860/HDA series use RC5 IR command for mute."""
    client = MagicMock(spec=Client, amxduet=None)
    state = make_state(client, 1, ApiModel.API450_SERIES)
    await state.set_mute(True)
    client.request.assert_called_with(
        1, CommandCodes.SIMULATE_RC5_IR_COMMAND, bytes([16, 119]), 0)


# --- Decode mode ---


@pytest.mark.parametrize("fmt, expected", [
    (IncomingAudioFormat.PCM, True),
    (IncomingAudioFormat.ANALOGUE_DIRECT, True),
    (IncomingAudioFormat.UNDETECTED, True),
    (IncomingAudioFormat.DOLBY_DIGITAL, False),
    (IncomingAudioFormat.DTS, False),
])
def test_get_2ch(fmt, expected):
    client = MagicMock(spec=Client, amxduet=None)
    state = make_state(client, 1, ApiModel.APIHDA_SERIES)
    state._state[CommandCodes.INCOMING_AUDIO_FORMAT] = bytes([fmt, 0x02])
    assert state.get_2ch() == expected


def test_get_2ch_no_audio():
    """No audio format data defaults to 2ch."""
    client = MagicMock(spec=Client, amxduet=None)
    state = make_state(client, 1, ApiModel.APIHDA_SERIES)
    assert state.get_2ch() is True


@pytest.mark.parametrize("data", [b"", bytes(1), bytes(3)])
def test_get_incoming_audio_format_invalid_length(data):
    state = make_state(MagicMock(spec=Client, amxduet=None), 1, ApiModel.APIHDA_SERIES)
    state._state[CommandCodes.INCOMING_AUDIO_FORMAT] = data
    assert state.get_incoming_audio_format() == (None, None)


# --- Listener routing ---


def test_listen_status_update():
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    state._listen(ResponsePacket(1, CommandCodes.VOLUME, AnswerCodes.STATUS_UPDATE, bytes([42])))
    assert state.get_volume() == 42


def test_listen_ignores_other_zone():
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    state._listen(ResponsePacket(2, CommandCodes.VOLUME, AnswerCodes.STATUS_UPDATE, bytes([42])))
    assert state.get_volume() is None


def test_listen_clears_on_error():
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    state._state[CommandCodes.VOLUME] = bytes([42])
    state._listen(ResponsePacket(1, CommandCodes.VOLUME, AnswerCodes.COMMAND_NOT_RECOGNISED, b""))
    assert state.get_volume() is None


def test_client_amxduet():
    client = MagicMock(spec=Client)
    client.amxduet = AmxDuetResponse({"Device-Model": "AV860", "Device-Revision": "1.2.3"})
    state = State(client, 1)
    assert state.model == "AV860"
    assert state.revision == "1.2.3"
    assert state._api_model == ApiModel.API860_SERIES


def test_amxduet_resolves_api_model_for_every_zone():
    """The client's AMX response resolves _api_model on every zone sharing it."""
    client = MagicMock(spec=Client)
    client.amxduet = AmxDuetResponse({"Device-Model": "AV41"})
    z1, z2 = State(client, 1), State(client, 2)
    assert z1.model == z2.model == "AV41"
    assert z1._api_model == z2._api_model == ApiModel.APIHDA_SERIES


# --- Save/Restore Settings (0x06) ---


async def test_save_settings_default_pin():
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    await state.save_settings()
    client.request.assert_called_with(
        1, CommandCodes.SAVE_RESTORE_COPY_OF_SETTINGS,
        bytes([SaveRestoreSubCommand.SAVE, *SAVE_RESTORE_CONFIRMATION, 0x01, 0x02, 0x03, 0x04]), 0)


async def test_restore_settings_default_pin():
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    await state.restore_settings()
    client.request.assert_called_with(
        1, CommandCodes.SAVE_RESTORE_COPY_OF_SETTINGS,
        bytes([SaveRestoreSubCommand.RESTORE, *SAVE_RESTORE_CONFIRMATION, 0x01, 0x02, 0x03, 0x04]), 0)


async def test_save_settings_custom_pin():
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    await state.save_settings(pin=(9, 8, 7, 6))
    client.request.assert_called_with(
        1, CommandCodes.SAVE_RESTORE_COPY_OF_SETTINGS,
        bytes([SaveRestoreSubCommand.SAVE, *SAVE_RESTORE_CONFIRMATION, 0x09, 0x08, 0x07, 0x06]), 0)


# --- Headphones (0x02) ---


def test_get_headphones_none():
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    assert state.get_headphones() is None


@pytest.mark.parametrize("byte_val, expected", [
    (0x00, False),
    (0x01, True),
])
def test_get_headphones(byte_val, expected):
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    state._state[CommandCodes.HEADPHONES] = bytes([byte_val])
    assert state.get_headphones() == expected


# --- Display Information Type (0x09) ---


def test_get_display_info_type_none():
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    assert state.get_display_info_type() is None


def test_get_display_info_type():
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    state._state[CommandCodes.DISPLAY_INFORMATION_TYPE] = bytes([0x02])
    assert state.get_display_info_type() == 2


async def test_set_display_info_type():
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    await state.set_display_info_type(0x03)
    client.request.assert_called_with(
        1, CommandCodes.DISPLAY_INFORMATION_TYPE, bytes([0x03]), 0)


async def test_set_display_info_type_cycle():
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    await state.set_display_info_type(0xE0)
    client.request.assert_called_with(
        1, CommandCodes.DISPLAY_INFORMATION_TYPE, bytes([0xE0]), 0)


# --- Lipsync Delay (0x40) ---


def test_get_lipsync_delay_none():
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    assert state.get_lipsync_delay() is None


@pytest.mark.parametrize("byte_val, expected", [
    (0x00, 0.0),
    (0x0A, 50.0),
    (0x32, 250.0),
])
def test_get_lipsync_delay(byte_val, expected):
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    state._state[CommandCodes.LIPSYNC_DELAY] = bytes([byte_val])
    assert state.get_lipsync_delay() == expected


@pytest.mark.parametrize("value, expected_byte", [
    (0, 0),
    (50, 0x0A),
    (250, 0x32),
])
async def test_set_lipsync_delay(value, expected_byte):
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    await state.set_lipsync_delay(value)
    client.request.assert_called_with(1, CommandCodes.LIPSYNC_DELAY, bytes([expected_byte]), 0)


# --- Subwoofer Trim (0x3F) ---


def test_get_subwoofer_trim_none():
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    assert state.get_subwoofer_trim() is None


@pytest.mark.parametrize("byte_val, expected", [
    (0x00, 0.0),
    (0x02, 1.0),
    (0x14, 10.0),
    (0x81, -0.5),
    (0x82, -1.0),
    (0x94, -10.0),
])
def test_get_subwoofer_trim(byte_val, expected):
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    state._state[CommandCodes.SUBWOOFER_TRIM] = bytes([byte_val])
    assert state.get_subwoofer_trim() == expected


@pytest.mark.parametrize("value, expected_byte", [
    (0.0, 0),
    (1.0, 2),
    (10.0, 0x14),
    (-1.0, 0x82),
    (-10.0, 0x94),
])
async def test_set_subwoofer_trim(value, expected_byte):
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    await state.set_subwoofer_trim(value)
    client.request.assert_called_with(1, CommandCodes.SUBWOOFER_TRIM, bytes([expected_byte]), 0)


# --- Sub Stereo Trim (0x45) ---


def test_get_sub_stereo_trim_none():
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    assert state.get_sub_stereo_trim() is None


@pytest.mark.parametrize("byte_val, expected", [
    (0x00, 0.0),
    (0x81, -0.5),
    (0x84, -2.0),
    (0x94, -10.0),
])
def test_get_sub_stereo_trim(byte_val, expected):
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    state._state[CommandCodes.SUB_STEREO_TRIM] = bytes([byte_val])
    assert state.get_sub_stereo_trim() == expected


@pytest.mark.parametrize("value, expected_byte", [
    (0.0, 0),
    (-0.5, 0x81),
    (-2.0, 0x84),
    (-10.0, 0x94),
])
async def test_set_sub_stereo_trim(value, expected_byte):
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    await state.set_sub_stereo_trim(value)
    client.request.assert_called_with(1, CommandCodes.SUB_STEREO_TRIM, bytes([expected_byte]), 0)


# --- Treble Equalization (0x35) ---


def test_get_treble_equalization_none():
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    assert state.get_treble_equalization() is None


@pytest.mark.parametrize("byte_val, expected", [
    (0x00, 0.0),
    (0x06, 6.0),
    (0x0C, 12.0),
    (0x81, -1.0),
    (0x8C, -12.0),
])
def test_get_treble_equalization(byte_val, expected):
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    state._state[CommandCodes.TREBLE_EQUALIZATION] = bytes([byte_val])
    assert state.get_treble_equalization() == expected


@pytest.mark.parametrize("value, expected_byte", [
    (0.0, 0),
    (6.0, 6),
    (-6.0, 0x86),
])
async def test_set_treble_equalization(value, expected_byte):
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    await state.set_treble_equalization(value)
    client.request.assert_called_with(1, CommandCodes.TREBLE_EQUALIZATION, bytes([expected_byte]), 0)


# --- Bass Equalization (0x36) ---


def test_get_bass_equalization_none():
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    assert state.get_bass_equalization() is None


@pytest.mark.parametrize("byte_val, expected", [
    (0x00, 0.0),
    (0x06, 6.0),
    (0x0C, 12.0),
    (0x81, -1.0),
    (0x8C, -12.0),
])
def test_get_bass_equalization(byte_val, expected):
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    state._state[CommandCodes.BASS_EQUALIZATION] = bytes([byte_val])
    assert state.get_bass_equalization() == expected


@pytest.mark.parametrize("value, expected_byte", [
    (0.0, 0),
    (6.0, 6),
    (-6.0, 0x86),
    (12.0, 12),
    (-12.0, 0x8C),
])
async def test_set_bass_equalization(value, expected_byte):
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    await state.set_bass_equalization(value)
    client.request.assert_called_with(1, CommandCodes.BASS_EQUALIZATION, bytes([expected_byte]), 0)


# --- Room EQ (0x37) ---


def test_get_room_equalization_none():
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    assert state.get_room_equalization() is None


@pytest.mark.parametrize("byte_val, expected", [
    (0x00, RoomEqMode.OFF),
    (0x01, RoomEqMode.EQ1),
    (0x02, RoomEqMode.EQ2),
    (0x03, RoomEqMode.EQ3),
])
def test_get_room_equalization(byte_val, expected):
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    state._state[CommandCodes.ROOM_EQUALIZATION] = bytes([byte_val])
    assert state.get_room_equalization() == expected


@pytest.mark.parametrize("mode, expected_byte", [
    (RoomEqMode.OFF, 0x00),
    (RoomEqMode.EQ1, 0x01),
    (RoomEqMode.EQ2, 0x02),
    (RoomEqMode.EQ3, 0x03),
])
async def test_set_room_equalization(mode, expected_byte):
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    await state.set_room_equalization(mode)
    client.request.assert_called_with(1, CommandCodes.ROOM_EQUALIZATION, bytes([expected_byte]), 0)


# --- Room EQ Names (0x34) ---


def test_get_room_eq_names_none():
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    assert state.get_room_eq_names() is None


def test_get_room_eq_names():
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    name1 = b"Living Room\x00\x00\x00\x00\x00\x00\x00\x00\x00"
    name2 = b"Flat\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00"
    state._state[CommandCodes.ROOM_EQ_NAMES] = name1 + name2
    names = state.get_room_eq_names()
    assert names == ["Living Room", "Flat"]


# --- Dolby Audio (0x38) ---


def test_get_dolby_audio_none():
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    assert state.get_dolby_audio() is None


@pytest.mark.parametrize("byte_val, expected", [
    (0x00, DolbyAudioMode.OFF),
    (0x01, DolbyAudioMode.MOVIE),
    (0x02, DolbyAudioMode.MUSIC),
    (0x03, DolbyAudioMode.NIGHT),
])
def test_get_dolby_audio(byte_val, expected):
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    state._state[CommandCodes.DOLBY_AUDIO] = bytes([byte_val])
    assert state.get_dolby_audio() == expected


async def test_set_dolby_audio():
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    await state.set_dolby_audio(DolbyAudioMode.NIGHT)
    client.request.assert_called_with(1, CommandCodes.DOLBY_AUDIO, bytes([0x03]), 0)


# --- Balance (0x3B) ---


def test_get_balance_none():
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    assert state.get_balance() is None


@pytest.mark.parametrize("byte_val, expected", [
    (0x00, 0.0),
    (0x03, 3.0),
    (0x06, 6.0),
    (0x81, -1.0),
    (0x83, -3.0),
    (0x86, -6.0),
])
def test_get_balance(byte_val, expected):
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    state._state[CommandCodes.BALANCE] = bytes([byte_val])
    assert state.get_balance() == expected


@pytest.mark.parametrize("value, expected_byte", [
    (0.0, 0),
    (3.0, 3),
    (-3.0, 0x83),
    (6.0, 6),
    (-6.0, 0x86),
])
async def test_set_balance(value, expected_byte):
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    await state.set_balance(value)
    client.request.assert_called_with(1, CommandCodes.BALANCE, bytes([expected_byte]), 0)


# --- Compression (0x41) ---


def test_get_compression_none():
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    assert state.get_compression() is None


@pytest.mark.parametrize("byte_val, expected", [
    (0x00, CompressionMode.OFF),
    (0x01, CompressionMode.MEDIUM),
    (0x02, CompressionMode.HIGH),
])
def test_get_compression(byte_val, expected):
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    state._state[CommandCodes.COMPRESSION] = bytes([byte_val])
    assert state.get_compression() == expected


async def test_set_compression():
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    await state.set_compression(CompressionMode.HIGH)
    client.request.assert_called_with(1, CommandCodes.COMPRESSION, bytes([0x02]), 0)


# --- IMAX Enhanced (0x0C) ---


def test_get_imax_enhanced_none():
    client = MagicMock(spec=Client, amxduet=None)
    state = make_state(client, 1, ApiModel.APIHDA_SERIES)
    assert state.get_imax_enhanced() is None


@pytest.mark.parametrize("byte_val, expected", [
    (0x00, ImaxEnhancedMode.OFF),
    (0x01, ImaxEnhancedMode.ON),
    (0x02, ImaxEnhancedMode.AUTO),
])
def test_get_imax_enhanced(byte_val, expected):
    client = MagicMock(spec=Client, amxduet=None)
    state = make_state(client, 1, ApiModel.APIHDA_SERIES)
    state._state[CommandCodes.IMAX_ENHANCED] = bytes([byte_val])
    assert state.get_imax_enhanced() == expected


@pytest.mark.parametrize("mode, expected_byte", [
    (ImaxEnhancedMode.OFF, 0xF3),
    (ImaxEnhancedMode.ON, 0xF2),
    (ImaxEnhancedMode.AUTO, 0xF1),
])
async def test_set_imax_enhanced(mode, expected_byte):
    """Set values are asymmetric: OFF->0xF3, ON->0xF2, AUTO->0xF1."""
    client = MagicMock(spec=Client, amxduet=None)
    state = make_state(client, 1, ApiModel.APIHDA_SERIES)
    await state.set_imax_enhanced(mode)
    client.request.assert_called_with(
        1, CommandCodes.IMAX_ENHANCED, bytes([expected_byte]), 0)


# --- Network Playback Status (0x1C) ---


def test_get_network_playback_status_none():
    client = MagicMock(spec=Client, amxduet=None)
    state = make_state(client, 1, ApiModel.APIHDA_SERIES)
    assert state.get_network_playback_status() is None


@pytest.mark.parametrize("byte_val, expected", [
    (0x00, NetworkPlaybackStatus.STOPPED),
    (0x01, NetworkPlaybackStatus.TRANSITIONING),
    (0x02, NetworkPlaybackStatus.PLAYING),
    (0x03, NetworkPlaybackStatus.PAUSED),
])
def test_get_network_playback_status(byte_val, expected):
    client = MagicMock(spec=Client, amxduet=None)
    state = make_state(client, 1, ApiModel.APIHDA_SERIES)
    state._state[CommandCodes.NETWORK_PLAYBACK_STATUS] = bytes([byte_val])
    assert state.get_network_playback_status() == expected


# --- Now Playing Info (0x64) ---


def test_get_now_playing_none():
    client = MagicMock(spec=Client, amxduet=None)
    state = make_state(client, 1, ApiModel.APIHDA_SERIES)
    assert state.get_now_playing() is None


def test_get_now_playing():
    client = MagicMock(spec=Client, amxduet=None)
    state = make_state(client, 1, ApiModel.APIHDA_SERIES)
    state._now_playing = NowPlayingInfo(
        track="Bohemian Rhapsody",
        artist="Queen",
        album="A Night at the Opera",
        encoder=NowPlayingEncoder.FLAC,
        sample_rate=44100,
    )
    info = state.get_now_playing()
    assert info.track == "Bohemian Rhapsody"
    assert info.artist == "Queen"
    assert info.album == "A Night at the Opera"
    assert info.encoder == NowPlayingEncoder.FLAC
    assert info.sample_rate == 44100


@pytest.mark.parametrize("data", [b"", bytes(2)])
async def test_update_now_playing_invalid_sample_rate_and_encoder(data):
    client = MagicMock(spec=Client, amxduet=None)
    client.connected = True
    client.request.return_value = data
    state = make_state(client, 1, ApiModel.APIHDA_SERIES)
    state._state[CommandCodes.CURRENT_SOURCE] = SourceCodes.NET.to_bytes(
        state._api_model, state.zn
    )
    state._updated.set()

    await asyncio.gather(*await state.get_update_tasks())

    info = state.get_now_playing()
    assert info is not None
    assert info.sample_rate is None
    assert info.encoder is None


# --- Bluetooth Status (0x50) ---


def test_get_bluetooth_status_none():
    client = MagicMock(spec=Client, amxduet=None)
    state = make_state(client, 1, ApiModel.APIHDA_SERIES)
    status, track = state.get_bluetooth_status()
    assert status is None
    assert track is None


def test_get_bluetooth_status_empty():
    client = MagicMock(spec=Client, amxduet=None)
    state = make_state(client, 1, ApiModel.APIHDA_SERIES)
    state._state[CommandCodes.BLUETOOTH_STATUS] = b""
    assert state.get_bluetooth_status() == (None, None)


def test_get_bluetooth_status_no_connection():
    client = MagicMock(spec=Client, amxduet=None)
    state = make_state(client, 1, ApiModel.APIHDA_SERIES)
    state._state[CommandCodes.BLUETOOTH_STATUS] = bytes([0x00])
    status, track = state.get_bluetooth_status()
    assert status == BluetoothAudioStatus.NO_CONNECTION
    assert track == ""


def test_get_bluetooth_status_playing_with_track():
    client = MagicMock(spec=Client, amxduet=None)
    state = make_state(client, 1, ApiModel.APIHDA_SERIES)
    state._state[CommandCodes.BLUETOOTH_STATUS] = bytes([0x03]) + b"My Song"
    status, track = state.get_bluetooth_status()
    assert status == BluetoothAudioStatus.PLAYING_AAC
    assert track == "My Song"


# --- RC5 typed tables ---


async def test_send_playback():
    client = MagicMock(spec=Client, amxduet=None)
    state = make_state(client, 1, ApiModel.APIHDA_SERIES)
    await state.send_playback(RC5CodePlayback.PLAY)
    client.request.assert_called_with(
        1, CommandCodes.SIMULATE_RC5_IR_COMMAND, bytes([0x10, 0x35]), 0)


async def test_send_navigation():
    client = MagicMock(spec=Client, amxduet=None)
    state = make_state(client, 1, ApiModel.APIHDA_SERIES)
    await state.send_navigation(RC5CodeNavigation.UP)
    client.request.assert_called_with(
        1, CommandCodes.SIMULATE_RC5_IR_COMMAND, bytes([0x10, 0x56]), 0)


async def test_send_toggle():
    client = MagicMock(spec=Client, amxduet=None)
    state = make_state(client, 1, ApiModel.APIHDA_SERIES)
    await state.send_toggle(RC5CodeToggle.RADIO)
    client.request.assert_called_with(
        1, CommandCodes.SIMULATE_RC5_IR_COMMAND, bytes([0x10, 0x5B]), 0)


async def test_send_playback_unsupported_model():
    """PA series has no playback."""
    client = MagicMock(spec=Client, amxduet=None)
    state = make_state(client, 1, ApiModel.APIPA_SERIES)
    with pytest.raises(ValueError):
        await state.send_playback(RC5CodePlayback.PLAY)
    client.request.assert_not_called()


async def test_send_playback_unsupported_code():
    """SA series lacks playback codes."""
    client = MagicMock(spec=Client, amxduet=None)
    state = make_state(client, 1, ApiModel.APISA_SERIES)
    with pytest.raises(ValueError):
        await state.send_playback(RC5CodePlayback.PLAY)
    client.request.assert_not_called()


@pytest.mark.parametrize("table", [
    RC5CODE_NAVIGATION, RC5CODE_PLAYBACK, RC5CODE_TOGGLE,
])
def test_rc5_table_entries_are_valid(table):
    """All table entries should map to 2-byte RC5 commands."""
    for key, codes in table.items():
        for code, data in codes.items():
            assert len(data) == 2, f"Bad data for {key} {code}: {data!r}"


@pytest.mark.parametrize("model", [
    ApiModel.API450_SERIES,
    ApiModel.API860_SERIES,
    ApiModel.APIHDA_SERIES,
])
def test_rc5_avr_has_navigation(model):
    """AVR series should all have navigation codes."""
    table = RC5CODE_NAVIGATION[(model, 1)]
    for code in [RC5CodeNavigation.UP, RC5CodeNavigation.DOWN,
                 RC5CodeNavigation.LEFT, RC5CodeNavigation.RIGHT,
                 RC5CodeNavigation.OK, RC5CodeNavigation.MENU]:
        assert code in table


# --- Bool-keyed RC5 tables ---


async def test_inc_bass_equalization():
    client = MagicMock(spec=Client, amxduet=None)
    state = make_state(client, 1, ApiModel.APIHDA_SERIES)
    await state.inc_bass_equalization()
    client.request.assert_called_with(
        1, CommandCodes.SIMULATE_RC5_IR_COMMAND, bytes([0x10, 0x2C]), 0)


async def test_dec_bass_equalization():
    client = MagicMock(spec=Client, amxduet=None)
    state = make_state(client, 1, ApiModel.APIHDA_SERIES)
    await state.dec_bass_equalization()
    client.request.assert_called_with(
        1, CommandCodes.SIMULATE_RC5_IR_COMMAND, bytes([0x10, 0x38]), 0)


async def test_inc_bass_equalization_unsupported():
    """SA series has no bass RC5 codes."""
    client = MagicMock(spec=Client, amxduet=None)
    state = make_state(client, 1, ApiModel.APISA_SERIES)
    with pytest.raises(ValueError):
        await state.inc_bass_equalization()


def test_rc5_bass_table_entries_are_valid():
    for key, codes in RC5CODE_BASS.items():
        for direction, data in codes.items():
            assert isinstance(direction, bool)
            assert len(data) == 2


# --- Enum-keyed RC5 tables ---


async def test_set_display_brightness():
    client = MagicMock(spec=Client, amxduet=None)
    state = make_state(client, 1, ApiModel.APIHDA_SERIES)
    await state.set_display_brightness(DisplayBrightness.L2)
    client.request.assert_called_with(
        1, CommandCodes.SIMULATE_RC5_IR_COMMAND, bytes([0x10, 0x23]), 0)


async def test_set_hdmi_output():
    client = MagicMock(spec=Client, amxduet=None)
    state = make_state(client, 1, ApiModel.APIHDA_SERIES)
    await state.set_hdmi_output(HdmiOutput.OUT_1_2)
    client.request.assert_called_with(
        1, CommandCodes.SIMULATE_RC5_IR_COMMAND, bytes([0x10, 0x4B]), 0)


async def test_set_hdmi_output_unsupported():
    """450 series has no HDMI output codes."""
    client = MagicMock(spec=Client, amxduet=None)
    state = make_state(client, 1, ApiModel.API450_SERIES)
    with pytest.raises(ValueError):
        await state.set_hdmi_output(HdmiOutput.OUT_1)


def test_rc5_display_brightness_table_entries_are_valid():
    for key, codes in RC5CODE_DISPLAY_BRIGHTNESS.items():
        for level, data in codes.items():
            assert isinstance(level, DisplayBrightness)
            assert len(data) == 2


def test_rc5_hdmi_output_table_entries_are_valid():
    for key, codes in RC5CODE_HDMI_OUTPUT.items():
        for output, data in codes.items():
            assert isinstance(output, HdmiOutput)
            assert len(data) == 2


async def test_set_direct_mode():
    client = MagicMock(spec=Client, amxduet=None)
    state = make_state(client, 1, ApiModel.APIHDA_SERIES)
    await state.set_direct_mode(True)
    client.request.assert_called_with(
        1, CommandCodes.SIMULATE_RC5_IR_COMMAND, bytes([0x10, 0x4E]), 0)
    await state.set_direct_mode(False)
    client.request.assert_called_with(
        1, CommandCodes.SIMULATE_RC5_IR_COMMAND, bytes([0x10, 0x4F]), 0)


# --- Command support checking ---


def test_is_command_supported_universal():
    """Commands with version=None are always supported."""
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    state.client.amxduet = AmxDuetResponse({"Device-Model": "SA30"})
    assert state._is_command_supported(CommandCodes.POWER) is True
    assert state._is_command_supported(CommandCodes.VOLUME) is True


def test_is_command_supported_matching_model():
    """Commands with version set are supported when model is in the set."""
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    state.client.amxduet = AmxDuetResponse({"Device-Model": "AVR30"})
    # IMAX_ENHANCED has version=APIVERSION_IMAX_SERIES which includes AVR30
    assert state._is_command_supported(CommandCodes.IMAX_ENHANCED) is True
    # BLUETOOTH_STATUS has version=APIVERSION_HDA_SERIES which includes AVR30
    assert state._is_command_supported(CommandCodes.BLUETOOTH_STATUS) is True


def test_is_command_supported_non_matching_model():
    """Commands with version set are NOT supported when model is not in the set."""
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    state.client.amxduet = AmxDuetResponse({"Device-Model": "SA30"})
    # IMAX_ENHANCED is not supported on SA series
    assert state._is_command_supported(CommandCodes.IMAX_ENHANCED) is False
    # BLUETOOTH_STATUS is HDA-only
    assert state._is_command_supported(CommandCodes.BLUETOOTH_STATUS) is False
    # VIDEO_SELECTION is PRE_HDA_AVR only
    assert state._is_command_supported(CommandCodes.VIDEO_SELECTION) is False


def test_is_command_supported_no_model_is_permissive():
    """When model is unknown, version-restricted commands are allowed."""
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    # No AMX discovery yet, model is None
    assert state.model is None
    assert state._is_command_supported(CommandCodes.IMAX_ENHANCED) is True


def test_is_command_supported_runtime_blocklist():
    """Commands in the runtime blocklist are not supported regardless of version."""
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    state.client.amxduet = AmxDuetResponse({"Device-Model": "AVR30"})
    assert state._is_command_supported(CommandCodes.VOLUME) is True
    state._unsupported_commands.add(CommandCodes.VOLUME)
    assert state._is_command_supported(CommandCodes.VOLUME) is False


def test_require_command_raises_for_unsupported():
    """_require_command raises UnsupportedCommand for unsupported commands."""
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    state.client.amxduet = AmxDuetResponse({"Device-Model": "SA30"})
    with pytest.raises(UnsupportedCommand) as exc_info:
        state._require_command(CommandCodes.IMAX_ENHANCED)
    assert exc_info.value.cc == CommandCodes.IMAX_ENHANCED
    assert exc_info.value.model == "SA30"


def test_require_command_passes_for_supported():
    """_require_command does not raise for supported commands."""
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    state.client.amxduet = AmxDuetResponse({"Device-Model": "AVR30"})
    state._require_command(CommandCodes.POWER)  # should not raise
    state._require_command(CommandCodes.IMAX_ENHANCED)  # should not raise


def test_require_command_raises_for_runtime_blocked():
    """_require_command raises for commands blocked at runtime."""
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    state._unsupported_commands.add(CommandCodes.VOLUME)
    with pytest.raises(UnsupportedCommand):
        state._require_command(CommandCodes.VOLUME)


async def test_setter_raises_for_unsupported_command():
    """Setter methods raise UnsupportedCommand when the command is not supported."""
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    state.client.amxduet = AmxDuetResponse({"Device-Model": "SA30"})
    with pytest.raises(UnsupportedCommand):
        await state.set_imax_enhanced(ImaxEnhancedMode.AUTO)
    client.request.assert_not_called()


async def test_setter_raises_for_runtime_blocked_command():
    """Setter methods raise UnsupportedCommand for runtime-blocked commands."""
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    state._unsupported_commands.add(CommandCodes.VOLUME)
    with pytest.raises(UnsupportedCommand):
        await state.set_volume(50)
    client.request.assert_not_called()


async def test_update_skips_unsupported_commands():
    """update() should not request commands that are not supported by the device."""
    from arcam.fmj.errors import CommandInvalidAtThisTime

    client = MagicMock(spec=Client, amxduet=None)
    client.connected = True
    # Make all requests raise so we purely test which commands are attempted
    client.request.side_effect = CommandInvalidAtThisTime()
    state = State(client, 1)
    state.client.amxduet = AmxDuetResponse({"Device-Model": "SA30"})

    await asyncio.gather(*await state.get_update_tasks())
    requested_commands = [call.args[1] for call in client.request.call_args_list]
    # These commands have version restrictions that exclude SA30
    assert CommandCodes.IMAX_ENHANCED not in requested_commands
    assert CommandCodes.BLUETOOTH_STATUS not in requested_commands
    assert CommandCodes.VIDEO_SELECTION not in requested_commands
    # But universal commands like POWER should still be requested
    assert CommandCodes.POWER in requested_commands


async def test_update_presets_ignores_empty_payload():
    client = MagicMock(spec=Client, amxduet=None)
    client.connected = True
    client.request.return_value = b""
    state = make_state(client, 1, ApiModel.APIHDA_SERIES)
    state._state[CommandCodes.CURRENT_SOURCE] = SourceCodes.FM.to_bytes(
        state._api_model, state.zn
    )

    await asyncio.gather(*await state.get_update_tasks())

    assert state._presets == {}


async def test_update_records_command_not_recognised():
    """update() should record COMMAND_NOT_RECOGNISED in the runtime blocklist."""
    from arcam.fmj.errors import CommandNotRecognised

    client = MagicMock(spec=Client, amxduet=None)
    client.connected = True
    client.request.side_effect = CommandNotRecognised(cc=CommandCodes.MENU)
    state = State(client, 1)
    state.client.amxduet = AmxDuetResponse({"Device-Model": "AVR450"})

    assert CommandCodes.MENU not in state._unsupported_commands
    await asyncio.gather(*await state.get_update_tasks())
    assert CommandCodes.MENU in state._unsupported_commands


# --- Video Selection (0x0A) ---


async def test_set_video_selection():
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    await state.set_video_selection(VideoSelection.SAT)
    client.request.assert_called_with(1, CommandCodes.VIDEO_SELECTION, bytes([0x01]), 0)


# --- Update conditions / _should_update -----------------------------------

def _state_at_source(source: SourceCodes) -> State:
    """Helper: a fresh State with CURRENT_SOURCE seeded to `source`."""
    client = MagicMock(spec=Client, amxduet=None)
    state = State(client, 1)
    state._state[CommandCodes.CURRENT_SOURCE] = source.to_bytes(
        state._api_model, state._zn,
    )
    return state


def test_should_update_no_update_flag():
    """Commands without the UPDATE flag are never polled."""
    state = State(MagicMock(spec=Client, amxduet=None), 1)
    assert not (CommandCodes.RESTORE_FACTORY_DEFAULT.flags & CommandFlags.UPDATE)
    assert state._should_update(CommandCodes.RESTORE_FACTORY_DEFAULT) is False


def test_should_update_pushed_first_pass_polls_even_if_known():
    """Pushed CCs are polled during the initial pass regardless of cache."""
    state = State(MagicMock(spec=Client, amxduet=None), 1)
    state._state[CommandCodes.POWER] = bytes([1])
    assert state._updated.is_set() is False
    assert state._should_update(CommandCodes.POWER) is True


def test_should_update_pushed_skipped_after_first_pass():
    state = State(MagicMock(spec=Client, amxduet=None), 1)
    state._updated.set()
    assert CommandCodes.POWER not in state._state
    assert state._should_update(CommandCodes.POWER) is False


def test_should_update_not_pushed_always_polls():
    state = _state_at_source(SourceCodes.NET)
    state._updated.set()
    # NETWORK_PLAYBACK_STATUS is NOT_PUSHED, sources={NET, USB, NET_USB}
    assert state._should_update(CommandCodes.NETWORK_PLAYBACK_STATUS) is True


def test_should_update_sources_no_match():
    state = _state_at_source(SourceCodes.CD)
    assert state._should_update(CommandCodes.NETWORK_PLAYBACK_STATUS) is False


def test_should_update_sources_match():
    state = _state_at_source(SourceCodes.NET)
    assert state._should_update(CommandCodes.NETWORK_PLAYBACK_STATUS) is True


def test_should_update_sources_unknown_is_permissive():
    """When source isn't yet known, fetch source-gated CCs anyway."""
    state = State(MagicMock(spec=Client, amxduet=None), 1)
    assert state.get_source() is None
    assert state._should_update(CommandCodes.NETWORK_PLAYBACK_STATUS) is True


def test_should_update_zone_2_requires_zone_support():
    """Commands without ZONE_SUPPORT are skipped on zone 2 even if eligible."""
    client = MagicMock(spec=Client, amxduet=None)
    state = make_state(client, 2, ApiModel.API450_SERIES)
    # MUTE has ZONE_SUPPORT — ok
    assert state._should_update(CommandCodes.MUTE) is True
    # INCOMING_AUDIO_FORMAT has no ZONE_SUPPORT
    assert state._should_update(CommandCodes.INCOMING_AUDIO_FORMAT) is False


@pytest.mark.parametrize(
    ("model", "expected"),
    [
        ("AVR450", True),
        ("AVR30", True),
        ("SA30", False),
        ("PA720", False),
        (None, True),
    ],
)
def test_should_update_zone_2_requires_zone2_model(model, expected):
    """Zone 2 is only polled on models that have a second zone."""
    client = MagicMock(spec=Client, amxduet=None)
    if model:
        client.amxduet = AmxDuetResponse({"Device-Model": model})
    state = State(client, 2)
    assert state._should_update(CommandCodes.MUTE) is expected


async def test_update_zone_2_polls_when_amxduet_times_out():
    """If AMX identification times out, zone 2 still runs its initial pass, so
    pushed values are queried instead of waiting for unsolicited updates."""
    client = MagicMock(spec=Client, amxduet=None)
    client.connected = True
    client.request_amxduet.side_effect = TimeoutError()
    client.request.side_effect = CommandInvalidAtThisTime()
    state = State(client, 2)

    await asyncio.gather(*await state.get_update_tasks())

    requested = [call.args[1] for call in client.request.call_args_list]
    assert CommandCodes.POWER in requested
    assert state._updated.is_set()


async def test_update_zone_2_without_zone2_model_completes():
    """A zone 2 state on a single-zone model issues no requests, yet still
    marks the first pass as done so update() does not block forever."""
    client = MagicMock(spec=Client, amxduet=None)
    client.connected = True
    state = make_state(client, 2, ApiModel.APISA_SERIES)

    assert await state.get_update_tasks() == []
    client.request.assert_not_called()
    assert state._updated.is_set()


async def test_update_skips_commands_for_wrong_source():
    """get_update_tasks() must not produce a request for NETWORK_PLAYBACK_STATUS
    when source is not in its sources set."""
    state = _state_at_source(SourceCodes.CD)
    state.client.amxduet = AmxDuetResponse({"Device-Model": "AVR450"})
    tasks = await state.get_update_tasks()
    # Run the tasks so we can inspect what got requested
    await asyncio.gather(*tasks)
    requested = [call.args[1] for call in state._client.request.call_args_list]
    assert CommandCodes.NETWORK_PLAYBACK_STATUS not in requested
    assert CommandCodes.NOW_PLAYING_INFO not in requested
    # But POWER (no source gate) should be fetched
    assert CommandCodes.POWER in requested


async def test_update_pushed_skipped_after_first_pass():
    """After the initial pass, pushed CCs are no longer requested;
    NOT_PUSHED ones still are (when source matches)."""
    state = _state_at_source(SourceCodes.NET)
    state.client.amxduet = AmxDuetResponse({"Device-Model": "AVR450"})
    state._updated.set()
    tasks = await state.get_update_tasks()
    await asyncio.gather(*tasks)
    requested = [call.args[1] for call in state._client.request.call_args_list]
    # POWER is pushed — should NOT appear in a post-first-pass batch
    assert CommandCodes.POWER not in requested
    # NETWORK_PLAYBACK_STATUS is NOT_PUSHED + source matches — should appear
    assert CommandCodes.NETWORK_PLAYBACK_STATUS in requested


# --- Accessor source gating ----------------------------------------------

def test_get_dab_station_returns_none_when_source_mismatch():
    state = _state_at_source(SourceCodes.CD)
    state._state[CommandCodes.DAB_STATION] = b"BBC R4"
    assert state.get_dab_station() is None


def test_get_dab_station_returns_value_when_source_unknown():
    state = State(MagicMock(spec=Client, amxduet=None), 1)
    state._state[CommandCodes.DAB_STATION] = b"BBC R4"
    assert state.get_dab_station() == "BBC R4"


def test_get_dab_station_returns_value_when_source_matches():
    state = _state_at_source(SourceCodes.DAB)
    state._state[CommandCodes.DAB_STATION] = b"BBC R4"
    assert state.get_dab_station() == "BBC R4"


def test_get_dls_pdt_gated_by_source():
    state = _state_at_source(SourceCodes.CD)
    state._state[CommandCodes.DLS_PDT_INFO] = b"Now Playing"
    assert state.get_dls_pdt() is None


def test_get_rds_information_gated_by_source():
    state = _state_at_source(SourceCodes.CD)
    state._state[CommandCodes.RDS_INFORMATION] = b"BBC R4"
    assert state.get_rds_information() is None


def test_get_tuner_preset_gated_by_source():
    state = _state_at_source(SourceCodes.CD)
    state._state[CommandCodes.TUNER_PRESET] = bytes([3])
    assert state.get_tuner_preset() is None


def test_get_preset_details_gated_by_source():
    state = _state_at_source(SourceCodes.CD)
    state._presets = {1: object()}
    assert state.get_preset_details() is None


def test_get_network_playback_status_gated_by_source():
    state = _state_at_source(SourceCodes.CD)
    state._state[CommandCodes.NETWORK_PLAYBACK_STATUS] = bytes([0x01])
    assert state.get_network_playback_status() is None


def test_get_bluetooth_status_gated_by_source():
    state = _state_at_source(SourceCodes.CD)
    state._state[CommandCodes.BLUETOOTH_STATUS] = bytes([0x01]) + b"Track"
    assert state.get_bluetooth_status() == (None, None)


def test_get_now_playing_gated_by_source():
    state = _state_at_source(SourceCodes.CD)
    state._now_playing = object()  # sentinel; gate must return None before this is observed
    assert state.get_now_playing() is None


async def test_set_tuner_preset_noops_when_source_mismatch():
    state = _state_at_source(SourceCodes.CD)
    await state.set_tuner_preset(3)
    state._client.request.assert_not_called()


# --- Tuner frequency (0x16) ---


@pytest.mark.parametrize(
    "data, expected",
    [
        (bytes([87, 50]), 87500),
        (bytes([105, 5]), 105050),
        (bytes([107, 90]), 107900),
    ],
)
def test_get_tuner_frequency_khz(data, expected):
    state = _state_at_source(SourceCodes.FM)
    state._state[CommandCodes.TUNE] = data
    assert state.get_tuner_frequency_khz() == expected


@pytest.mark.parametrize("data", [None, b"", bytes([105]), bytes([105, 50, 0])])
def test_get_tuner_frequency_khz_invalid(data):
    state = _state_at_source(SourceCodes.FM)
    state._state[CommandCodes.TUNE] = data
    assert state.get_tuner_frequency_khz() is None


def test_get_tuner_frequency_khz_gated_by_source():
    state = _state_at_source(SourceCodes.DAB)
    state._state[CommandCodes.TUNE] = bytes([105, 50])
    assert state.get_tuner_frequency_khz() is None


def test_tuner_frequency_pushed_update():
    """A pushed TUNE status update is picked up without polling."""
    state = _state_at_source(SourceCodes.FM)
    state._listen(
        ResponsePacket(1, CommandCodes.TUNE, AnswerCodes.STATUS_UPDATE, bytes([99, 30]))
    )
    assert state.get_tuner_frequency_khz() == 99300


def test_should_update_tune_only_on_first_pass():
    state = _state_at_source(SourceCodes.FM)
    assert state._should_update(CommandCodes.TUNE) is True
    state._updated.set()
    assert state._should_update(CommandCodes.TUNE) is False


# --- FM scan (0x23) ---


@pytest.mark.parametrize("up, data", [(True, bytes([0x01])), (False, bytes([0x02]))])
async def test_fm_scan(up, data):
    state = _state_at_source(SourceCodes.FM)
    await state.fm_scan(up)
    state._client.request.assert_called_with(1, CommandCodes.FM_SCAN, data, 0)


async def test_fm_scan_off_fm_raises_device_error():
    """Off FM the device rejects the scan; the error reaches the caller."""
    state = _state_at_source(SourceCodes.DAB)
    state._client.request.side_effect = CommandInvalidAtThisTime()
    with pytest.raises(CommandInvalidAtThisTime):
        await state.fm_scan(True)
    assert CommandCodes.FM_SCAN not in state._unsupported_commands


def test_listen_called_after_state_is_updated():
    state = State(MagicMock(spec=Client, amxduet=None), 1)
    seen = []

    with state.listen(lambda cc: seen.append((cc, state.get_volume()))):
        state._listen(ResponsePacket(1, CommandCodes.VOLUME, AnswerCodes.STATUS_UPDATE, bytes([42])))
        state._listen(ResponsePacket(2, CommandCodes.VOLUME, AnswerCodes.STATUS_UPDATE, bytes([10])))
        state._listen(AmxDuetResponse({"Device-Model": "AVR30"}))

    state._listen(ResponsePacket(1, CommandCodes.VOLUME, AnswerCodes.STATUS_UPDATE, bytes([43])))
    assert seen == [(CommandCodes.VOLUME, 42)]


# --- 860 series and Lexicon ---


def make_model_state(model, audio_format=IncomingAudioFormat.PCM):
    client = MagicMock(spec=Client, amxduet=AmxDuetResponse({"Device-Model": model}))
    state = State(client, 1)
    state._state[CommandCodes.INCOMING_AUDIO_FORMAT] = bytes([audio_format, 0x02])
    return state


@pytest.mark.parametrize("audio_format, cc, mode", [
    (IncomingAudioFormat.PCM, CommandCodes.DECODE_MODE_STATUS_2CH, DecodeMode2CH.LOGIC7_IMMERSION),
    (IncomingAudioFormat.DOLBY_DIGITAL, CommandCodes.DECODE_MODE_STATUS_MCH, DecodeModeMCH.LOGIC7_IMMERSION),
])
def test_logic7_immersion_reported_not_offered(audio_format, cc, mode):
    state = make_model_state("MC-10", audio_format)
    state._state[cc] = bytes([0x0B])
    assert state.get_decode_mode() is mode
    assert mode not in state.get_decode_modes()


async def test_mc10_offers_only_working_2ch_modes():
    state = make_model_state("MC-10")
    assert state.get_decode_modes() == [
        DecodeMode2CH.STEREO,
        DecodeMode2CH.DOLBY_SURROUND,
        DecodeMode2CH.MCH_STEREO,
    ]
    with pytest.raises(ValueError):
        await state.set_decode_mode("DTS_NEURAL_X")
    state.client.request.assert_not_called()


async def test_mc10_offers_only_working_mch_modes():
    state = make_model_state("MC-10", IncomingAudioFormat.DOLBY_DIGITAL)
    assert state.get_decode_modes() == [
        DecodeModeMCH.STEREO_DOWNMIX,
        DecodeModeMCH.MULTI_CHANNEL,
        DecodeModeMCH.DOLBY_SURROUND,
    ]
    with pytest.raises(ValueError):
        await state.set_decode_mode("DTS_VIRTUAL_X")
    state.client.request.assert_not_called()


@pytest.mark.parametrize("audio_config, expected", [
    (IncomingAudioConfig.STEREO_ONLY, True),
    (IncomingAudioConfig.STEREO_LFE, True),
    (IncomingAudioConfig.UNDETECTED, True),
    (IncomingAudioConfig.STEREO_CENTER_SURR_LR_LFE, False),
    (IncomingAudioConfig.STEREO_CENTER_SURR_LR_BACK_LR_LFE, False),
])
def test_get_2ch_pcm(audio_config, expected):
    state = make_model_state("MC-10")
    state._state[CommandCodes.INCOMING_AUDIO_FORMAT] = bytes([IncomingAudioFormat.PCM, audio_config])
    assert state.get_2ch() is expected


@pytest.mark.parametrize("model", ["AV860", "RV-9", "MC-10"])
async def test_860_dolby_surround_2ch(model):
    """The mode reported by the device should be one that can be selected."""
    state = make_model_state(model)
    state._state[CommandCodes.DECODE_MODE_STATUS_2CH] = bytes([0x04])
    assert state.get_decode_mode() in state.get_decode_modes()

    await state.set_decode_mode("DOLBY_SURROUND")
    state.client.request.assert_called_with(
        1, CommandCodes.SIMULATE_RC5_IR_COMMAND, bytes([16, 110]), 0)


@pytest.mark.parametrize("byte_val, expected", [
    (0x00, RoomEqMode.OFF),
    (0x01, RoomEqMode.EQ1),
    (0x02, RoomEqMode.NOT_CALCULATED),
])
def test_860_get_room_equalization(byte_val, expected):
    state = make_model_state("AV860")
    state._state[CommandCodes.ROOM_EQUALIZATION] = bytes([byte_val])
    assert state.get_room_equalization() == expected


@pytest.mark.parametrize("mode, expected_byte", [
    (RoomEqMode.OFF, 0xF2),
    (RoomEqMode.EQ1, 0xF1),
])
async def test_860_set_room_equalization(mode, expected_byte):
    state = make_model_state("AV860")
    await state.set_room_equalization(mode)
    state.client.request.assert_called_with(
        1, CommandCodes.ROOM_EQUALIZATION, bytes([expected_byte]), 0)


async def test_860_set_room_equalization_unsupported():
    state = make_model_state("AV860")
    with pytest.raises(ValueError):
        await state.set_room_equalization(RoomEqMode.EQ2)
    state.client.request.assert_not_called()


async def test_860_dec_bass_equalization():
    state = make_model_state("AV860")
    await state.dec_bass_equalization()
    state.client.request.assert_called_with(
        1, CommandCodes.SIMULATE_RC5_IR_COMMAND, bytes([0x10, 0x2D]), 0)
