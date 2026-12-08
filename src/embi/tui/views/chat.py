"""Interactive AI chat tab view for the Embi AI TUI."""

import threading

from textual import work
from textual.app import ComposeResult
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import Button, Input, Label, Markdown, Switch

from embi.ai.orchestrator import AIChatSession, AIOrchestrationError
from embi.ai.provider import AIProviderError, create_ai_provider
from embi.ai.tool_registry import ToolRegistry
from embi.config.manager import ConfigManager
from embi.execution.executor import DownloadExecutor
from embi.execution.ytdlp_adapter import YtDlpError
from embi.media.inspector import MediaInspector
from embi.planning.models import DownloadPlan, DownloadResult
from embi.tui.modals import ConfirmDownloadModal, format_plan_summary


class ChatView(Vertical):
    """Wrapper view around AIChatSession with Markdown rendering and modal confirmations."""

    def __init__(self, **kwargs: object) -> None:
        super().__init__(**kwargs)
        self._session: AIChatSession | None = None
        self._busy = False

    def compose(self) -> ComposeResult:
        yield VerticalScroll(id="chat-log")
        with Horizontal(id="chat-input-row"):
            yield Input(
                placeholder="Ask Embi (e.g. Inspect or download a video)...", id="chat-input"
            )
            with Horizontal(classes="switch-row"):
                sw = Switch(value=False, id="chat-auto")
                sw.tooltip = "Automatically confirm AI-initiated downloads without prompting"
                yield sw
                yield Label("Auto-confirm downloads", classes="switch-label")
            yield Button("Send", variant="primary", id="chat-send-btn")
            yield Button("Reset", id="chat-reset-btn")

    def on_mount(self) -> None:
        self._append_message(
            "system",
            "Embi",
            "Chat ready. Ask to inspect media, run diagnostics, or plan/download.",
        )

    def reset_session(self) -> None:
        """Clear the current AI chat session so config updates take effect."""
        self._session = None

    def _append_message(self, css_kind: str, role: str, content: str) -> None:
        log = self.query_one("#chat-log", VerticalScroll)
        block = Vertical(
            Label(role, classes="chat-role"),
            Markdown(content),
            classes=f"chat-msg chat-{css_kind}",
        )
        log.mount(block)
        log.scroll_end(animate=False)

    def _confirm_from_worker(self, plan: DownloadPlan, needs_fallback: bool) -> bool:
        decision: dict[str, bool] = {"ok": False}
        done = threading.Event()

        def _on_dismiss(result: bool | None) -> None:
            decision["ok"] = bool(result)
            done.set()

        self.app.call_from_thread(
            self.app.push_screen,
            ConfirmDownloadModal(plan, needs_fallback_confirm=needs_fallback),
            _on_dismiss,
        )
        done.wait()
        return decision["ok"]

    def _on_plan_from_worker(self, plan: DownloadPlan) -> None:
        self.app.call_from_thread(
            self._append_message,
            "system",
            "Plan",
            f"```\n{format_plan_summary(plan)}\n```",
        )

    def _on_result_from_worker(self, result: DownloadResult) -> None:
        if result.cancelled:
            text = "Download cancelled."
        elif result.success:
            files = "\n".join(f"- `{p}`" for p in result.output_files) or "Saved."
            text = f"Download complete:\n{files}"
        else:
            text = f"Download failed: {result.error_message or 'Unknown error'}"
        self.app.call_from_thread(self._append_message, "system", "Result", text)

    def _ensure_session(self) -> AIChatSession:
        auto = self.query_one("#chat-auto", Switch).value
        if self._session is None or self._session.registry.auto != auto:
            cfg = self.app.embi_config  # type: ignore[attr-defined]
            provider = create_ai_provider(cfg.ai)
            registry = ToolRegistry(
                inspector=MediaInspector(cookies=cfg.download.cookies),
                config=cfg,
                allow_execution=True,
                executor=DownloadExecutor(cookies=cfg.download.cookies),
                interactive=True,
                auto=auto,
                config_path=ConfigManager().config_path,
                on_plan=self._on_plan_from_worker,
                confirm_callback=self._confirm_from_worker,
                on_result=self._on_result_from_worker,
            )
            self._session = AIChatSession(provider=provider, registry=registry, config=cfg)
        return self._session

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "chat-send-btn":
            self._submit_prompt()
        elif event.button.id == "chat-reset-btn":
            self.reset_session()
            self.query_one("#chat-log", VerticalScroll).remove_children()
            self._append_message("system", "Embi", "Session cleared.")

    def on_input_submitted(self, event: Input.Submitted) -> None:
        if event.input.id == "chat-input":
            self._submit_prompt()

    def _submit_prompt(self) -> None:
        if self._busy:
            return
        input_widget = self.query_one("#chat-input", Input)
        message = input_widget.value.strip()
        if not message:
            return
        input_widget.value = ""
        self._append_message("user", "You", message)
        self._send_turn(message)

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        self.query_one("#chat-send-btn", Button).disabled = busy

    @work(thread=True)
    def _send_turn(self, message: str) -> None:
        self.app.call_from_thread(self._set_busy, True)
        try:
            session = self._ensure_session()
            reply = session.send(message)
            self.app.call_from_thread(self._append_message, "assistant", "Embi", reply)
        except (AIProviderError, AIOrchestrationError, YtDlpError) as exc:
            self.app.call_from_thread(self._append_message, "error", "Error", str(exc))
        finally:
            self.app.call_from_thread(self._set_busy, False)
