"""The command line remains responsive while each feed runs independently."""

import asyncio
import sys
from datetime import datetime
from importlib import import_module
from urllib.parse import urlsplit

from rich.text import Text
from textual import events, on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.drivers.web_driver import WebDriver
from textual.widgets import Input, Static

from . import equity, macro, plots, views, world
from .backtest import run_backtest
from .clock import ET, is_open
from .commands import FUNCTIONS, Command, parse


class WindowsWebDriver(WebDriver):
    def start_application_mode(self):
        # The server holds stdin open until its child exits. Textual 8.2's
        # Windows reader may still be blocked in os.read after a tab closes.
        self._key_thread.daemon = True
        super().start_application_mode()


class Prompt(Input):
    def on_key(self, event: events.Key):
        if event.key in ("up", "down"):
            event.stop()
            event.prevent_default()
            self.app.recall(-1 if event.key == "up" else 1)


class Panel(VerticalScroll):
    """Reflow once Textual has assigned the new panel dimensions."""

    _drawn_size = None

    def on_resize(self, event: events.Resize):
        # The app's resize event arrives before the layout pass. A panel's
        # virtual content can also trigger a resize without changing its box.
        if self.content_size != self._drawn_size and hasattr(self.app, "prompt"):
            self._drawn_size = self.content_size
            if self.id == "world":
                self.app.draw_world()
            elif self.id == "news":
                self.app.draw_news()
            else:
                self.app.draw_main()


