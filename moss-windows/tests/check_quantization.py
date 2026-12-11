import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'pipeline'))
import bootstrap
sys.path.insert(0, str(ROOT / 'runtime'))
import torch
from weights import normalize


class QuantizationChecks(unittest.TestCase):
    def test_split_qkv_keeps_convrot_metadata(self):
        metadata = torch.tensor(list(json.dumps({'format': 'int8_tensorwise', 'convrot': True, 'convrot_groupsize': 256}).encode()), dtype=torch.uint8)
        weights = torch.arange(24, dtype=torch.int8).reshape(6, 4)
        scales = torch.arange(6, dtype=torch.float32).reshape(6, 1)
        source = {'layers.0.proj.qkv.weight': weights, 'layers.0.proj.qkv.weight_scale': scales,
                  'layers.0.proj.qkv.comfy_quant': metadata}
        result = normalize(source, True)
        for index, name in enumerate(('q', 'k', 'v')):
            self.assertTrue(torch.equal(result[f'layers.0.proj.{name}.weight'], weights[index * 2:index * 2 + 2]))
            self.assertTrue(torch.equal(result[f'layers.0.proj.{name}.weight_scale'], scales[index * 2:index * 2 + 2]))
            self.assertTrue(torch.equal(result[f'layers.0.proj.{name}.comfy_quant'], metadata))

    def test_rejects_ambiguous_int8(self):
        with self.assertRaises(ValueError):
            normalize({'linear.weight': torch.ones((2, 2), dtype=torch.int8), 'linear.weight_scale': torch.ones((2, 1))})


if __name__ == '__main__':
    unittest.main()
