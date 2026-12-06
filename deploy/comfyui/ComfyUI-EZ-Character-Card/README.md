# ComfyUI EZ Character Card

Deterministic helper nodes for the current character-card contract:

- `EZ_CharacterQwenAnglePromptBuilder` emits six prompts: full-body 45°, full-body 90°, head-only facial close-ups front/45°/90°, and a 2×2 isolated prop/material detail grid. 45° means a three-quarter view turned toward screen-left; 90° means a strict profile facing screen-left.
- The formal Qwen path uses one Hero/front-body anchor, two independent body detail samplers, three head samplers, and one four-panel prop sampler. Matching body crops are passed into the corresponding head samplers.
- The one-click text workflow can choose any of the currently registered T2I Hero branches (Qwen, Flux2, Boogu, Krea2, ERNIE, Z-Image, Ideogram4, or Bernini). Qwen Image Edit 2511 remains the fixed consistency engine after the Hero anchor, so model choice does not change the character-card input contract.
- `EZ_CharacterGeometryGate` fails closed on missing or badly mismatched body, head, or prop geometry. `EZ_CharacterCardComposer` then renders the named slots without inventing image content.
- The final layout is `character_card_layout.json`: head front/45°/90°, body front/45°/90°, prop details 1–4, and an automatically sampled color/material reference panel. The head cells use a deterministic upper-face close-up fit. The 4096px layout starts at 5900px high and expands when the palette/material content needs more room.
- The formal one-click path composes on `character_card_layout_base_2k.json` (starts at 2048×2960), then runs `SeedVR2VideoUpscaler` with the sharp DiT/VAE before `SaveImage`, so the saved card is the final high-resolution refinement. The canvas height is content-driven; it is not forced back to the old 2800/5600 height.
- The Fast workflows use the same final template. Their three sampling stages are a body strip, a head strip, and a 2×2 prop grid; the strips are split before the geometry gate, so the final card never displays an old front/back or four-view sheet.
- Titles remain metadata inputs. A blank title may be filled by the API before submission; it is never added to the image-generation prompt.

The standalone `character_card_prompt_sheet_qwen.json` experiment is intentionally separate from these deterministic paths. It sends one pure text prompt to Qwen Image 2512 at 1536×2048 using the stable 20-step branch and saves the single generated sheet directly. It has no crop, split, Composer, geometry gate, or upscale stage; the prompt itself requests the three horizontal bands and the lower detail/color/material panels.

For this standalone workflow, the API automatically applies the dedicated `character_card_sheet` prompt strategy. The user can enter only the role description; the LLM expands it into the final sheet prompt, while a deterministic layout/quality fallback is used if the LLM is unavailable. The existing UI presets — hyperrealistic, realistic photography, anime, and 3D/CG — tune the rendering language without changing the required view order, identity lock, or detail-panel contract. The Qwen text encoder receives the expanded plain prompt rather than the UI's style JSON wrapper.

The Composer's palette panel is a visual reference aid: it extracts dominant subject colors and draws four procedural material-reference cards. Its negative prompt explicitly rejects faces, people, torsos, limbs and full-body figures for the prop row. It is not a semantic material classifier. Real generated-card smoke is still required before claiming visual identity consistency.
