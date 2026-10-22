#!/usr/bin/env python3
"""Inspect safetensors headers without materializing model tensors or using CUDA."""
import json
from pathlib import Path
import struct
import sys


root = Path(sys.argv[1])
report = {}
for variant in ('fireredtts3_base', 'fireredtts3_instruct'):
    with (root / variant / 'model.safetensors').open('rb') as stream:
        length = struct.unpack('<Q', stream.read(8))[0]
        if length > 16 * 1024 * 1024:
            raise ValueError('Unexpected safetensors header size')
        header = json.loads(stream.read(length))
        quant_keys = [key for key in header if key.endswith('.comfy_quant')]
        assert len(quant_keys) == 321, (variant, len(quant_keys))
        for key in quant_keys:
            prefix = key.removesuffix('comfy_quant')
            weight = header[prefix + 'weight']
            scale = header[prefix + 'weight_scale']
            assert weight['dtype'] == 'I8', key
            assert scale['dtype'] == 'F32', key
            assert scale['shape'] == [weight['shape'][0], 1], key
            start, end = header[key]['data_offsets']
            stream.seek(8 + length + start)
            meta = json.loads(stream.read(end - start))
            assert meta['format'] == 'int8_tensorwise', key
            assert meta['convrot'] is True, key
            assert meta['convrot_groupsize'] == 256, key
    report[variant] = {'quantized_linears': len(quant_keys), 'format': 'INT8 ConvRot',
                       'group_size': 256, 'weight_dtype': 'I8', 'scale_dtype': 'F32'}
print(json.dumps(report, indent=2))