class Terminal(App):
    TITLE = "Munshi Terminal"
    CSS_PATH = "terminal.tcss"
    ENABLE_COMMAND_PALETTE = False

    def get_driver_class(self):
        driver = super().get_driver_class()
        if sys.platform == "win32":
            # OpenBB checks its version via a git subprocess. On Windows that
            # subprocess can block inheriting stdin during Textual's pipe read.
            import_module("openbb_core.app.version")
            if driver is WebDriver:
                return WindowsWebDriver
        return driver

    BINDINGS = [
        Binding(key, f"execute('{code}')", priority=True)
        for key, code in {
            "f1": "HELP",
            "f2": "WEI",
            "f3": "ECO",
            "f4": "BT",
            "f5": "REFRESH",
        }.items()
    ] + [
        Binding("escape", "focus_prompt", priority=True),
        Binding("pageup", "page(-1)", priority=True),
        Binding("pagedown", "page(1)", priority=True),
        Binding("ctrl+q", "quit", priority=True),
    ]

    def __init__(self, initial: Command | None = None):
        super().__init__()
        self.current = initial or Command("GP", "NVDA")
        self.commands = []
        self.cursor = 0
        self.quotes = []
        self.stamp = ""
        self.loading_world = False
        self.market = "…"
        self.market_date = None
        self.articles = []
        self.news_symbol = None
        self.news_error = ""
        self.result = None
        self.error = ""
        self.bars = None
        self.bar_key = None

    def compose(self) -> ComposeResult:
        with Horizontal(id="prompt"):
            yield Static("  MUNSHI  ", id="brand")
            yield Prompt(id="command", max_length=72, select_on_focus=False)
            for code in (*FUNCTIONS, "WEI", "ECO", "BT", "HELP"):
                yield Static(code, id="nav-" + code, classes="nav")
        with Horizontal(id="body"):
            with Vertical(id="left"):
                for name in ("world", "returns"):
                    with Panel(id=name, classes="panel"):
                        yield Static(id=name + "-data")
            with Vertical(id="right"):
                for name in ("main", "news"):
                    with Panel(id=name, classes="panel"):
                        yield Static(id=name + "-data")
        with Horizontal(id="footer"):
            yield Static(id="status")
            yield Static(id="time")

    def on_mount(self):
        self.prompt = self.query_one(Prompt)
        self.prompt.focus()
        self.panel("world").border_title = "WORLD"
        self.panel("world").border_subtitle = "60s"
        self.tick()
        self.set_interval(1, self.tick)
        self.refresh_world()
        self.set_interval(60, self.refresh_world)
        self.display_command(self.current)

    def panel(self, name):
        return self.query_one("#" + name, VerticalScroll)

    def write_panel(self, name, content):
        self.query_one("#" + name + "-data", Static).update(content)

    def on_resize(self, event: events.Resize):
        width, height = event.size
        for name, condition in (
            ("narrow", width < 95),
            ("small", width < 75),
            ("short", height < 37),
            ("tiny", height < 22),
        ):
            self.screen.set_class(condition, name)

    def tick(self):
        now = datetime.now(ET)
        if self.market_date != now.date():
            self.market_date = now.date()
            self.update_session()
        elif self.market != "…":
            self.market = "OPEN" if is_open(now) else "CLOSED"
        self.query_one("#time", Static).update(
            f" US MARKET {self.market}  |  {now:%d %b %Y  %H:%M:%S} ET "
        )

    @work(exclusive=True, group="session")
    async def update_session(self):
        try:
            opened = await asyncio.to_thread(is_open, datetime.now(ET))
        except (RuntimeError, ValueError, OSError):
            self.market_date = None
            return
        self.market = "OPEN" if opened else "CLOSED"

    def status(self, message=""):
        if not message:
            message = f"{self.current}    /    F1 Help   F5 Refresh   Esc Command   Ctrl+Q Quit"
        self.query_one("#status", Static).update(
            Text(" " + message, no_wrap=True, overflow="ellipsis")
        )

    def refresh_world(self):
        if not self.loading_world:
            self.loading_world = True
            self.fetch_world()

    @work(group="world")
    async def fetch_world(self):
        try:
            self.quotes = await asyncio.to_thread(world.world_quotes)
            self.stamp = datetime.now(ET).strftime("%H:%M:%S ET")
            self.panel("world").border_subtitle = f"{self.stamp}  /  60s"
            self.draw_world()
        except Exception:  # noqa: BLE001 - a provider failure must not close the session
            self.panel("world").border_subtitle = "REFRESH FAILED"
            if not self.quotes:
                self.write_panel("world", "Feed unavailable. F5 to retry.")
        finally:
            self.loading_world = False

    def draw_world(self):
        box = self.panel("world")
        self.write_panel(
            "world",
            views.world(
                self.quotes,
                box.content_size.width,
                padded=box.content_size.height >= 25,
            ),
        )
        if self.current.code == "WEI":
            self.draw_main()

    @work(group="news", exclusive=True)
    async def fetch_news(self, symbol):
        try:
            self.articles = await asyncio.to_thread(equity.headlines, symbol)
        except ValueError as exc:
            self.news_error = str(exc)
        except (TypeError, KeyError, OSError):
            self.news_error = "Headlines unavailable. Press F5 to retry."
        if not self.articles and not self.news_error:
            self.news_error = "No headlines available."
        self.draw_news()
        if self.current.code == "CN":
            self.draw_main()

    def news_content(self, width, expanded=False):
        if self.news_error:
            return Text(self.news_error, plots.DIM)
        if not self.articles:
            return Text("Fetching headlines…", plots.DIM)
        return views.news(self.articles, width, expanded)

    def draw_news(self):
        box = self.panel("news")
        box.border_title = f"NEWS  /  {self.current.symbol}"
        box.border_subtitle = "ET  /  CN for full headlines"
        self.write_panel("news", self.news_content(box.content_size.width - 1))

    def display_command(self, cmd, force=False):
        if cmd.code == "QUIT":
            self.exit()
            return
        if cmd.code == "REFRESH":
            cmd = (
                self.current
                if self.current.code != "REFRESH"
                else Command("GP", cmd.symbol)
            )
            force = True
            self.refresh_world()
        self.current = cmd
        self.result = None
        self.error = ""
        symbol = cmd.symbol
        if force or (self.bar_key and self.bar_key[0] != symbol):
            self.bars = self.bar_key = None
        if symbol != self.news_symbol or force or cmd.code == "CN":
            self.news_symbol = symbol
            self.articles = []
            self.news_error = ""
            self.fetch_news(symbol)
        self.screen.set_class(cmd.code != "GP", "research")
        self.screen.set_class(
            cmd.code in ("WEI", "ECO", "HELP", "BT", "FA"), "wide-view"
        )
        for item in self.query(".nav"):
            item.set_class(item.id == "nav-" + cmd.code, "active")
        self.panel("main").scroll_home(animate=False)
        self.panel("news").scroll_home(animate=False)
        self.prompt.placeholder = f"{cmd}    Enter command…"
        self.status()
        self.load_view(cmd)
        self.call_after_refresh(self.redraw)

    @work(group="research", exclusive=True)
    async def load_view(self, cmd):
        try:
            if cmd.code in ("GP", "BT"):
                today = datetime.now(ET).date()
                if (
                    self.bar_key is None
                    or self.bar_key[1] != today
                    or self.bar_key[2] < cmd.slow
                ):
                    bars = await asyncio.to_thread(equity.history, cmd.symbol, cmd.slow)
                    self.bars = bars
                    self.bar_key = (cmd.symbol, today, cmd.slow)
                if cmd.code == "BT":
                    self.result = await asyncio.to_thread(
                        run_backtest, self.bars, cmd.fast, cmd.slow
                    )
            elif cmd.code == "ECO":
                self.result = await asyncio.to_thread(macro.economic_calendar)
            elif cmd.code in ("FA", "FIL", "DES"):
                fetch = {
                    "FA": equity.financials,
                    "FIL": macro.filings,
                    "DES": equity.profile,
                }[cmd.code]
                self.result = await asyncio.to_thread(fetch, cmd.symbol)
        except ValueError as exc:
            self.error = str(exc)
        except Exception:  # noqa: BLE001 - contain provider and numerical library failures
            self.error = (
                "Could not load this view. Check your connection and retry with F5."
            )
        self.draw_main()

    def redraw(self):
        self.draw_world()
        self.draw_news()
        self.draw_main()

    def draw_main(self):
        box = self.panel("main")
        width, height = box.content_size
        if width < 2 or height < 2:
            return
        cmd = self.current
        name = cmd.symbol
        title, subtitle = {
            "GP": (f"CHART  /  {name}", "DAILY"),
            "BT": (
                f"BACKTEST  /  {name}  /  SMA {cmd.fast} × {cmd.slow}",
                "10Y  /  VECTORBT",
            ),
            "CN": (f"NEWS  /  {name}", "YAHOO FINANCE  /  ET"),
            "DES": (f"DESCRIPTION  /  {name}", "OPENBB  /  YAHOO FINANCE"),
            "FA": (f"FINANCIALS  /  {name}", "ANNUAL  /  OPENBB"),
            "FIL": (f"FILINGS  /  {name}", "SEC EDGAR"),
            "WEI": ("WORLD MARKETS", self.stamp + "  /  60s"),
            "ECO": ("ECONOMIC CALENDAR", "FRED  /  14 DAYS"),
            "HELP": ("MUNSHI  /  HELP", ""),
        }[cmd.code]
        box.border_title = title
        box.border_subtitle = subtitle
        if cmd.code == "GP":
            returns = self.panel("returns")
            returns.border_title = f"RETURNS  /  {name}"
            self.write_panel(
                "returns", views.performance(self.bars, *returns.content_size)
            )
        content = Text("Loading " + str(cmd) + "…", plots.DIM)
        if self.error:
            content = Text(self.error, plots.DOWN)
        elif cmd.code == "GP" and self.bars is not None:
            box.border_subtitle = f"DAILY  /  {self.bars.index[-1]:%d %b %Y}"
            content = plots.chart(self.bars, width, height)
        elif cmd.code == "HELP":
            content = views.directory()
        elif cmd.code == "CN":
            content = self.news_content(width, True)
        elif cmd.code == "WEI":
            content = views.world(self.quotes, width - 1, expanded=True, padded=True)
        elif cmd.code == "BT" and self.result is None:
            content = Text(
                "Running next-open simulation… First use may take a minute to compile.",
                plots.DIM,
            )
        elif self.result is not None:
            if cmd.code == "BT":
                content = views.backtest(self.result, width - 1, height)
            elif cmd.code == "DES":
                content = views.description(self.result)
            elif cmd.code == "FA":
                content = views.financials(self.result, width - 1)
            elif cmd.code in ("ECO", "FIL"):
                content = views.events(self.result, cmd.code == "FIL")
        self.write_panel("main", content)

    def action_execute(self, line):
        try:
            cmd = parse(line, self.current.symbol)
        except ValueError as exc:
            self.status(str(exc))
            return
        if not self.commands or self.commands[-1] != str(cmd):
            self.commands.append(str(cmd))
        self.cursor = len(self.commands)
        self.action_focus_prompt()
        self.display_command(cmd)

    def action_focus_prompt(self):
        self.prompt.value = ""
        self.prompt.focus()

    def action_page(self, direction):
        box = self.panel("main")
        if direction < 0:
            box.scroll_page_up(animate=False)
        else:
            box.scroll_page_down(animate=False)

    def recall(self, direction):
        self.cursor = max(0, min(len(self.commands), self.cursor + direction))
        self.prompt.value = (
            self.commands[self.cursor] if self.cursor < len(self.commands) else ""
        )
        self.prompt.cursor_position = len(self.prompt.value)

    @on(Input.Submitted)
    def submit(self, event):
        if event.value.strip():
            self.action_execute(event.value)

    @on(events.Click, ".nav")
    def select_view(self, event):
        self.action_execute(event.widget.id[4:])

    def follow(self, url):
        if urlsplit(url).scheme in ("https", "http"):
            self.open_url(url)

    def action_article(self, index):
        self.follow(self.articles[index]["url"])

    def action_source(self, index):
        self.follow(self.result[index].url)
