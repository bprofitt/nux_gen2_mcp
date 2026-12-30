"""Generate QuickTone records from synthetic controller frames without any user files."""
import hashlib
import json
import struct
from pathlib import Path

import pytest

from nux_mg30_mcp import protocol as P
from nux_mg30_mcp.device import MG30
from nux_mg30_mcp.ir import unpack_pairs
from nux_mg30_mcp.quicktone_patch import inspect_quicktone_patch, read_quicktone_parts

_FIX = Path(__file__).parent / 'fixtures' / 'gen2'


def _record(program, *, occupied=True):
    # Write at independently specified offsets. Opaque bytes need not be zero.
    record = bytearray(9902)
    struct.pack_into('<I', record, 0, program)
    for i in range(3):
        part = json.loads((_FIX / f'current{i}.json').read_text())
        raw = bytearray(unpack_pairs(part[7:]))
        raw[9] = (6, 20, 84)[i]  # custom enabled in part 1, bypassed in part 2
        raw[106:122] = f'Slot {program}/{i}'.encode().ljust(16, b'\0')
        raw[-1] = 0xfe
        record[4 + 142 * i:146 + 142 * i] = raw
    if occupied:
        struct.pack_into('<I32s', record, 430, 1, 'Café'.encode())
        record[466:510] = b'?' * 44
        struct.pack_into('<f', record, 510, 0.125)
        struct.pack_into('<600H', record, 8702, *range(600))
    return record


def test_inspection_is_offline_compact_and_does_not_modify_source(tmp_path):
    path = tmp_path / 'bank.MG30PATCH'
    original = _record(127) + _record(0, occupied=False)
    path.write_bytes(original)
    # No device methods, including decode(), are needed to summarize the whole file.
    report = inspect_quicktone_patch(None, path)
    assert report['count'] == 2 and report['format'] == 'mg30patch'
    assert report['sha256'] == hashlib.sha256(original).hexdigest()
    a, b = report['presets']
    assert a == {'preset': '32D', 'program': 127, 'name': 'Slot 127/0', 'ir_occupied': True,
                 'ir_name': 'Café', 'custom_ir_parts': [1],
                 'ir_sha256': hashlib.sha256(original[510:9902]).hexdigest()}
    assert b['preset'] == '01A' and not b['ir_occupied'] and not b['ir_name']

    picked = inspect_quicktone_patch(MG30(), path, '1a')
    assert picked['count'] == 2 and len(picked['presets']) == 1
    details = picked['presets'][0]
    assert details['program'] == 0
    assert [part['name'] for part in details['decoded']] == [f'Slot 0/{i}' for i in range(3)]
    assert details['decoded'][2]['blocks']['ir']['on'] is False
    assert 'parts' not in details and '_hex' not in json.dumps(picked)
    assert path.read_bytes() == original and list(tmp_path.iterdir()) == [path]


def test_diff_parts_preserve_every_byte_and_require_unambiguous_program(tmp_path):
    path = tmp_path / 'one.mg30patch'
    record = _record(24)
    path.write_bytes(record)
    parts = read_quicktone_parts(path)
    P.validate_preset(parts, P.CMD_PRESET, 24)
    assert b''.join(unpack_pairs(frame[7:]) for frame in parts) == record[4:430]
    path.write_bytes(_record(0) + record)
    with pytest.raises(ValueError, match='Choose a preset'):
        read_quicktone_parts(path)
    with pytest.raises(ValueError, match='not found'):
        inspect_quicktone_patch(MG30(), path, '01B')
    with pytest.raises(ValueError, match='preset'):
        read_quicktone_parts(path, False)
    assert read_quicktone_parts(path, '07A') == parts


def test_complete_bank_allowed_and_input_bounded(tmp_path):
    path = tmp_path / 'all.mg30patch'
    data = b''.join(_record(i) for i in range(128))
    path.write_bytes(data)
    assert inspect_quicktone_patch(None, path)['count'] == 128
    for invalid in (b'', data[:9901], data[:9903], data + _record(0)):
        path.write_bytes(invalid)
        with pytest.raises(ValueError, match='9902'):
            inspect_quicktone_patch(None, path)


@pytest.mark.parametrize('offset,value,error', [
    (0, 0, 'Duplicate'),
    (0, 128, 'program'),
    (3, 1, 'program'),
    (430, 2, 'IR status'),
    (433, 1, 'IR status'),
    (4 + 94, 1, 'permutation'),
    (4 + 142 + 94, 128, 'chain index'),
    (4 + 284 + 106, 0, 'preset name'),
    (4 + 284 + 106, 0xd3, 'ASCII'),
])
def test_bad_unselected_record_fails_entire_file(tmp_path, offset, value, error):
    path = tmp_path / 'bad.mg30patch'
    other = _record(1)
    other[offset] = value
    path.write_bytes(_record(0) + other)
    with pytest.raises(ValueError, match=error):
        inspect_quicktone_patch(MG30(), path, 0)
    with pytest.raises(ValueError, match=error):
        read_quicktone_parts(path, '01A')


def test_regular_patch_files_only(tmp_path):
    path = tmp_path / 'export.json'
    path.write_bytes(_record(0))
    with pytest.raises(ValueError, match='mg30patch'):
        inspect_quicktone_patch(None, path)
    folder = tmp_path / 'folder.mg30patch'
    folder.mkdir()
    with pytest.raises(ValueError, match='regular'):
        read_quicktone_parts(folder)
