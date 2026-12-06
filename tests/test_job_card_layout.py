from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[1]


def _css_block(css, selector):
    pattern = re.compile(r"%s\s*\{([^}]*)\}" % re.escape(selector), re.MULTILINE)
    return "\n".join(match.group(1) for match in pattern.finditer(css))


class JobCardLayoutContractTests(unittest.TestCase):
    def test_job_cards_share_history_card_height(self):
        css = (ROOT / "static/css/style.css").read_text()

        history_block = _css_block(css, ".gi:not(.job-card)")
        job_block = _css_block(css, ".gi.job-card")

        self.assertIn("height: 280px", history_block)
        self.assertIn("height: 280px", job_block)
        self.assertIn("overflow: hidden", job_block)

    def test_job_placeholders_do_not_use_content_height(self):
        css = (ROOT / "static/css/style.css").read_text()

        masonry_img_block = _css_block(css, ".masonry .gi.job-card .gi-img")
        placeholder_block = _css_block(css, ".gi.job-card .gi-img.job-placeholder")
        error_placeholder_block = _css_block(css, ".gi.job-card.error .gi-img.job-placeholder")
        info_block = _css_block(css, ".gi.job-card .gi-info")

        self.assertIn("min-height: 0", masonry_img_block)
        self.assertIn("aspect-ratio: auto", placeholder_block)
        self.assertIn("box-sizing: border-box", placeholder_block)
        self.assertIn("padding: 36px 10px 92px", placeholder_block)
        self.assertIn("padding: 46px 12px 104px", error_placeholder_block)
        self.assertIn("position: absolute", info_block)
        self.assertIn("bottom: 0", info_block)

    def test_error_job_card_actions_use_stacked_layout(self):
        css = (ROOT / "static/css/style.css").read_text()

        error_overlay_block = _css_block(css, ".gi.job-card.error .job-status-overlay")
        error_retry_block = _css_block(css, ".gi.job-card.error .gi-retry-row")
        error_delete_block = _css_block(css, ".gi.job-card.error .gi-del")
        error_icon_block = _css_block(css, ".gi.job-card.error .gi-img.job-placeholder::before")

        self.assertIn("position: static", error_overlay_block)
        self.assertIn("order: 2", error_overlay_block)
        self.assertIn("order: 3", error_retry_block)
        self.assertIn("pointer-events: auto", error_retry_block)
        self.assertIn("top: 8px", error_delete_block)
        self.assertIn("right: 8px", error_delete_block)
        self.assertIn("order: 1", error_icon_block)

    def test_status_text_wraps_long_recovery_failures(self):
        css = (ROOT / "static/css/style.css").read_text()

        base_block = _css_block(css, ".job-status-text")
        error_block = _css_block(css, ".job-status-text.error")
        queued_block = _css_block(css, ".job-status-text.queued")
        preparing_block = _css_block(css, ".job-status-text.preparing")
        submitting_block = _css_block(css, ".job-status-text.submitting")

        self.assertIn("white-space: nowrap", base_block)
        self.assertIn("white-space: normal", error_block)
        self.assertIn("overflow-wrap: anywhere", error_block)
        self.assertIn("text-overflow: clip", error_block)
        self.assertIn("white-space: normal", queued_block)
        self.assertIn("overflow-wrap: anywhere", queued_block)
        self.assertIn("text-overflow: clip", queued_block)
        self.assertIn("white-space: normal", preparing_block)
        self.assertIn("overflow-wrap: anywhere", preparing_block)
        self.assertIn("text-overflow: clip", preparing_block)
        self.assertIn("white-space: normal", submitting_block)
        self.assertIn("overflow-wrap: anywhere", submitting_block)
        self.assertIn("text-overflow: clip", submitting_block)

    def test_job_card_uses_task_status_labels(self):
        history_js = (ROOT / "static/js/modules/history.js").read_text()
        poll_manager_js = (ROOT / "static/js/modules/poll_manager.js").read_text()

        self.assertIn("return '任务失败';", history_js)
        self.assertIn("return '任务暂停';", history_js)
        self.assertIn("return '任务成功';", history_js)
        self.assertIn("title=\"${escA(detail)}\"", history_js)
        self.assertIn("error: ['任务失败', 'error']", poll_manager_js)
        self.assertIn("paused: ['任务暂停', 'queued']", poll_manager_js)
        self.assertIn("done: ['任务成功', 'done']", poll_manager_js)

    def test_running_job_card_splits_current_work_and_overall_progress(self):
        history_js = (ROOT / "static/js/modules/history.js").read_text()

        self.assertIn("function _jobStatusDisplayLabel(j, detail)", history_js)
        self.assertIn("function _jobDetailNodeLabel(detail)", history_js)
        self.assertIn("function _jobCurrentNodeLabel(j, detail)", history_js)
        self.assertIn("function _jobProgressLabel(j)", history_js)
        self.assertIn("function _jobProgressBarHtml(j)", history_js)
        self.assertIn("const detailNode = _jobDetailNodeLabel(detail);", history_js)
        self.assertIn("const nodeLabel = status === 'generating' ? _jobCurrentNodeLabel(j, detail) : '';", history_js)
        self.assertIn("return msg.replace(/\\.{3,}/g, '').trim();", history_js)
        self.assertIn("return nodeLabel || label;", history_js)
        self.assertIn("return `${Math.round(_jobProgressPct(j))}%`;", history_js)
        self.assertNotIn("整体进度", history_js)
        self.assertNotIn("job-overall-progress", history_js)
        self.assertIn("<span class=\"gi-progress-label\">${escH(label)}</span>", history_js)
        self.assertIn("const statusLabel = _jobStatusDisplayLabel(j, statusMsg);", history_js)
        self.assertIn("const label = _jobStatusDisplayLabel(job, detail);", history_js)
        self.assertIn("const isExecutionJob = _isExecutionJobStatus(j.status);", history_js)
        self.assertIn("job-card-running", history_js)

    def test_remote_status_only_hides_stale_progress(self):
        history_js = (ROOT / "static/js/modules/history.js").read_text()
        status_js = (ROOT / "static/js/modules/status.js").read_text()

        self.assertIn("function _jobHasLiveProgress(j)", history_js)
        self.assertIn("tracking.progress_source !== 'remote_status'", history_js)
        self.assertIn("tracking.progress_source === 'websocket'", history_js)
        self.assertIn("if (!_jobHasLiveProgress(j)) return label;", history_js)
        self.assertIn("if (!_jobHasLiveProgress(j)) return '';", history_js)
        self.assertIn("const label = _jobProgressLabel(j);", history_js)
        self.assertIn("if (!label) return '';", history_js)
        self.assertIn("style=\"--progress-pct:${pct}%\"", history_js)
        self.assertIn("const showLiveProgress = _jobHasLiveProgress(job);", history_js)
        self.assertIn("function _jobHasLiveProgress(job)", status_js)
        self.assertIn("tracking.progress_source !== 'remote_status'", status_js)

    def test_zero_progress_generating_card_keeps_visible_activity_bar(self):
        css = (ROOT / "static/css/style.css").read_text()
        history_js = (ROOT / "static/js/modules/history.js").read_text()
        card_manager = (ROOT / "static/js/modules/card_manager.js").read_text()

        unknown_block = _css_block(css, ".gi-progress-top.progress-unknown .gi-progress-fill")
        self.assertIn("min-width: 34%", unknown_block)
        self.assertIn("animation: gi-progress-unknown", unknown_block)
        self.assertIn("_jobProgressClass(j)", history_js)
        self.assertIn("classList.toggle('progress-unknown'", history_js)
        self.assertNotIn("_jobProgressClass(j)", card_manager)

    def test_execution_cards_share_one_visual_state(self):
        css = (ROOT / "static/css/style.css").read_text()
        history_js = (ROOT / "static/js/modules/history.js").read_text()
        self.assertIn(".gi.job-card.job-card-running", css)
        self.assertIn(".gi.job-card.job-card-running .gi-img.job-placeholder", css)
        self.assertIn(".gi.job-card.job-card-running .gi-timer-row", css)
        self.assertIn(".gi-progress-label", css)
        self.assertIn("Every active state uses the same spinner → current node → runtime order.", history_js)

    def test_running_timer_is_plain_execution_text(self):
        css = (ROOT / "static/css/style.css").read_text()
        history_js = (ROOT / "static/js/modules/history.js").read_text()

        self.assertNotIn("gi-timer-prefix", history_js)
        self.assertNotIn("已运行", css)
        self.assertNotIn(".job-overall-progress", css)
        timer_block = _css_block(css, ".gi.job-card.job-card-running .gi-timer-row")
        self.assertIn("padding: 0", timer_block)
        self.assertIn("text-align: center", timer_block)


if __name__ == "__main__":
    unittest.main()
