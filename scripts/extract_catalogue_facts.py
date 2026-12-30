"""Extract control facts from a locally obtained QuickTone UI JSON resource.

Does not copy images, UI layout or the original resource. Resource numbers are
not wire model identifiers. Output is research data, never a write allowlist.
"""
import argparse
import json
from pathlib import Path


def extract(resource):
    models = []
    for name, panel in resource.items():
        controls = []
        for control in panel['array']:
            if control['elementType'] not in (2, 3):
                continue
            controls.append({'index': control['midiCC'], 'label_key': control['languageKey'],
                'element_type': control['elementType'],
                'ui_min': control['parameter1'], 'ui_max': control['parameter2'],
                'ui_default': control['parameter3'], 'wire_range_qualified': False,
                'units': None})
        models.append({'resource_label': name, 'wire_model_id': None,
                       'controls': sorted(controls, key=lambda x:x['index'])})
    return {'source': 'QuickTone 2.6.7.16 original MG-30 panel resource at file offset 0x6897190',
            'qualification': 'UI facts only; dispatch IDs, units and selectors unqualified',
            'models': models}

if __name__ == '__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('resource');parser.add_argument('output')
    args=parser.parse_args()
    with Path(args.output).open('x') as out:
        json.dump(extract(json.loads(Path(args.resource).read_text())),out,indent=2)
        out.write('\n')
