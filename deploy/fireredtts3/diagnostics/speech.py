"""One user-facing speech node dispatching to the verified native FireRed paths."""

MODES = ['音色设计', '声音克隆', '声学编辑（实验）']


class FireRedTTS3Speech:
    RETURN_TYPES = ('AUDIO',)
    FUNCTION = 'generate'
    CATEGORY = 'FireRedTTS3'

    @classmethod
    def INPUT_TYPES(cls):
        import nodes
        languages = nodes.NODE_CLASS_MAPPINGS['FireRedTTS3VoiceClone'].INPUT_TYPES()['required']['language'][0]
        return {'required': {
            'voice_input_mode': (MODES,),
            'text': ('STRING', {'default': '', 'multiline': True}),
            'voice_description': ('STRING', {'default': '', 'multiline': True}),
            'reference_audio': ('STRING', {'default': ''}),
            'reference_text': ('STRING', {'default': '', 'multiline': True}),
            'language': (languages,),
            'edit_mode': (['speed', 'pitch', 'volume'],),
            'edit_value': ('FLOAT', {'default': 1.2, 'min': -6, 'max': 6}),
            'seed': ('INT', {'default': 4242, 'min': 0, 'max': 2147483647}),
        }}

    def generate(self, voice_input_mode, text, voice_description, reference_audio,
                 reference_text, language, edit_mode, edit_value, seed):
        import nodes
        from . import EZFireRedTTS3LoadModel
        if voice_input_mode not in MODES:
            raise ValueError('请选择有效的 FireRed 任务模式')
        clone = voice_input_mode == MODES[1]
        edit = voice_input_mode == MODES[2]
        if not edit and not text.strip():
            raise ValueError('请填写朗读文本')
        if not clone and not edit:
            if not voice_description.strip():
                raise ValueError('请填写声音描述')
            if language not in ('auto', 'Chinese', 'English'):
                raise ValueError('音色设计目前仅支持中文或英文；其它语言请使用声音克隆')
        if clone and not reference_text.strip():
            raise ValueError('请填写与参考录音一致的逐字稿')
        audio = None
        if clone or edit:
            if not reference_audio.strip():
                raise ValueError('此模式需要参考音频')
            import folder_paths
            from comfy_extras.nodes_audio import load
            if not folder_paths.exists_annotated_filepath(reference_audio):
                raise ValueError('参考音频未上传到当前实例')
            waveform, rate = load(folder_paths.get_annotated_filepath(reference_audio))
            audio = {'waveform': waveform.unsqueeze(0), 'sample_rate': rate}
        if edit:
            valid = (edit_mode == 'speed' and 0.5 <= edit_value <= 2) or (edit_mode == 'volume' and 0.3 <= edit_value <= 2) or (edit_mode == 'pitch' and edit_value == int(edit_value) and 1 <= abs(edit_value) <= 6)
            if not valid:
                raise ValueError('speed: 0.5–2；volume: 0.3–2；pitch: ±1–6 的整数')
        variant = 'fireredtts3_base' if clone else 'fireredtts3_instruct'
        bundle = EZFireRedTTS3LoadModel().load('FireRedTTS3-int8', variant, 'bf16', 'cuda', 'sdpa', False)[0]
        name = 'FireRedTTS3VoiceClone' if clone else ('FireRedTTS3AcousticEdit' if edit else 'FireRedTTS3VoiceDesign')
        native = nodes.NODE_CLASS_MAPPINGS[name]
        values = dict(firered_model=bundle, seed=seed, text=text, language=language,
                      instruction=voice_description, prompt_text=reference_text,
                      prompt_audio=audio, audio=audio, mode=edit_mode, value=edit_value,
                      n_timesteps=10, inference_cfg=2.0 if clone else 1.2)
        kwargs = {}
        for key, spec in native.INPUT_TYPES()['required'].items():
            if key in values:
                kwargs[key] = values[key]
            elif len(spec) > 1 and 'default' in spec[1]:
                kwargs[key] = spec[1]['default']
            else:
                raise RuntimeError(f'Unsupported upstream required input: {name}.{key}')
        return (getattr(native(), native.FUNCTION)(**kwargs)[0],)
