"""Minimal ComfyUI-LTXVideo entrypoint for the v0.32.0 LTX25 lane.

The pinned LTXVideo checkout contains optional newer prompt-enhancer modules
that import symbols not present in the isolated ComfyUI v0.32.0 core.  The
upscale workflow only needs the IC-LoRA nodes, so keep the lane's entrypoint
limited to that contract.
"""

from .iclora import (
    LTXAddVideoICLoRAGuide,
    LTXAddVideoICLoRAGuideAdvanced,
    LTXICLoRALoaderModelOnly,
    LTXVSetAudioRefTokens,
)
from .nodes_registry import (
    NODE_CLASS_MAPPINGS,
    NODE_DISPLAY_NAME_MAPPINGS,
)
