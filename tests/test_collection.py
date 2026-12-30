"""Synthetic COLLECTION reads with no slot changes, writes or graph requests."""

import hashlib
import json
import struct
import threading

import pytest
import soundfile as sf

from nux_mg30_mcp.collection import decode_collection, read_collection
from nux_mg30_mcp.ir import HEADER, decode_ir_backup, pack_pairs, unpack_pairs
from nux_mg30_mcp.ir_conversion import decode_prepared, prepare_ir

AUDIO = bytes(8188) + struct.pack('<f', 0.5)


class Device:
    def __init__(self, slot, audio=AUDIO, fault=None):
        self.lock = threading.Lock()
        self.slot = slot
        self.audio = audio
        self.fault = fault
        self.offsets = []
        self.transport = None

    def ensure_gen2(self):
        assert self.lock.locked()
        self.transport = self

    def query(self, data, predicate, *, retries):
        assert self.lock.locked() and retries == 0
        assert data[:5] == HEADER + [0x6A, 0] and data[11:] == [0, 0]
        slot, offset = struct.unpack('<HH', unpack_pairs(data[5:11]))
        assert slot == self.slot and offset == len(self.offsets) * 32
        self.offsets.append(offset)
        body = pack_pairs(self.audio[4 * offset:4 * offset + 128])
        prefix = HEADER + [0x6A, 2]
        reply = prefix + data[5:11] + body
        assert predicate(reply)
        assert not predicate(HEADER + [0x10, 2] + reply[5:])
        assert not predicate(prefix + pack_pairs(struct.pack('<HH', slot ^ 1, offset)) + body)
        assert not predicate(prefix + pack_pairs(struct.pack('<HH', slot, offset ^ 32)) + body)
        if self.fault and offset == 32:
            return self.fault(reply)
        return reply


def backup(tmp_path, status=1):
    source = tmp_path / 'paired.json'
    graph = bytes(1200)
    record = {
        'format': 'mg30-gen2-ir-raw-v1', 'main_hex': AUDIO.hex(), 'auxiliary_hex': graph.hex(),
        'sha256': hashlib.sha256(AUDIO + graph).hexdigest(),
        'metadata': {'slot': 127, 'name': 'IR', 'status': status,
                     'raw_hex': struct.pack('<I32s', status, b'IR').hex()},
    }
    source.write_text(json.dumps(record))
    return source


def test_audio_snapshot_is_private_and_never_accepted_as_an_ir(tmp_path):
    device = Device(63, struct.pack('<2048f', *(i / 2048 for i in range(2048))))
    output = tmp_path / 'snapshot.json'
    result = read_collection(device, 63, output=output)
    assert device.offsets == list(range(0, 2048, 32))
    assert result['output'] == str(output) and output.stat().st_mode & 0o077 == 0
    assert result['format'] == 'mg30-gen2-collection-audio-v1'
    assert result['samples'] == 2048 and result['bytes'] == 8192
    assert result['experimental'] and not result['restorable']
    assert result['audio_sha256'] == hashlib.sha256(device.audio).hexdigest()
    assert 'verified' not in result and 'audio_hex' not in result
    snapshot = json.loads(output.read_text())
    assert decode_collection(snapshot) == device.audio
    assert 'auxiliary_hex' not in snapshot and 'metadata' not in snapshot
    for decoder in (decode_prepared, decode_ir_backup):
        with pytest.raises(ValueError):
            decoder(snapshot)
    assert read_collection(Device(0, device.audio), 0, output)['verified']
    with pytest.raises(FileExistsError):
        read_collection(None, 0, output=output)
    assert json.loads(output.read_text()) == snapshot


