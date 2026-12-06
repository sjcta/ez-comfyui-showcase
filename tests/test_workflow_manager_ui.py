import json
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class WorkflowManagerUiContractTests(unittest.TestCase):
    def test_drag_handle_stretches_with_workflow_card_height(self):
        css = (ROOT / "static/css/style.css").read_text()

        self.assertIn(".wf-mgr-card .wf-mgr-drag", css)
        self.assertIn("align-self: stretch", css)
        self.assertIn("height: auto", css)
        self.assertIn("align-items: stretch", css)

    def test_workflow_picker_preview_updates_from_completed_jobs(self):
        workflows_js = (ROOT / "static/js/modules/workflows.js").read_text()
        history_js = (ROOT / "static/js/modules/history.js").read_text()
        card_manager_js = (ROOT / "static/js/modules/card_manager.js").read_text()

        self.assertIn("function refreshWorkflowPreviewFromJob", workflows_js)
        self.assertIn("window.CW.refreshWorkflowPreviewFromJob = refreshWorkflowPreviewFromJob", workflows_js)
        self.assertIn("CW.refreshWorkflowPreviewFromJob(job)", history_js)
        self.assertIn("window.CW._onJobDone(job)", card_manager_js)
        self.assertNotIn("CW.refreshWorkflowPreviewFromJob(job)", card_manager_js)
        self.assertNotIn("window.CW.refreshWorkflowPreviewFromJob = _refreshWorkflowPreviewFromJob", history_js)
        self.assertIn("refresh workflow previews after delete failed", history_js)

    def test_workflow_picker_does_not_use_audio_outputs_as_image_thumbnails(self):
        workflows_js = (ROOT / "static/js/modules/workflows.js").read_text()

        self.assertIn("function _workflowPreviewMediaType(item)", workflows_js)
        self.assertIn("function _isWorkflowPreviewImagePath(path)", workflows_js)
        self.assertIn("wav|flac|mp3|m4a|aac|ogg|opus", workflows_js)
        self.assertIn("if (mediaType && mediaType !== 'image') return '';", workflows_js)
        self.assertIn("var meta = (A._wfMeta || {})[job.workflow] || {};", workflows_js)
        self.assertIn("var info = _workflowPreviewInfo(job.workflow, meta, {});", workflows_js)
        self.assertIn("media_type: job.media_type || ''", workflows_js)
        self.assertIn("if (jobSrc) {", workflows_js)

    def test_workflow_picker_preview_reuses_sensitive_blur_treatment(self):
        workflows_js = (ROOT / "static/js/modules/workflows.js").read_text()
        css = (ROOT / "static/css/style.css").read_text()

        self.assertIn("function _isSensitiveWorkflowPreview", workflows_js)
        self.assertIn("preview.classList.toggle('wf-sensitive'", workflows_js)
        self.assertIn("previewInfo.sensitive ? ' wf-sensitive' : ''", workflows_js)
        self.assertIn(".wf-card-preview.wf-sensitive img", css)
        self.assertIn("filter: blur(7px) saturate(.82) brightness(.9)", css)

    def test_new_workflow_marker_is_an_independent_badge(self):
        workflows_js = (ROOT / "static/js/modules/workflows.js").read_text()
        css = (ROOT / "static/css/style.css").read_text()
        meta = json.loads((ROOT / "data/wf_meta.json").read_text())

        self.assertIn("const newBadge = meta.is_new", workflows_js)
        self.assertIn('class="wf-new-badge"', workflows_js)
        self.assertIn('class="wf-new-badge wf-new-badge-inline"', workflows_js)
        self.assertIn('data-is-new="${meta.is_new ? \'true\' : \'false\'}"', workflows_js)
        self.assertIn(".wf-new-badge {", css)
        workflow_name = "t2v_ltx25_distilled_nvfp4.json"
        self.assertNotIn("NEW", meta[workflow_name]["tags"])
        self.assertTrue(meta[workflow_name]["is_new"])
        self.assertEqual(meta[workflow_name]["sort_order"], -1)

    def test_workflow_thumbnail_upload_busts_reused_urls(self):
        workflows_js = (ROOT / "static/js/modules/workflows.js").read_text()

        self.assertIn("var _wfThumbBust = {}", workflows_js)
        self.assertIn("var _wfThumbBustSeq = 0", workflows_js)
        self.assertIn("function _setWorkflowThumbnailBust", workflows_js)
        self.assertIn("function _workflowThumbnailUrl", workflows_js)
        self.assertIn("_setWorkflowThumbnailBust(A._wfEditFilename, thumbRel)", workflows_js)
        self.assertIn("syncWfThumbPreview(_workflowThumbnailUrl(thumbRel, A._wfEditFilename))", workflows_js)

    def test_workflow_edit_tags_drag_and_save_in_rendered_order(self):
        workflows_js = (ROOT / "static/js/modules/workflows.js").read_text()
        css = (ROOT / "static/css/style.css").read_text()
        html = (ROOT / "static/index.html").read_text()

        self.assertIn("function _createWfEditTag(tagsDiv, value)", workflows_js)
        self.assertIn("function _beginWfEditTagRename(tagsDiv, span)", workflows_js)
        self.assertIn("span.addEventListener('dblclick'", workflows_js)
        self.assertIn("event.key === 'Escape'", workflows_js)
        self.assertIn("event.key === 'Enter'", workflows_js)
        self.assertIn("标签已存在", workflows_js)
        self.assertIn("span.draggable = true", workflows_js)
        self.assertIn("span.addEventListener('dragstart'", workflows_js)
        self.assertIn("span.addEventListener('pointerdown'", workflows_js)
        self.assertIn("document.elementFromPoint(clientX, clientY)", workflows_js)
        self.assertIn("tagsDiv.insertBefore(tag, insertAfter ? target.nextElementSibling : target)", workflows_js)
        self.assertIn("const tags = [...$('#wfEditTags').querySelectorAll('.wf-edit-tag')].map((el) => el.dataset.tag)", workflows_js)
        self.assertIn("tagsDiv.appendChild(_createWfEditTag(tagsDiv, val))", workflows_js)
        self.assertIn("tagsDiv.appendChild(_createWfEditTag(tagsDiv, t))", workflows_js)
        self.assertIn('aria-label="工作流标签，可拖动调整顺序"', html)
        self.assertIn("cursor: grab", css)
        self.assertIn(".wf-edit-tag.is-dragging", css)
        self.assertIn(".wf-edit-tag.is-drag-over", css)
        self.assertIn(".wf-edit-tag.is-editing", css)
        self.assertIn(".wf-edit-tag-edit-input", css)

    def test_mobile_workflow_picker_spacing_is_even(self):
        css = (ROOT / "static/css/style.css").read_text()

        self.assertIn("gap: 14px", css)
        self.assertIn("padding: 6px 16px 18px", css)
        self.assertIn("scroll-padding-left: 16px", css)
        self.assertNotIn("gap: 8px; padding: 0 12px 16px", css)

    def test_workflow_picker_horizontal_drag_does_not_snap_back(self):
        css = (ROOT / "static/css/style.css").read_text()
        ui_js = (ROOT / "static/js/modules/ui.js").read_text()

        self.assertRegex(css, r"\.wf-grid\{[^}]*scroll-snap-type:\s*none")
        self.assertRegex(css, r"\.wf-grid \.wf-card\{[^}]*scroll-snap-align:\s*none")
        self.assertNotRegex(css, r"\.wf-grid[^}]*scroll-snap-type:\s*x mandatory")
        self.assertNotRegex(css, r"\.wf-grid \.wf-card[^}]*scroll-snap-align:\s*start")
        self.assertIn("var threshold = 6", ui_js)
        self.assertIn("hasDragged", ui_js)
        self.assertIn("if (Math.abs(walk) < threshold) return;", ui_js)

    def test_workflow_picker_vertical_wheel_scrolls_horizontally(self):
        ui_js = (ROOT / "static/js/modules/ui.js").read_text()

        self.assertIn("function wheelDeltaPx(e)", ui_js)
        self.assertIn("function canWheelHorizontally(delta)", ui_js)
        self.assertIn('el.addEventListener("wheel"', ui_js)
        self.assertIn("e.preventDefault();", ui_js)
        self.assertIn("el.scrollLeft += dominant;", ui_js)
        self.assertIn("{ passive: false }", ui_js)
        self.assertIn("el.dataset.dragScrollBound", ui_js)

    def test_workflow_titles_use_custom_name_before_filename_fallback(self):
        workflows_js = (ROOT / "static/js/modules/workflows.js").read_text()
        node_editor_js = (ROOT / "static/js/modules/node-editor.js").read_text()
        auth_js = (ROOT / "static/js/modules/auth.js").read_text()

        self.assertIn("function workflowDisplayName(fname, meta)", workflows_js)
        self.assertIn("var custom = String((meta && meta.name) || '').trim();", workflows_js)
        self.assertIn("if (custom) return custom;", workflows_js)
        self.assertIn("return String(fname || '').replace(/\\.json$/i, '');", workflows_js)
        self.assertIn("genTitleText.textContent = displayName + ' 任务面板';", workflows_js)
        self.assertIn("if (ws) ws.textContent = displayName;", workflows_js)
        self.assertIn("window.CW.workflowDisplayName = workflowDisplayName;", workflows_js)
        self.assertIn("$('#wfEditName').value = String(meta.name || '').trim();", workflows_js)
        self.assertIn("CW.workflowDisplayName(fname)", node_editor_js)
        self.assertIn("CW.workflowDisplayName(workflow, meta)", auth_js)
        self.assertNotIn("name.replace('.json', '') + ' 快速出图'", workflows_js)
        self.assertNotIn("displayName + ' 快速出图'", workflows_js)

    def test_main_titles_use_task_panel_language(self):
        html = (ROOT / "static/index.html").read_text()
        generate_js = (ROOT / "static/js/modules/generate.js").read_text()

        self.assertIn("任务列表", html)
        self.assertIn("所有任务", html)
        self.assertIn("我的任务", html)
        self.assertIn('<span id="genTitleText">任务面板</span>', html)
        self.assertIn("CW.icon('zap') + ' 任务面板", generate_js)
        self.assertNotIn("> 出图历史</span>", html)

    def test_workflow_tabs_are_drag_scrollable(self):
        app_js = (ROOT / "static/js/app.js").read_text()
        ui_js = (ROOT / "static/js/modules/ui.js").read_text()
        css = (ROOT / "static/css/style.css").read_text()

        self.assertIn("window.CW.initDragScroll('#wfTabs');", app_js)
        self.assertIn("suppressClick", ui_js)
        self.assertIn('el.addEventListener("click"', ui_js)
        self.assertIn("e.stopImmediatePropagation", ui_js)
        self.assertIn(".wf-tabs.dragging", css)

    def test_workflow_tabs_use_primary_metadata_tag_before_filename_guess(self):
        workflows_js = (ROOT / "static/js/modules/workflows.js").read_text()
        app_js = (ROOT / "static/js/app.js").read_text()
        css = (ROOT / "static/css/style.css").read_text()

        self.assertIn("function _primaryWorkflowTag(fname, meta)", workflows_js)
        self.assertIn("return tags[0] || (typeTag ? typeTag.text : '其他');", workflows_js)
        self.assertNotIn("const mainTag = typeTag ? typeTag.text : (tags[0] || '其他');", workflows_js)
        self.assertNotIn("const mainTag = typeTag ? typeTag.text : (tags[0] || '');", workflows_js)
        self.assertIn("function tagClassForText(text, fallback)", app_js)
        self.assertIn("if (/视频/.test(t)) return 'wf-tag-video';", app_js)
        self.assertIn(".wf-tag-video", css)
        self.assertIn(".wf-tab-video.active", css)
        self.assertIn('[data-cat*="视频"]', css)


if __name__ == "__main__":
    unittest.main()
