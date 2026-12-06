"""Run a small CUDA ConvRot check inside the same EZ generation lease."""
import importlib
import logging

_probe = {}


def _loader():
    import nodes
    return nodes.NODE_CLASS_MAPPINGS['FireRedTTS3LoadModel']


class EZFireRedTTS3LoadModel:
    @classmethod
    def INPUT_TYPES(cls):
        return _loader().INPUT_TYPES()

    RETURN_TYPES = ('FIREREDTTS3_MODEL',)
    RETURN_NAMES = ('firered_model',)
    FUNCTION = 'load'
    CATEGORY = 'FireRedTTS3'

    def load(self, repo, variant, dtype, device, attention, download_if_missing):
        import torch
        import comfy_kitchen
        from comfy_kitchen.tensor import TensorWiseINT8Layout
        if not _probe:
            generator = torch.Generator(device='cpu').manual_seed(4242)
            weight = torch.randn(64, 256, generator=generator) * 0.02
            x = torch.randn(4, 256, generator=generator)
            q, params = TensorWiseINT8Layout.quantize(
                weight, is_weight=True, per_channel=True, convrot=True,
                convrot_groupsize=256, stochastic_rounding=0)
            result = comfy_kitchen.int8_linear(x.cuda(), q.cuda(), params.scale.cuda(),
                                               out_dtype=torch.float32, convrot=True,
                                               convrot_groupsize=256).cpu()
            expected = x @ weight.T
            error = float((result - expected).norm() / expected.norm())
            if not torch.isfinite(result).all() or error > 0.08:
                raise RuntimeError(f'FireRed ConvRot CUDA probe failed: relative L2={error}')
            _probe.update(relative_l2=error, gpu=torch.cuda.get_device_name(),
                          capability=list(torch.cuda.get_device_capability()), passed=True)
            logging.info('FireRed ConvRot CUDA probe: %s', _probe)
        return _loader()().load(repo, variant, dtype, device, attention, download_if_missing)


from .speech import FireRedTTS3Speech

NODE_CLASS_MAPPINGS = {'EZFireRedTTS3LoadModel': EZFireRedTTS3LoadModel,
                      'FireRedTTS3Speech': FireRedTTS3Speech}

try:
    from server import PromptServer
    from aiohttp import web

    @PromptServer.instance.routes.get('/firered/metrics')
    async def metrics(request):
        package = _loader().__module__.rsplit('.', 1)[0]
        module = importlib.import_module(package + '.int8')
        stats = {key: str(value) if key == 'weight_dtype' else value
                 for key, value in module.RUNTIME_STATS.items()}
        return web.json_response({'cuda_probe': _probe, 'int8': stats})
except ImportError:
    pass
