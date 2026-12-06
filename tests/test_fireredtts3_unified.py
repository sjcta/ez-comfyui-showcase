import importlib.util
import sys
import types
import unittest
from unittest.mock import patch
from pathlib import Path
from modules.comfyui_upload import workflow_load_images


class UnifiedSpeechTest(unittest.TestCase):
    def run_mode(self, mode):
        calls = []
        audio = {'waveform': 'wave', 'sample_rate': 24000}
        class Native:
            FUNCTION = 'generate'
            @classmethod
            def INPUT_TYPES(cls):
                return {'required': {'firered_model': ['MODEL'], 'seed': ['INT'], 'n_timesteps': ['INT', {'default': 10}], 'inference_cfg': ['FLOAT'], 'text': ['STRING'], 'instruction': ['STRING'], 'prompt_text': ['STRING'], 'prompt_audio': ['AUDIO'], 'audio': ['AUDIO'], 'mode': ['STRING'], 'value': ['FLOAT']}}
            def generate(self, **kwargs):
                calls.append(kwargs)
                return (audio, 'optional native text')
        class Loader:
            def load(self, *args):
                calls.append(args)
                return ('bundle',)
        package = types.ModuleType('fire_unified_test')
        package.EZFireRedTTS3LoadModel = Loader
        nodes = types.SimpleNamespace(NODE_CLASS_MAPPINGS={name: Native for name in ['FireRedTTS3VoiceClone','FireRedTTS3VoiceDesign','FireRedTTS3AcousticEdit']})
        modules = {'fire_unified_test':package, 'nodes':nodes,
                   'folder_paths':types.SimpleNamespace(exists_annotated_filepath=lambda _:True,get_annotated_filepath=lambda x:x),
                   'comfy_extras.nodes_audio':types.SimpleNamespace(load=lambda _:(types.SimpleNamespace(unsqueeze=lambda _: 'wave'),24000))}
        spec=importlib.util.spec_from_file_location('fire_unified_test.speech',Path('deploy/fireredtts3/diagnostics/speech.py'))
        mod=importlib.util.module_from_spec(spec)
        with patch.dict(sys.modules,modules):
            spec.loader.exec_module(mod)
            result=mod.FireRedTTS3Speech().generate(mode,'new text','voice description','reference.wav','reference transcript','Chinese','speed',1.2,4242)
        self.assertEqual(result,(audio,))
        return calls

    def test_modes_keep_distinct_inputs_and_select_correct_model(self):
        for mode,variant,cfg in [('音色设计','fireredtts3_instruct',1.2),('声音克隆','fireredtts3_base',2.0),('声学编辑（实验）','fireredtts3_instruct',1.2)]:
            with self.subTest(mode=mode):
                load,generate=self.run_mode(mode)
                self.assertEqual(load[1],variant)
                self.assertEqual(generate['inference_cfg'],cfg)
                self.assertEqual(generate['text'],'new text')
                self.assertEqual(generate['instruction'],'voice description')
                self.assertEqual(generate['prompt_text'],'reference transcript')

    def test_upload_only_for_reference_modes(self):
        for mode,expected in [('音色设计',[]),('声音克隆',['ref.wav']),('声学编辑（实验）',['ref.wav'])]:
            graph={'1':{'class_type':'FireRedTTS3Speech','inputs':{'voice_input_mode':mode,'reference_audio':'ref.wav'}}}
            self.assertEqual(workflow_load_images(graph),expected)

if __name__=='__main__': unittest.main()
