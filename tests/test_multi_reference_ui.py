from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class MultiReferenceUiTests(unittest.TestCase):
    def test_single_multi_reference_mode_preserves_first_reference(self):
        generate_js = (ROOT / "static/js/modules/generate.js").read_text()

        self.assertIn("function _ensureMultiRefsStartWithSingleReference()", generate_js)
        self.assertIn("function _syncSingleReferenceFromFirstMultiRef(trimMulti)", generate_js)
        self.assertIn("if (nextMode === 'multi') _ensureMultiRefsStartWithSingleReference();", generate_js)
        self.assertIn("else _syncSingleReferenceFromFirstMultiRef(true);", generate_js)
        self.assertIn("if (_imageReferenceModeNeedsMultiRefs(_currentImageReferenceMode())) {\n        _ensureMultiRefsStartWithSingleReference();", generate_js)
        self.assertIn("if (!document.querySelector('[data-i2i-unified-refs=\"1\"]') && !_imageReferenceModeNeedsMultiRefs(_currentImageReferenceMode())) {\n          _syncSingleReferenceFromFirstMultiRef(true);", generate_js)

    def test_multi_reference_limits_and_prompt_mentions_are_rendered(self):
        generate_js = (ROOT / "static/js/modules/generate.js").read_text()
        css = (ROOT / "static/css/style.css").read_text()

        self.assertIn("id=\"multiRefsLimitHint\"", generate_js)
        self.assertIn("data-min-refs", generate_js)
        self.assertIn("上限 ' + escH(String(maxRefs)) + ' 张", generate_js)
        self.assertIn("id=\"promptRefMentionMenu\"", generate_js)
        self.assertIn("function _initPromptReferenceMentions()", generate_js)
        self.assertIn("function _promptReferenceMentionsEnabled()", generate_js)
        self.assertIn("if (!_promptReferenceMentionsEnabled())", generate_js)
        self.assertIn("function _compilePromptReferenceBindings(prompt)", generate_js)
        self.assertIn("Multi-reference image binding:", generate_js)
        self.assertIn("function _invalidPromptReferenceMentions(prompt)", generate_js)
        self.assertIn("function _multiRefCapacitySnapshot()", generate_js)
        self.assertIn("data-ref-capacity-hint", generate_js)
        self.assertIn("_multiRefUploadCapacityAvailable()", generate_js)
        self.assertIn("window.CW.getReferenceCapacity", generate_js)
        self.assertIn("提示词中的 ' + invalidMentions.join('、') + ' 没有对应参考素材", generate_js)
        self.assertIn("prompt-ref-mention-menu", css)
        self.assertIn("function _promptMentionCaretPosition(input)", generate_js)
        self.assertIn("function _positionPromptReferenceMenu(input)", generate_js)
        self.assertIn("menu.setAttribute('data-item-count', String(items.length));", generate_js)
        self.assertIn("grid-template-columns: repeat(auto-fit, minmax(145px, 1fr));", css)
        self.assertIn("position: absolute;", css)
        self.assertIn("multi-ref-token", css)
        self.assertIn("hint: f.hint,", generate_js)

    def test_prompt_reference_and_camera_tokens_are_inserted_as_rich_chips(self):
        generate_js = (ROOT / "static/js/modules/generate.js").read_text()
        css = (ROOT / "static/css/style.css").read_text()

        self.assertIn('id="promptInputEditor" class="prompt-input-editor" contenteditable="true"', generate_js)
        self.assertIn("function _promptInputTokenMarkup(text)", generate_js)
        self.assertIn("@(?:图片|视频|音频|图)(?:\\d+)?", generate_js)
        self.assertIn("prompt-inline-token-reference", generate_js)
        self.assertIn("prompt-inline-token-camera", generate_js)
        self.assertIn("function _initPromptInputEditor()", generate_js)
        self.assertIn("data-prompt-value", generate_js)
        self.assertIn("function _promptInputSetSelection(input, start, end)", generate_js)
        self.assertIn('class="prompt-input-value"', generate_js)
        self.assertIn("input.value = _promptInputValue(editor);", generate_js)
        self.assertNotIn("Object.defineProperty(input, 'value'", generate_js)
        self.assertIn(".prompt-input-editor", css)
        self.assertIn(".prompt-input-editor .prompt-inline-token", css)
        self.assertIn(".prompt-inline-token-reference", css)
        self.assertIn(".prompt-inline-token-camera", css)
        self.assertIn("contenteditable=\"false\"", generate_js)
        self.assertIn("prompt-camera-options-stack", generate_js)
        self.assertIn("prompt-camera-groups", generate_js)
        self.assertNotIn("prompt-camera-menu-tabs", generate_js)
        self.assertIn("function _promptCameraCombinationEntries(text)", generate_js)
        self.assertIn("function _promptCameraCombinationValue(label, selections)", generate_js)
        self.assertIn("function _compilePromptCameraBindings(prompt)", generate_js)
        self.assertIn("return '#设备' + letters;", generate_js)
        self.assertIn("设备：' + device.prompt", generate_js)
        self.assertIn("镜头：' + lens.prompt", generate_js)
        self.assertIn("光圈：' + aperture.prompt", generate_js)
        self.assertIn("mobileStep: 'device'", generate_js)
        self.assertIn("_promptCameraSelectOption(input, groupId, optionId)", generate_js)
        self.assertIn("is-mobile-step-active", generate_js)
        self.assertIn("function _promptCameraDeviceVisual(option)", generate_js)
        self.assertIn("lens_24mm", generate_js)
        self.assertIn("lens_200mm", generate_js)
        self.assertIn("lens_tilt_shift", generate_js)
        self.assertIn("lens_fisheye", generate_js)
        self.assertIn("aperture_f56", generate_js)
        self.assertIn("aperture_f11", generate_js)
        self.assertIn(".prompt-camera-device-visual", css)
        self.assertIn(".prompt-camera-options-stack", css)
        self.assertIn(".prompt-camera-group-panel", css)
        self.assertIn(".prompt-camera-selection-status", css)
        self.assertIn("grid-template-columns: repeat(3, minmax(0, 1fr));", css)
        self.assertIn("@media (max-width: 600px)", css)
        self.assertIn(".prompt-camera-group-panel.is-mobile-step-active", css)
        self.assertIn("max-height: min(320px, calc(100dvh - 24px));", css)
        self.assertNotIn("promptCameraTokensHtml", generate_js)

    def test_multi_only_workflow_defaults_to_multi_reference_mode(self):
        generate_js = (ROOT / "static/js/modules/generate.js").read_text()

        self.assertIn("multiSection.getAttribute('data-generic-single-image') === '1' ? 'single' : 'multi';", generate_js)

    def test_i2i_references_share_the_prompt_input_and_auto_select_mode(self):
        generate_js = (ROOT / "static/js/modules/generate.js").read_text()
        css = (ROOT / "static/css/style.css").read_text()

        self.assertIn('data-i2i-unified-refs="1"', generate_js)
        self.assertIn("return _multiUploadedRefNames().length > 1 ? 'multi' : 'single';", generate_js)
        self.assertIn("var isI2IUnified = !!(i2iUnifiedReferenceField", generate_js)
        self.assertIn("_multiRefsFieldHtml(i2iUnifiedReferenceField, false, true)", generate_js)
        self.assertIn('data-i2i-add-media="1"', generate_js)
        self.assertIn("genericUnifiedMedia = !!", generate_js)
        self.assertIn("if (!document.querySelector('[data-i2i-unified-refs=\"1\"]')", generate_js)
        self.assertIn("var unifiedI2I = !!", generate_js)
        self.assertIn(".i2i-prompt-media", css)
        self.assertIn(".i2i-prompt-add-media", css)
        self.assertIn(".i2i-prompt-media.has-media .i2i-prompt-media-toolbar", css)
        self.assertIn(".i2i-media-add-tile", css)

    def test_multi_reference_validation_uses_declared_minimum(self):
        generate_js = (ROOT / "static/js/modules/generate.js").read_text()

        self.assertIn("function _minimumRequiredMultiReferences()", generate_js)
        self.assertIn("section.dataset.minRefs", generate_js)
        self.assertIn("refs.length < minRefs", generate_js)
        self.assertIn("needsMulti && minRefs > 0", generate_js)
        self.assertIn("rawMinRefs == null || rawMinRefs === '' ? 2", generate_js)
        self.assertNotIn("refs.length < 2", generate_js)

    def test_minimax_h3_dimensions_use_video_ratio_controls(self):
        generate_js = (ROOT / "static/js/modules/generate.js").read_text()
        css = (ROOT / "static/css/style.css").read_text()

        self.assertIn("MINIMAX_H3_RESOLUTION_PRESETS", generate_js)
        self.assertIn("MINIMAX_H3_RATIO_PRESETS", generate_js)
        self.assertIn("[480, 864, '9:16'", generate_js)
        self.assertIn("[576, 736, '3:4'", generate_js)
        self.assertIn("[640, 640, '1:1'", generate_js)
        self.assertIn("[736, 576, '4:3'", generate_js)
        self.assertIn("[864, 480, '16:9'", generate_js)
        self.assertIn("[640, 1120, '9:16'", generate_js)
        self.assertIn("[1120, 640, '16:9'", generate_js)
        self.assertIn("name: 'minimax-h3-video'", generate_js)
        self.assertIn("[768, 1376, '9:16'", generate_js)
        self.assertIn("[1376, 768, '16:9'", generate_js)
        self.assertIn("[1088, 1920, '9:16'", generate_js)
        self.assertIn("[1920, 1088, '16:9'", generate_js)
        self.assertIn("function _applyH3ResolutionQuality(value)", generate_js)
        self.assertIn("data-type=\"h3_resolution_quality\"", generate_js)
        self.assertIn("['0.4MP', '0.7MP', '1MP', '2MP']", generate_js)
        self.assertIn("function h3QualityControlHtml()", generate_js)
        self.assertIn("class=\"fg h3-quality-fg\" data-h3-quality-control", generate_js)
        self.assertIn("html += h3QualityControlHtml();", generate_js)
        self.assertIn("// Rendered immediately before the H3 duration control", generate_js)
        self.assertIn("fixedPresets: true", generate_js)
        self.assertIn("官方' + quality + '尺寸（宽高按32像素对齐）", generate_js)
        self.assertIn("MiniMaxH3.*(?:ToVideo|Video)", generate_js)
        self.assertIn("grid-template-columns: repeat(4, minmax(0, 1fr));", css)
        self.assertIn(".h3-quality-options {\n    max-width: none;\n    gap: 2px;", css)
        self.assertIn(".h3-quality-btn {\n    min-width: 0;\n    padding: 4px 2px;\n    white-space: nowrap;", css)

    def test_minimax_h3_optional_media_inputs_are_supported(self):
        generate_js = (ROOT / "static/js/modules/generate.js").read_text()

        self.assertIn("if (!refVal && f.required !== false)", generate_js)
        self.assertIn("input[data-type=\"h3_duration\"]", generate_js)
        self.assertIn("const h3Audio = $('#refAudioValue')?.value || '';", generate_js)
        self.assertIn("MiniMax-H3 参考音频不能单独使用，请上传参考图或参考视频", generate_js)
        self.assertNotIn("MiniMax-H3 至少需要 1 张参考图或 1 个参考视频", generate_js)
        self.assertIn("f && f.min != null ? parseInt(f.min, 10) : 2", generate_js)

    def test_minimax_h3_uses_one_mixed_media_reference_zone_and_at_mentions(self):
        generate_js = (ROOT / "static/js/modules/generate.js").read_text()
        css = (ROOT / "static/css/style.css").read_text()

        self.assertIn('data-h3-unified-refs="1"', generate_js)
        self.assertIn("'image/*,video/*,audio/*", generate_js)
        self.assertIn("function _applyUploadedH3References(files, fileInput)", generate_js)
        self.assertIn("if (unifiedH3 || unifiedGeneric) await _applyUploadedH3References", generate_js)
        self.assertNotIn('data-h3-allow-video="', generate_js)
        self.assertIn("参考视频会自动规范化为 H3 的 24fps 运行格式", generate_js)
        self.assertIn("class=\"h3-prompt-media\"", generate_js)
        self.assertIn("data-h3-add-media=\"1\"", generate_js)
        self.assertNotIn("h3-media-type-badge", generate_js)
        self.assertIn("class=\"h3-media-add-tile\"", generate_js)
        self.assertIn("section.classList.toggle('has-media', hasMedia)", generate_js)
        self.assertIn("var root = (zone.closest && zone.closest('#multiRefSection')) || zone;", generate_js)
        self.assertIn("root.addEventListener('click'", generate_js)
        self.assertIn(".h3-prompt-media", css)
        self.assertIn(".h3-prompt-add-media", css)
        self.assertIn(".h3-prompt-media.has-media .h3-prompt-media-toolbar", css)
        self.assertIn(".h3-media-add-tile", css)
        self.assertNotIn(".h3-media-type-badge", css)
        self.assertIn("token: '@视频1'", generate_js)
        self.assertIn("token: '@音频1'", generate_js)
        self.assertIn("nativeToken: '<Video 1>'", generate_js)
        self.assertIn("soundtrackToken: '<Audio 1>'", generate_js)
        self.assertIn("@(?:图|视频|音频)\\d+", generate_js)
        self.assertIn("prompt-ref-media-video", css)
        self.assertIn("h3-media-ref-audio", css)

    def test_reference_resources_insert_at_mentions_into_prompt(self):
        generate_js = (ROOT / "static/js/modules/generate.js").read_text()
        css = (ROOT / "static/css/style.css").read_text()

        self.assertIn("function _insertPromptReferenceFromResource(resourceItem)", generate_js)
        self.assertIn("_insertPromptReferenceMention(input, token);", generate_js)
        self.assertIn("data-ref-token=\"' + escA(_promptReferenceLabel(index)) + '\"", generate_js)
        self.assertIn('data-ref-token="@视频1"', generate_js)
        self.assertIn('data-ref-token="@音频1"', generate_js)
        self.assertIn("e.target.closest('.multi-ref-item[data-ref-token]')", generate_js)
        self.assertIn("root.addEventListener('keydown'", generate_js)
        self.assertIn(".bernini-ref-item[data-ref-token]", css)
        self.assertIn("cursor: pointer", css)

    def test_reference_images_support_drag_reordering_without_rewriting_prompt_text(self):
        generate_js = (ROOT / "static/js/modules/generate.js").read_text()
        css = (ROOT / "static/css/style.css").read_text()

        self.assertIn("function _reorderMultiReferenceImages(fromIndex, toIndex)", generate_js)
        self.assertIn('draggable="true" data-multi-ref-image-index="', generate_js)
        self.assertIn("root.addEventListener('dragstart'", generate_js)
        self.assertIn("root.addEventListener('dragover'", generate_js)
        self.assertIn("root.addEventListener('drop'", generate_js)
        self.assertIn("_renderPromptReferenceMenu($('#promptInput'));", generate_js)
        self.assertIn("_syncMultiRefsValue();", generate_js)
        self.assertIn("按住拖动调整顺序", generate_js)
        reorder_body = generate_js.split("function _reorderMultiReferenceImages", 1)[1].split("function _singleReferenceImageValue", 1)[0]
        self.assertNotIn("_setPromptInputValue", reorder_body)
        self.assertIn(".multi-ref-sortable.is-drag-over", css)
        self.assertIn("cursor: grab", css)

    def test_h3_video_resource_uses_first_frame_thumbnail_with_fallback(self):
        generate_js = (ROOT / "static/js/modules/generate.js").read_text()
        css = (ROOT / "static/css/style.css").read_text()

        self.assertIn("data-h3-video-thumbnail", generate_js)
        self.assertIn("class=\"h3-media-ref-video-preview\"", generate_js)
        self.assertIn("/api/input-video/", generate_js)
        self.assertIn("function _initH3VideoRefThumbnail(video)", generate_js)
        self.assertIn("_showRefVideoFirstFrame(video);", generate_js)
        self.assertIn("h3-media-ref-video-fallback", generate_js)
        self.assertIn(".h3-media-ref-video-preview", css)
        self.assertIn("object-fit: cover", css)
        self.assertIn(".h3-media-ref-video.has-frame .h3-media-ref-video-fallback", css)

    def test_other_image_and_video_workflows_use_the_same_prompt_media_surface(self):
        generate_js = (ROOT / "static/js/modules/generate.js").read_text()

        self.assertIn("function _genericPromptMediaFieldHtml(config)", generate_js)
        self.assertIn('data-generic-unified-refs="1"', generate_js)
        self.assertIn("genericUnifiedMedia = !!", generate_js)
        self.assertIn("_genericPromptMediaFieldHtml(genericMediaConfig)", generate_js)
        self.assertIn("data-allow-video", generate_js)
        self.assertIn("data-allow-audio", generate_js)
        self.assertIn("上传后自动存入资源库", generate_js)
        self.assertIn("target === 'h3' || target === 'generic'", generate_js)
        self.assertIn("genericImageField || i2iUnifiedReferenceField || genericVideoField", generate_js)
        self.assertIn("var unifiedGeneric = !!", generate_js)
        self.assertIn("else if (unifiedI2I || unifiedGeneric)", generate_js)

    def test_reference_add_controls_use_yellow_svg_plus_icons(self):
        generate_js = (ROOT / "static/js/modules/generate.js").read_text()
        css = (ROOT / "static/css/style.css").read_text()

        self.assertEqual(generate_js.count("CW.icon('plus', 16)"), 4)
        self.assertNotIn('class="h3-prompt-add-icon">+</span>', generate_js)
        self.assertNotIn('class="i2i-prompt-add-icon">+</span>', generate_js)
        h3_add_css = css[css.index('.h3-prompt-add-media {'):css.index('.h3-prompt-add-media:hover {')]
        h3_tile_css = css[css.index('.h3-media-add-tile {'):css.index('.h3-media-add-tile:hover {')]
        self.assertIn('rgba(245,158,11', h3_add_css)
        self.assertIn('rgba(245,158,11', h3_tile_css)
        self.assertIn('.h3-prompt-add-icon .cw-icon', css)
        self.assertIn('display: block', css)

    def test_reference_remove_controls_use_svg_and_float_over_thumbnail_corner(self):
        generate_js = (ROOT / "static/js/modules/generate.js").read_text()
        css = (ROOT / "static/css/style.css").read_text()

        self.assertEqual(generate_js.count("CW.icon('x', 13)"), 4)
        self.assertNotIn('class="bernini-ref-remove" data-multi-ref-remove="\' + index + \'" title="移除" aria-label="移除">×', generate_js)
        self.assertIn('overflow: visible', css)
        self.assertIn('transform: translate(50%, -50%)', css)
        remove_css = css[css.index('.bernini-ref-remove {'):css.index('.bernini-ref-remove .cw-icon')]
        self.assertIn('background: rgba(0, 0, 0, .58)', remove_css)
        self.assertIn('color: var(--red)', remove_css)
        self.assertIn('.bernini-ref-remove .cw-icon', css)
        self.assertIn('.h3-prompt-media-list {\n  grid-template-columns: repeat(auto-fill, minmax(60px, 1fr));\n  gap: 14px;', css)
        self.assertIn('.i2i-prompt-media-list {\n  display: flex;\n  flex-wrap: wrap;\n  gap: 14px;', css)
        self.assertIn('grid-template-columns: repeat(auto-fill, minmax(56px, 1fr));\n    gap: 14px;', css)
        self.assertIn('align-items: center', css)
        self.assertIn('justify-content: center', css)

    def test_minimax_h3_prompt_optimize_waits_for_reference_uploads(self):
        generate_js = (ROOT / "static/js/modules/generate.js").read_text()

        strategy_start = generate_js.index("async function _runStrategyPromptOptimize")
        strategy_end = generate_js.index("async function runPromptOptimizeChoice", strategy_start)
        strategy_body = generate_js[strategy_start:strategy_end]
        self.assertIn("await _waitForMultiRefsUpload();", strategy_body)
        self.assertIn("await _waitForRefVideoUpload();", strategy_body)
        self.assertIn("await _waitForRefAudioUpload();", strategy_body)
        self.assertLess(
            strategy_body.index("await _waitForMultiRefsUpload();"),
            strategy_body.index("_promptStrategyOptimizationFields(raw)"),
        )


if __name__ == "__main__":
    unittest.main()