def test_snapshot_decoder_rejects_invalid_format_slot_type_payload_or_checksum(tmp_path):
    output = tmp_path / 'snapshot.json'
    read_collection(Device(0), 0, output=output)
    record = json.loads(output.read_text())
    assert decode_collection(record) == AUDIO
    for wrong in (None, 'invalid', [], {}, False):
        with pytest.raises(ValueError):
            decode_collection(wrong)
    for key, value in (
        ('format', 'mg30-gen2-ir-raw-v1'), ('slot', True), ('slot', 64), ('slot', 1),
        ('restorable', True), ('experimental', 1), ('bytes', 8192.0), ('samples', 0),
        ('audio_hex', None), ('audio_hex', 'zz' * 8192), ('audio_hex', '00' * 8191),
        ('audio_hex', '00' * 8191 + '  '), ('audio_hex', '00' * 8192),
        ('audio_sha256', 'incorrect'), ('snapshot_sha256', None),
    ):
        with pytest.raises(ValueError):
            decode_collection(dict(record, **{key: value}))
    output.write_text(json.dumps({**record, 'slot': 2}))
    with pytest.raises(ValueError, match='checksum'):
        read_collection(None, 0, output)


@pytest.mark.parametrize('kind', ['prepared', 'paired'])
@pytest.mark.parametrize('different', [False, True])
def test_full_audio_comparison_independent_of_graph_and_paired_slot(tmp_path, kind, different):
    if kind == 'prepared':
        wav, reference = tmp_path / 'impulse.wav', tmp_path / 'prepared.json'
        sf.write(wav, [0.5], 48000, subtype='FLOAT')
        prepare_ir(wav, reference, 'none', 'response')
    else:
        reference = backup(tmp_path)
    original = reference.read_bytes()
    audio = struct.pack('<f', 0.25) + AUDIO[4:] if different else AUDIO
    device = Device(0, audio)
    result = read_collection(device, 0, reference)
    assert result['verified'] is (not different)
    assert result['expected_audio_sha256'] == hashlib.sha256(AUDIO).hexdigest()
    assert result['scope'] == 'audio_bytes_only'
    assert len(device.offsets) == 64
    assert 'output' not in result and 'audio_hex' not in result
    assert reference.read_bytes() == original


@pytest.mark.parametrize('slot', [True, -1, 64, 127, 2.0, '0', None])
def test_validate_collection_address_before_midi(slot):
    with pytest.raises(ValueError, match='0..63'):
        read_collection(None, slot)


def test_validate_occupied_reference_and_checksum_before_midi(tmp_path):
    source = backup(tmp_path, 0)
    with pytest.raises(ValueError, match='empty'):
        read_collection(None, 0, source)
    source = backup(tmp_path)
    data = json.loads(source.read_text())
    data['auxiliary_hex'] = 'ff' * 1200
    source.write_text(json.dumps(data))
    with pytest.raises(ValueError, match='checksum'):
        read_collection(None, 0, source)


@pytest.mark.parametrize('fault', [
    lambda reply: reply[:3] + [0x10] + reply[4:],
    lambda reply: reply[:5] + pack_pairs(struct.pack('<HH', 1, 32)) + reply[11:],
    lambda reply: reply[:5] + pack_pairs(struct.pack('<HH', 0, 0)) + reply[11:],
    lambda reply: reply[:-3],
    lambda reply: reply + [0, 0, 0],
    lambda reply: reply[:11] + [4] + reply[12:],
    lambda reply: reply[:-1] + [128],
])
def test_malformed_block_stops_immediately_without_export(tmp_path, fault):
    device = Device(0, fault=fault)
    output = tmp_path / 'invalid.json'
    with pytest.raises(ValueError):
        read_collection(device, 0, output=output)
    assert device.offsets == [0, 32]
    assert not output.exists() and not device.lock.locked()


def test_timeout_reports_stage_without_partial_file_or_raw_data(tmp_path):
    def timeout(reply):
        raise TimeoutError('private')

    device = Device(0, fault=timeout)
    output = tmp_path / 'partial.json'
    with pytest.raises(TimeoutError, match='sample 32') as error:
        read_collection(device, 0, output=output)
    assert 'private' not in str(error.value)
    assert device.offsets == [0, 32] and not output.exists()


def test_offline_response_from_validated_audio_snapshot(tmp_path):
    from nux_mg30_mcp.ir_response import analyze_ir

    path = tmp_path / 'collection.json'
    read_collection(Device(1), 1, output=path)
    response = analyze_ir(path, points=8)
    assert response['source_format'] == 'collection'
    assert response['magnitude_db'] == pytest.approx([-6.0206] * 8)
    with pytest.raises(ValueError, match='preset filter'):
        analyze_ir(path, preset=0)
