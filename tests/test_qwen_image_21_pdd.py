import json
import unittest
from pathlib import Path
from modules.step_calculator import StepCalculator
from modules.config import ModelGroup, NodeCategory
from modules.instance_picker import strict_preferred_instance_name
from modules.job_runner import _seed_limits_for_field
from modules.qwen_image_21_prompt_skill import is_qwen_image_21_workflow
from modules.workflow_validation import validate_api_prompt
ROOT = Path(__file__).resolve().parents[1]
class PDDContractTests(unittest.TestCase):
    def test_pdd_is_strictly_isolated_with_fixed_sampler_and_seed(self):
        for mode, sampler, encoder, base in [('t2i','6','4','1'),('i2i','7','5','2')]:
            name=f'{mode}_qwen_image_21_pdd_bf16.json'
            graph=json.loads((ROOT/'data/workflows/DGX Spark'/name).read_text())
            self.assertEqual(validate_api_prompt(graph), [])
            self.assertEqual(StepCalculator().calculate(graph).sampler_steps[sampler],4)
            self.assertEqual(strict_preferred_instance_name(name),'Qwen21PDD')
            self.assertEqual(ModelGroup.extract_model_group(name),'qwen-image-21-pdd')
            self.assertTrue(is_qwen_image_21_workflow(name))
            self.assertEqual(graph[sampler]['class_type'],'T8QwenImage21FunAccPDD4Step')
            self.assertEqual(graph[sampler]['inputs']['model'],[base,0])
            self.assertEqual(graph[sampler]['inputs']['positive'],[encoder,0])
            self.assertFalse(any(n['class_type'] in ['KSampler','LoraLoaderModelOnly','QwenImage21Cache'] for n in graph.values()))
            fields=json.loads((ROOT/'data/wf_configs'/name).read_text())['fields']
            self.assertFalse(any(f['visible'] and f['key'].split('::')[-1] in ['steps','cfg','negative_prompt','model_file'] for f in fields))
        self.assertIn('T8QwenImage21FunAccPDD4Step',NodeCategory.SAMPLER)
        self.assertEqual(_seed_limits_for_field('T8QwenImage21FunAccPDD4Step','seed'),(0,2**32-1))
    def test_existing_lanes_are_preserved(self):
        for name in ['t2i_qwen_image_21_bf16.json','i2i_qwen_image_21_gguf.json','t2i_qwen_image_21_viggle_turbo_bf16.json']:
            self.assertEqual(strict_preferred_instance_name(name),'Qwen21')
            self.assertNotEqual(ModelGroup.extract_model_group(name),'qwen-image-21-pdd')
