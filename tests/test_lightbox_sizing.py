import pathlib
import re
import unittest


class LightboxSizingTest(unittest.TestCase):
    def test_mobile_lightbox_pinch_does_not_trigger_navigation(self):
        app_js = pathlib.Path("static/js/app.js").read_text()

        self.assertIn("function suppressLightboxNav(ms)", app_js)
        self.assertIn("function isLightboxNavSuppressed()", app_js)
        self.assertIn("e.touches.length > 1", app_js)
        self.assertIn("suppressLightboxNav(800)", app_js)
        self.assertIn("resetLightboxSwipeStart();", app_js)
        self.assertIn("e.target.closest('.lb-nav')", app_js)
        self.assertIn("e.stopImmediatePropagation();", app_js)
        self.assertIn("touchmove", app_js)
        self.assertIn("touchcancel", app_js)

    def test_lightbox_image_supports_pinch_zoom_without_scaling_ui(self):
        js = pathlib.Path("static/js/modules/history.js").read_text()
        css = pathlib.Path("static/css/style.css").read_text()

        self.assertIn("var _lbZoomState", js)
        self.assertIn("function _ensureLightboxImageZoomBound", js)
        self.assertIn("e.touches.length === 2", js)
        self.assertIn("e.preventDefault();", js)
        self.assertIn("e.stopPropagation();", js)
        self.assertIn("_resetLightboxImageZoom();", js)
        self.assertIn("function _lockLightboxZoomBaseSize", js)
        self.assertIn("function _restoreLightboxZoomBaseSize", js)
        self.assertIn("_restoreLightboxZoomBaseSize();", js)
        self.assertIn("baseWidth", js)
        self.assertIn("baseHeight", js)
        self.assertIn("if (!_lbZoomState.baseWidth || !_lbZoomState.baseHeight)", js)
        self.assertIn("_lockLightboxZoomBaseSize();", js)
        self.assertIn("stage.dataset.imageZoomBound", js)
        self.assertIn("stage.classList.contains('lb-image-zoomed')", pathlib.Path("static/js/app.js").read_text())
        self.assertIn("--lb-image-zoom", css)
        self.assertRegex(css, r"\.lb-stage\.lb-image-zoomed\s*\{[^}]*position:\s*fixed", re.S)
        self.assertRegex(css, r"\.lb-stage\.lb-image-zoomed\s*\{[^}]*width:\s*100vw\s*!important", re.S)
        self.assertRegex(css, r"\.lb-stage\.lb-image-zoomed\s*\{[^}]*height:\s*calc\(var\(--vh,\s*1vh\)\s*\*\s*100\)\s*!important", re.S)
        self.assertRegex(css, r"\.lb-stage\.lb-image-zoomed\s+#lbImg,[^{]*\.lb-stage\.lb-image-zoomed\s+#lbFullImg[^{]*\{[^}]*position:\s*absolute", re.S)
        self.assertRegex(css, r"\.lb-stage\.lb-image-zoomed\s+#lbImg,[^{]*\.lb-stage\.lb-image-zoomed\s+#lbFullImg[^{]*\{[^}]*transform:\s*translate\(-50%,\s*-50%\)\s*translate3d\(var\(--lb-image-pan-x\),\s*var\(--lb-image-pan-y\),\s*0\)\s*scale\(var\(--lb-image-zoom\)\)", re.S)
        self.assertNotRegex(css, r"\.lightbox\.lb-image-zoomed", re.S)
        self.assertNotRegex(css, r"\.lb-actions[^}]*var\(--lb-image-zoom\)", re.S)

    def test_lightbox_pinch_tracks_the_live_two_finger_center(self):
        js = pathlib.Path("static/js/modules/history.js").read_text()

        self.assertIn("function _lightboxTouchPoint", js)
        self.assertIn("stageOffsetX", js)
        self.assertIn("stageOffsetY", js)
        self.assertIn("var currentPoint = _lightboxTouchPoint", js)
        self.assertIn(
            "_lbZoomState.x = currentPoint.x - (pinch.anchorX - pinch.x) * ratio;",
            js,
        )
        self.assertIn(
            "_lbZoomState.y = currentPoint.y - (pinch.anchorY - pinch.y) * ratio;",
            js,
        )

    def test_lightbox_prompt_area_copies_prompt_with_toast(self):
        js = pathlib.Path("static/js/modules/history.js").read_text()
        css = pathlib.Path("static/css/style.css").read_text()
        html = pathlib.Path("static/index.html").read_text()

        self.assertIn('id="lbInfo" role="button" tabindex="0"', html)
        self.assertIn("CW.copyLBPrompt(event)", html)
        self.assertIn("function copyLBPrompt", js)
        self.assertIn("navigator.clipboard.writeText", js)
        self.assertIn("document.execCommand('copy')", js)
        self.assertIn("CW.toast('提示词已复制', 'done')", js)
        self.assertIn("window.CW.copyLBPrompt = copyLBPrompt", js)
        self.assertRegex(css, r"\.lb-info\s*\{[^}]*cursor:\s*copy", re.S)

    def test_history_lightbox_uses_record_dimensions_to_prevent_preview_jump(self):
        src = pathlib.Path("static/js/modules/history.js").read_text()

        self.assertRegex(src, r"function\s+_lockLightboxDisplaySize\s*\(")
        self.assertIn("lbImg.style.width", src)
        self.assertIn("expectedSize", src)
        self.assertRegex(
            src,
            r"expectedSize:\s*\{\s*width:\s*h\.width\s*\|\|\s*0,\s*height:\s*h\.height\s*\|\|\s*0\s*\}",
            re.S,
        )

    def test_lightbox_flight_uses_one_final_rect_and_one_clipping_layer(self):
        js = pathlib.Path("static/js/modules/history.js").read_text()
        css = pathlib.Path("static/css/style.css").read_text()

        self.assertIn("var ready = _primeLightboxImage(fullSrc, previewSrc, !hasSourceAnimation, true, expectedSize);", js)
        self.assertIn("var finalSize = size || expectedSize || _sourceImageSize(opts.sourceEl);", js)
        self.assertIn("var gutter = 32;", js)
        self.assertNotIn("isNarrow ? 20 : 32", js)
        self.assertIn("flight.style.transformOrigin = '0 0';", js)
        self.assertIn("flight.style.transform = 'translate3d(0,0,0) scale(1,1)';", js)
        self.assertNotIn("flight.style.left = fromRect.left", js)
        self.assertRegex(css, r"\.lb-stage\s*\{[^}]*overflow:\s*hidden", re.S)
        self.assertRegex(css, r"\.lb-flight\s*\{[^}]*transition:\s*transform\s+380ms", re.S)
        self.assertNotRegex(css, r"\.lb-flight\s*\{[^}]*clip-path", re.S)
        self.assertRegex(css, r"#lbImg,\s*#lbFullImg,\s*#lbVideo\s*\{[^}]*border-radius:\s*inherit", re.S)
        self.assertIn("--lb-final-radius: 18px", css)
        self.assertIn("--lb-final-radius: 14px", css)

    def test_lightbox_uses_blurred_preview_and_fades_in_full_layer(self):
        js = pathlib.Path("static/js/modules/history.js").read_text()
        css = pathlib.Path("static/css/style.css").read_text()
        html = pathlib.Path("static/index.html").read_text()

        self.assertIn('id="lbFullImg"', html)
        self.assertIn('id="lbVideo"', html)
        self.assertIn("function _fadeInLightboxFullImage", js)
        self.assertIn("mediaType", js)
        self.assertIn("fullImg.src = fullSrc", js)
        self.assertIn("fullImg.classList.add('lb-full-visible')", js)
        self.assertIn("lbImg.src = ''", js)
        self.assertIn("function _lockLightboxVideoSize", js)
        self.assertIn("video.onloadedmetadata", js)
        self.assertNotIn("flight.style.filter = 'blur(0px)'", js)
        self.assertIn("flight.style.filter = 'blur(5px)'", js)
        self.assertRegex(css, r"\.lb-flight\s*\{[^}]*filter:\s*blur\(5px\)", re.S)
        self.assertRegex(css, r"#lbImg\.lb-preview\s*\{[^}]*filter:\s*blur\(5px\)", re.S)
        self.assertIn("#lbVideo", css)
        self.assertRegex(css, r"\.lb-stage\.is-video\s+#lbImg,\s*\.lb-stage\.is-video\s+#lbFullImg\s*\{[^}]*display:\s*none", re.S)
        self.assertRegex(css, r"#lbFullImg\s*\{[^}]*opacity:\s*0", re.S)
        self.assertRegex(css, r"#lbFullImg\.lb-full-visible\s*\{[^}]*opacity:\s*1", re.S)

    def test_lightbox_close_defers_image_cleanup_until_after_motion(self):
        js = pathlib.Path("static/js/modules/history.js").read_text()

        self.assertIn("function _cleanupClosedLightbox", js)
        self.assertIn("afterClose: _cleanupClosedLightbox", js)
        close_body = re.search(r"function closeLB\(\)\s*\{(?P<body>.*?)\n  \}", js, re.S)
        self.assertIsNotNone(close_body)
        body = close_body.group("body")
        set_modal_idx = body.index("CW.setModalOpen")
        self.assertNotIn("_resetLightboxFullLayer()", body[:set_modal_idx])
        self.assertNotIn("_clearLightboxDisplaySize()", body[:set_modal_idx])

    def test_lightbox_ignores_stale_animation_callbacks_after_reopen(self):
        js = pathlib.Path("static/js/modules/history.js").read_text()

        self.assertIn("function _isLightboxRequestActive(requestToken)", js)
        self.assertIn("requestToken = requestToken == null ? _lbLoadToken : requestToken;", js)
        self.assertIn("if (!_isLightboxRequestActive(requestToken)) return;", js)
        self.assertIn("var requestToken = _lbLoadToken;", js)
        self.assertIn("}, requestToken);", js)
        self.assertIn("if (token !== _lbLoadToken) return resolve(null);", js)

    def test_lightbox_exposes_click_toggle_image_compare_for_i2i_history(self):
        js = pathlib.Path("static/js/modules/history.js").read_text()
        css = pathlib.Path("static/css/style.css").read_text()
        html = pathlib.Path("static/index.html").read_text()
        sprite = pathlib.Path("static/icons/sprite.svg").read_text()

        self.assertIn('id="lbCompareBtn"', html)
        self.assertIn("图片对比", html)
        self.assertIn('class="lb-action-btn lb-compare"', html)
        self.assertIn("lb-compare-icon", html)
        self.assertIn('href="#icon-compare"', html)
        self.assertIn('id="icon-compare"', sprite)
        self.assertIn('fill="currentColor" stroke="none"', sprite)
        self.assertIn('<path d="M20 11v2"/>', sprite)
        self.assertIn("onclick=\"if(window.CW&&CW.toggleLBCompareImage)", html)
        self.assertNotIn("onmouseenter=\"if(window.CW&&CW.showLBOriginalImage)", html)
        self.assertNotIn("onpointerdown=\"if(window.CW&&CW.showLBOriginalImage)", html)
        self.assertIn("function _historyOriginalImageRef", js)
        self.assertIn("function _syncLightboxCompare", js)
        self.assertIn("function showLBOriginalImage", js)
        self.assertIn("function restoreLBGeneratedImage", js)
        self.assertIn("function toggleLBCompareImage", js)
        self.assertIn("/api/input-image/", js)
        self.assertIn("_syncLightboxCompare(h)", js)
        self.assertIn("window.CW.toggleLBCompareImage = toggleLBCompareImage", js)
        self.assertNotIn("lb-action-row", html)
        self.assertNotIn(".lb-action-row", css)
        self.assertRegex(css, r"\.lb-compare\s*\{[^}]*left:\s*max\(var\(--lb-round-edge-offset\),\s*env\(safe-area-inset-left\)\)", re.S)
        self.assertRegex(css, r"\.lb-compare\s*\{[^}]*bottom:\s*calc\(max\(var\(--lb-round-edge-offset\),\s*env\(safe-area-inset-bottom\)\)\s*\+\s*var\(--lb-round-bottom-offset\)\)", re.S)
        self.assertRegex(css, r"\.lb-compare\.is-active\s*\{[^}]*color:\s*#f59e0b", re.S)

    def test_lightbox_compare_reuses_downloaded_image_resources(self):
        js = pathlib.Path("static/js/modules/history.js").read_text()

        self.assertIn("var _lbCompareResourceCache = {};", js)
        self.assertIn("function _loadLightboxCompareResource(src)", js)
        self.assertIn("fetch(src, { credentials: 'same-origin' })", js)
        self.assertIn("window.URL.createObjectURL(blob)", js)
        self.assertIn("_loadLightboxCompareResource(_lbCompareState.generatedSrc)", js)
        self.assertIn("_loadLightboxCompareResource(_lbCompareState.originalSrc)", js)
        compare_start = js.index("function _setLightboxCompareImage(src, showingOriginal)")
        compare_end = js.index("function _syncLightboxActions", compare_start)
        compare_body = js[compare_start:compare_end]
        self.assertIn("_loadLightboxCompareResource(src).then", compare_body)
        self.assertNotIn("var loader = new Image();", compare_body)

    def test_lightbox_favorite_share_hide_stack_below_delete(self):
        css = pathlib.Path("static/css/style.css").read_text()
        html = pathlib.Path("static/index.html").read_text()

        self.assertLess(html.index('id="lbDeleteBtn"'), html.index('id="lbActions"'))
        self.assertLess(html.index('id="lbFavoriteBtn"'), html.index('id="lbImageShareHomeBtn"'))
        self.assertLess(html.index('id="lbImageShareHomeBtn"'), html.index('id="lbHideBtn"'))
        self.assertLess(html.index('id="lbHideBtn"'), html.index('id="lbProtectionBtn"'))
        self.assertLess(html.index('id="lbProtectionBtn"'), html.index('id="lbShareBtn"'))
        self.assertLess(html.index('id="lbShareBtn"'), html.index('id="lbDownload"'))
        self.assertLess(html.index('id="lbActions"'), html.index('id="lbDownload"'))
        self.assertRegex(css, r"\.lb-actions\s*\{[^}]*left:\s*max\(var\(--lb-round-edge-offset\),\s*env\(safe-area-inset-left\)\)", re.S)
        self.assertRegex(css, r"\.lb-actions\s*\{[^}]*top:\s*calc\(var\(--lb-round-top-offset\)\s*\+\s*var\(--lb-round-step\)\)", re.S)
        self.assertRegex(css, r"\.lb-actions\s*\{[^}]*gap:\s*var\(--lb-round-gap\)", re.S)
        self.assertRegex(css, r"\.lb-actions\s*\{[^}]*flex-direction:\s*column", re.S)
        self.assertRegex(css, r"\.lb-hide\s*\{[^}]*position:\s*static", re.S)
        self.assertRegex(css, r"\.lb-protection\s*\{[^}]*position:\s*static", re.S)
        self.assertRegex(css, r"\.lb-download\s*\{[^}]*right:\s*max\(var\(--lb-round-edge-offset\),\s*env\(safe-area-inset-right\)\)", re.S)
        self.assertRegex(css, r"\.lb-download\s*\{[^}]*bottom:\s*calc\(max\(var\(--lb-round-edge-offset\),\s*env\(safe-area-inset-bottom\)\)\s*\+\s*var\(--lb-round-bottom-offset\)\)", re.S)
        self.assertRegex(css, r"\.lb-image-export-wrap\s*\{[^}]*right:\s*max\(var\(--lb-round-edge-offset\),\s*env\(safe-area-inset-right\)\)", re.S)
        self.assertRegex(css, r"\.lb-image-export-wrap\s*\{[^}]*bottom:\s*calc\(max\(var\(--lb-round-edge-offset\),\s*env\(safe-area-inset-bottom\)\)\s*\+\s*var\(--lb-round-bottom-offset\)\s*\+\s*var\(--lb-round-step\)\)", re.S)

    def test_lightbox_pc_round_buttons_are_doubled_and_mobile_size_is_preserved(self):
        css = pathlib.Path("static/css/style.css").read_text()

        self.assertIn("--lb-round-btn-size: 58px;", css)
        self.assertIn("--lb-round-nav-size: 64px;", css)
        self.assertIn("--lb-round-icon-size: 26px;", css)
        self.assertIn("--lb-round-close-icon-size: 38px;", css)
        self.assertIn("--lb-round-gap: 12px;", css)
        self.assertIn("--lb-round-step: calc(var(--lb-round-btn-size) + var(--lb-round-gap));", css)
        self.assertRegex(css, r"\.lb-action-btn\s*\{[^}]*width:\s*var\(--lb-round-btn-size\)", re.S)
        self.assertRegex(css, r"\.lb-download\s*\{[^}]*width:\s*var\(--lb-round-btn-size\)", re.S)
        self.assertRegex(css, r"\.lb-close\s*\{[^}]*width:\s*var\(--lb-round-btn-size\)", re.S)
        self.assertRegex(css, r"\.lb-video-icon-btn\s*\{[^}]*width:\s*var\(--lb-round-btn-size\)", re.S)
        self.assertRegex(css, r"\.lb-nav\s*\{[^}]*width:\s*var\(--lb-round-nav-size\)", re.S)
        self.assertIn("--lb-round-btn-size: 45px;", css)
        self.assertIn("--lb-round-nav-size: 45px;", css)
        self.assertRegex(css, r"@media \(max-width: 765px\)\s*\{[^}]*--lb-round-btn-size:\s*45px", re.S)

    def test_lightbox_pc_zoom_controls_scale_image_without_resizing_stage(self):
        js = pathlib.Path("static/js/modules/history.js").read_text()
        css = pathlib.Path("static/css/style.css").read_text()
        html = pathlib.Path("static/index.html").read_text()
        sprite = pathlib.Path("static/icons/sprite.svg").read_text()

        self.assertIn('id="lbZoomControls"', html)
        self.assertIn('id="lbZoomRange"', html)
        self.assertIn("CW.setLBImageZoom", html)
        self.assertIn("CW.adjustLBImageZoom", html)
        self.assertIn("CW.resetLBImageZoom", html)
        self.assertIn('href="#icon-minus"', html)
        self.assertIn('href="#icon-plus"', html)
        self.assertIn('id="icon-minus"', sprite)

        self.assertIn("function setLBImageZoom", js)
        self.assertIn("function adjustLBImageZoom", js)
        self.assertIn("function resetLBImageZoom", js)
        self.assertIn("window.CW.setLBImageZoom = setLBImageZoom", js)
        self.assertIn("window.CW.adjustLBImageZoom = adjustLBImageZoom", js)
        self.assertIn("window.CW.resetLBImageZoom = resetLBImageZoom", js)
        self.assertIn("_lbZoomState.mode = 'control';", js)
        self.assertIn("_lbZoomState.mode = 'touch';", js)
        self.assertIn("stage.classList.toggle('lb-image-control-zoomed'", js)
        self.assertIn("stage.classList.toggle('lb-image-zoomed', isZoomed && !isControlZoom)", js)

        self.assertRegex(css, r"\.lb-stage\.lb-image-control-zoomed\s*\{[^}]*overflow:\s*hidden", re.S)
        control_rule = re.search(r"\.lb-stage\.lb-image-control-zoomed\s*\{(?P<body>[^}]*)\}", css, re.S)
        self.assertIsNotNone(control_rule)
        self.assertNotIn("position: fixed", control_rule.group("body"))
        self.assertIn(".lb-stage.lb-image-control-zoomed #lbImg", css)
        self.assertIn(".lb-stage.lb-image-control-zoomed #lbFullImg", css)
        self.assertIn("transform: translate(-50%, -50%) translate3d(var(--lb-image-pan-x), var(--lb-image-pan-y), 0) scale(var(--lb-image-zoom));", css)
        self.assertRegex(css, r"\.lb-zoom-controls\s*\{[^}]*position:\s*absolute", re.S)
        self.assertIn("@media (hover: none) and (pointer: coarse)", css)
        self.assertIn("display: none !important;", css)

    def test_lightbox_fills_viewport_and_keeps_pc_image_centered(self):
        js = pathlib.Path("static/js/modules/history.js").read_text()
        css = pathlib.Path("static/css/style.css").read_text()

        self.assertIn("function _lightboxViewportMaxSize", js)
        self.assertIn("var gutter = 32;", js)
        self.assertIn("var maxW = viewport.width;", js)
        self.assertIn("var maxH = viewport.height;", js)
        self.assertIn("left: (window.innerWidth - finalW) / 2", js)
        self.assertIn("top: (window.innerHeight - finalH) / 2", js)
        self.assertIn("max-width: calc(100vw - 32px);", css)
        self.assertIn("max-height: calc(100dvh - 32px);", css)
        self.assertIn("var maxTop = window.innerHeight - controlHeight - 16;", js)
        self.assertIn("!stage.classList.contains('is-video')", js)

    def test_lightbox_exposes_permission_gated_delete_action_on_left_axis(self):
        js = pathlib.Path("static/js/modules/history.js").read_text()
        css = pathlib.Path("static/css/style.css").read_text()
        html = pathlib.Path("static/index.html").read_text()

        self.assertIn('id="lbDeleteBtn"', html)
        self.assertIn('class="lb-action-btn lb-delete"', html)
        self.assertIn('href="#icon-trash-2"', html)
        self.assertIn("deleteCurrentLightboxItem", html)
        self.assertIn("var deleteBtn = $('#lbDeleteBtn')", js)
        self.assertIn("actionState.canDelete", js)
        self.assertIn("deleteBtn.dataset.historyId", js)
        self.assertIn("function deleteCurrentLightboxItem", js)
        self.assertIn("await delHist(id)", js)
        self.assertIn("renderLB();", js)
        self.assertIn("return { ok: true, deletedIds: deleteIds }", js)
        self.assertIn("window.CW.deleteCurrentLightboxItem = deleteCurrentLightboxItem", js)
        self.assertRegex(css, r"\.lb-delete\s*\{[^}]*left:\s*max\(var\(--lb-round-edge-offset\),\s*env\(safe-area-inset-left\)\)", re.S)
        self.assertRegex(css, r"\.lb-delete\s*\{[^}]*top:\s*var\(--lb-round-top-offset\)", re.S)
        self.assertIn(".lb-delete {\n    left: max(var(--lb-round-edge-offset), env(safe-area-inset-left));\n  }", css)

    def test_lightbox_share_button_opens_image_export_menu(self):
        js = pathlib.Path("static/js/modules/history.js").read_text()
        css = pathlib.Path("static/css/style.css").read_text()
        html = pathlib.Path("static/index.html").read_text()

        self.assertIn('id="lbImageExportMenu"', html)
        self.assertIn('class="lb-action-btn lb-share lb-image-export-toggle"', html)
        self.assertIn('href="#icon-upload"', html)
        self.assertIn('href="#icon-edit"', html)
        self.assertIn('href="#icon-video"', html)
        self.assertIn('href="#icon-scaleup"', html)
        self.assertIn('title="导出到素材库"', html)
        self.assertIn('CW.saveLBMediaToAssetLibrary', html)
        self.assertIn("CW.toggleLBImageExportMenu", html)
        self.assertIn("importLBImage('图生图', event)", html)
        self.assertIn("importLBImage('视频制作', event)", html)
        self.assertIn("importLBImage('放大', event)", html)
        self.assertIn('id="lbImageShareHomeBtn"', html)
        self.assertIn("CW.toggleLBShareHome", html)
        self.assertIn("function toggleLBImageExportMenu", js)
        self.assertIn("function _requestLightboxImageInput", js)
        self.assertIn("function _requestLightboxAsset(expectedType)", js)
        self.assertIn("function saveLBMediaToAssetLibrary", js)
        self.assertIn("API + '/api/upload-' + mediaType", js)
        self.assertIn("function importLBImage(typeText, e)", js)
        self.assertIn("if (!_setImportedReferenceImage(data.filename)) throw new Error('参考图导入失败，请重新选择图生图工作流');", js)
        generate_js = pathlib.Path("static/js/modules/generate.js").read_text()
        self.assertIn("function setImportedReferenceImage(filename)", generate_js)
        self.assertIn("_resetMultiRefs();", generate_js)
        self.assertIn("_addMultiRefFilename(refValue);", generate_js)
        self.assertIn("window.CW.setImportedReferenceImage = setImportedReferenceImage", generate_js)
        self.assertIn("CW.setImportedReferenceImage", js)
        self.assertIn("vInput.dispatchEvent(new Event('input', { bubbles: true }))", js)
        self.assertIn("window.CW.importLBImage = importLBImage", js)
        self.assertIn("window.CW.saveLBMediaToAssetLibrary = saveLBMediaToAssetLibrary", js)
        self.assertIn("window.CW.toggleLBShareHome = toggleLBShareHome", js)
        self.assertIn(".lb-image-export-menu", css)
        self.assertRegex(css, r"\.lb-image-export-menu\s*\{[^}]*right:\s*calc\(100%\s*\+\s*8px\)", re.S)

    def test_lightbox_hide_action_uses_visible_eye_default_and_hidden_eye_off_state(self):
        js = pathlib.Path("static/js/modules/history.js").read_text()
        css = pathlib.Path("static/css/style.css").read_text()
        html = pathlib.Path("static/index.html").read_text()

        self.assertIn('id="lbHideBtn"', html)
        self.assertIn('href="#icon-eye"', html)
        self.assertIn("hideIcon.setAttribute('href', isHidden ? '#icon-eye-off' : '#icon-eye')", js)
        self.assertRegex(css, r"\.lb-hide\s*\{[^}]*color:\s*#fff", re.S)
        self.assertRegex(css, r"\.lb-hide\.is-active\s*\{[^}]*color:\s*#050508", re.S)

    def test_lightbox_exposes_admin_protection_toggle(self):
        js = pathlib.Path("static/js/modules/history.js").read_text()
        auth_js = pathlib.Path("static/js/modules/auth.js").read_text()
        css = pathlib.Path("static/css/style.css").read_text()
        html = pathlib.Path("static/index.html").read_text()
        sprite = pathlib.Path("static/icons/sprite.svg").read_text()

        self.assertIn('id="lbProtectionBtn"', html)
        self.assertIn('class="lb-action-btn lb-protection"', html)
        self.assertIn('href="#icon-shield"', html)
        self.assertIn('symbol id="icon-shield"', sprite)
        self.assertIn("var protectionBtn = $('#lbProtectionBtn')", js)
        self.assertIn("actionState.canProtect", js)
        self.assertIn("protectionBtn.dataset.historyId", js)
        self.assertIn("function toggleHistoryProtection", js)
        self.assertIn("/api/history/${encodeURIComponent(id)}/protection", js)
        self.assertIn("window.CW.toggleLBProtection = toggleLBProtection", js)
        self.assertIn("window.CW.toggleHistoryProtection = toggleHistoryProtection", js)
        self.assertIn("canProtect:", auth_js)
        self.assertRegex(css, r"\.lb-protection\s*\{[^}]*color:\s*#fff", re.S)
        self.assertRegex(css, r"\.lb-protection\.is-active\s*\{[^}]*background:\s*rgba\(245,158,11,.9\)", re.S)


if __name__ == "__main__":
    unittest.main()
