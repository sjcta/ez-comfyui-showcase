import ast
import asyncio
from pathlib import Path
import unittest
import subprocess

from modules.instance_picker import pick_best_instance, strict_preferred_instance_name


class FireRedRoutingTest(unittest.TestCase):
    def test_seed_range_matches_remote_nodes(self):
        tree = ast.parse(Path('app.py').read_text())
        names = {'_seed_limits_for_field', '_normalize_seed_value_for_field'}
        module = ast.Module(body=[n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names], type_ignores=[])
        ns = {}
        exec(compile(module, 'app.py', 'exec'), ns)
        for cls in ['FireRedTTS3VoiceClone', 'FireRedTTS3VoiceDesign', 'FireRedTTS3SemanticEdit', 'FireRedTTS3AcousticEdit']:
            seed = ns['_normalize_seed_value_for_field'](cls, 'seed', 3027478228)
            self.assertTrue(0 <= seed <= 2147483647)

    def test_voice_description_and_transcript_are_not_broadcast_prompts(self):
        source = Path('static/js/modules/generate.js').read_text()
        function = source[source.index('function _isPromptLikeField(f) {'):source.index('function _isReferenceVideoField(f) {')]
        script = function + """
const assert = require('node:assert/strict');
for (const [cls, field, expected] of [
  ['FireRedTTS3VoiceDesign','text',true],
  ['FireRedTTS3VoiceDesign','instruction',false],
  ['FireRedTTS3VoiceClone','prompt_text',false],
  ['FireRedTTS3SemanticEdit','instruction',true],
]) assert.equal(_isPromptLikeField({class_type:cls,field,type:'textarea'}), expected);
"""
        subprocess.run(['node', '-e', script], check=True)

    def test_requires_dedicated_runtime(self):
        workflow = 'tts_fireredtts3_int8_clone.json'
        self.assertEqual(strict_preferred_instance_name(workflow), 'FireRedTTS3')
        with self.assertRaisesRegex(RuntimeError, 'FireRedTTS3'):
            asyncio.run(pick_best_instance([{'name': 'A'}], workflow))
        picked = asyncio.run(pick_best_instance(
            [{'name': 'A'}, {'name': 'FireRedTTS3'}], workflow,
            affinity_getter=lambda _: 'A'))
        self.assertEqual(picked['name'], 'FireRedTTS3')
        with self.assertRaisesRegex(RuntimeError, 'No healthy'):
            asyncio.run(pick_best_instance([{'name': 'FireRedTTS3'}], 'tts_qwen_tts.json'))

    def test_native_audio_queue_is_counted_in_audio_zone(self):
        tree = ast.parse(Path('app.py').read_text())
        names = {'_build_resource_zones', '_resource_zone_state'}
        module = ast.Module(body=[n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in names], type_ignores=[])
        namespace = {'TTS_ON_DEMAND_SERVICES': {}, 'jobs': {}, 'ACTIVE_JOB_STATUSES': set(),
                     '_resource_zone_for_workflow': lambda *_: 'A'}
        exec(compile(module, 'app.py', 'exec'), namespace)
        result = namespace['_build_resource_zones']([
            {'name': 'FireRedTTS3', 'up': True, 'queue_running': 1, 'queue_pending': 1},
            {'name': 'A', 'up': True, 'queue_running': 0},
        ])
        zones = {item['name']: item for item in result}
        self.assertEqual(zones['A']['queue_running'], 1)
        self.assertEqual(zones['A']['queue_pending'], 1)
        self.assertEqual(zones['A']['active_count'], 1)
        self.assertEqual(zones['P']['resource_members'], ['A'])


if __name__ == '__main__':
    unittest.main()
