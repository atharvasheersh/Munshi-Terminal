"""The command line remains responsive while each feed runs independently."""

import asyncio
import sys
from datetime import datetime
from importlib import import_module
from time import perf_counter_ns
from urllib.parse import urlsplit

from rich.text import Text
from textual import events, on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.drivers.web_driver import WebDriver
from textual.widgets import Input, Static

from . import (
    equity,
    fyers,
    fyers_login,
    india,
    macro,
    paper_view,
    plots,
    stream,
    views,
    world,
)
from .backtest import run_backtest
from .clock import ET, IST, is_open
from .commands import FUNCTIONS, Command, parse
from .fyers_login import settings
from .instruments import WATCH, broker, exchange
from .latency import Latency
from .paper import VIEWS
from .simulator import Simulator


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
            "f6": "INDIA",
            "f7": "LATENCY",
            "f8": "PAPER",
            "f9": "LOGIN",
        }.items()
    ] + [
        Binding("escape", "focus_prompt", priority=True),
        Binding("pageup", "page(-1)", priority=True),
        Binding("pagedown", "page(1)", priority=True),
        Binding("ctrl+q", "quit", priority=True),
    ]

    def __init__(self, initial: Command | None = None, *, auto_login=False):
        super().__init__()
        self.auto_login = auto_login
        self.login_at_start = initial is not None and initial.code == "LOGIN"
        self.current = (
            Command("INDIA", "NVDA")
            if self.login_at_start
            else initial or Command("GP", "NVDA")
        )
        self.login_active = False
        self.attempted_session = None
        self.last_login_ns = None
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
        self.feed = ""
        self.live_bars = None
        self.streaming = None
        self.sim = None
        self.paper_state = None
        self.metrics = Latency()
        self.subscriptions = stream.Subscriptions(WATCH)
        self.watch_keys = {broker(name) for name in WATCH}
        self.connected = False
        self.session_key = None
        self.ticks = {}
        self.refreshing = False
        self.venue = "NYSE"

    def compose(self) -> ComposeResult:
        with Horizontal(id="prompt"):
            yield Static("  MUNSHI  ", id="brand")
            yield Prompt(id="command", max_length=72, select_on_focus=False)
            for code in (*FUNCTIONS, "INDIA", "WEI", "ECO", "BT", "HELP"):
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
        self.set_interval(0.1, self.paint_ticks)
        self.refresh_world()
        self.set_interval(60, self.refresh_world)
        self.set_interval(30, self.refresh_india)
        self.display_command(self.current)
        self.check_login(manual=self.login_at_start)
        if self.auto_login:
            self.set_interval(60, self.check_login)

    def check_login(self, *, manual=False, rejected=False):
        if self.login_active or not (manual or self.auto_login):
            return
        app_id, token = settings()
        key = hash((app_id, token))
        if not manual:
            if not app_id or self.attempted_session == key:
                return
            if not fyers_login.needs_login(token) and (
                not rejected
                or (
                    self.last_login_ns is not None
                    and perf_counter_ns() - self.last_login_ns < 60_000_000_000
                )
            ):
                if self.streaming and self.session_key != key:
                    self.connect_feed()
                return
            if not fyers_login.login_config()[0]:
                self.status("FYERS setup needed • enter LOGIN or see HELP")
                return
        self.attempted_session = key
        self.login_active = True
        self.status("FYERS • Complete sign-in and 2FA in your browser")
        self.login()

    @work(group="login", exclusive=True)
    async def login(self):
        try:
            await fyers_login.sign_in()
        except fyers_login.LoginError as exc:
            self.status(str(exc))
            return
        finally:
            self.login_active = False
        self.last_login_ns = perf_counter_ns()
        self.attempted_session = None
        # The current command has already consumed any paper action. Only
        # reload broker views, leaving US research and backtests in place.
        if self.current.code in VIEWS | set(india.TITLES) | {"LATENCY"} or (
            self.current.code == "GP" and self.venue != "NYSE"
        ):
            self.display_command(self.current, force=True)
        self.connect_feed()
        self.status("FYERS signed in • live feed requested • F6 INDIA")

    def panel(self, name):
        return self.query_one("#" + name, VerticalScroll)

    def write_panel(self, name, content):
        self.query_one("#" + name + "-data", Static).update(content)

    def on_resize(self, event: events.Resize):
        width, height = event.size
        for name, condition in (
            ("narrow", width < 95),
            ("small", width < 80),
            ("short", height < 37),
            ("tiny", height < 22),
        ):
            self.screen.set_class(condition, name)

    def tick(self):
        domestic = self.venue != "NYSE"
        now = datetime.now(IST if domestic else ET)
        if self.market_date != now.date():
            self.market = "…"
            self.market_date = now.date()
            self.update_session()
        elif self.market != "…":
            opened = is_open(now, self.venue) if domestic else is_open(now)
            self.market = "OPEN" if opened else "CLOSED"
        label = self.venue if domestic else "US MARKET"
        self.query_one("#time", Static).update(
            f" {label} {self.market}  |  {now:%d %b %Y  %H:%M:%S} {'IST' if domestic else 'ET'} "
        )
        if self.current.code == "LATENCY" or (self.current.code in VIEWS and self.sim):
            self.draw_main()

    def on_unmount(self):
        if self.sim:
            self.sim.close()

    def sync_symbols(self):
        symbols = {broker(name): name for name in WATCH}
        if self.live_bars is not None:
            symbols[broker(self.current.symbol)] = self.current.symbol
        if self.sim and self.sim.state:
            for key in sorted(self.sim.state["symbols"]):
                symbols.setdefault(key, key)
        self.subscriptions.replace(list(symbols.values()))

    def connect_feed(self):
        self.sync_symbols()
        app_id, token = settings()
        session_key = (
            hash((app_id, token))
            if app_id and not fyers_login.needs_login(token)
            else None
        )
        if self.session_key != session_key:
            if self.streaming:
                self.streaming.cancel()
            self.streaming = None
            self.connected = False
            self.session_key = session_key
        if session_key is not None and (
            self.streaming is None or self.streaming.is_finished
        ):
            self.streaming = self.listen(self.subscriptions)

    def paint_ticks(self):
        if self.ticks:
            self.flush_ticks()
        if self.sim:
            while not self.sim.samples.empty():
                label, ms = self.sim.samples.get()
                self.metrics.samples[label].append(ms)
            state = self.sim.state
            if self.paper_state is not state:
                self.paper_state = state
                self.sync_symbols()
                if self.current.code in VIEWS:
                    self.draw_main()

    @work(exclusive=True, group="session")
    async def update_session(self):
        try:
            opened = (
                await asyncio.to_thread(is_open, datetime.now(ET), self.venue)
                if self.venue != "NYSE"
                else await asyncio.to_thread(is_open, datetime.now(ET))
            )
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
        if cmd.code in VIEWS:
            if self.sim is None:
                self.sim = Simulator()
            if cmd.action:
                self.sim.submit(cmd.action)
                cmd = Command("ORDERS", cmd.symbol)
        self.current = cmd
        self.metrics.pending.clear()
        self.ticks.clear()
        self.refreshing = False
        self.live_bars = None
        self.feed = ""
        self.venue = (
            "NSE"
            if cmd.code in VIEWS | {"INDIA", "POS", "PORT", "LATENCY"}
            else "NYSE"
            if cmd.code in ("WEI", "ECO", "HELP")
            else exchange(cmd.symbol)
        )
        self.market_date = None
        self.tick()
        self.result = None
        self.error = ""
        symbol = cmd.symbol
        if (
            force
            or (self.bar_key and self.bar_key[0] != symbol)
            or (cmd.code in ("GP", "VIX") and self.venue != "NYSE" and all(settings()))
        ):
            self.bars = self.bar_key = None
        if cmd.code in ("GP", "CN", "VIX") and (
            symbol != self.news_symbol or force or cmd.code == "CN"
        ):
            self.news_symbol = symbol
            self.articles = []
            self.news_error = ""
            self.fetch_news(symbol)
        self.screen.set_class(cmd.code not in ("GP", "VIX"), "research")
        self.screen.set_class(
            cmd.code in VIEWS | {"WEI", "ECO", "HELP", "BT", "FA", "LATENCY"}
            or cmd.code in india.TITLES
            and cmd.code != "VIX",
            "wide-view",
        )
        for item in self.query(".nav"):
            item.set_class(item.id == "nav-" + cmd.code, "active")
        self.panel("main").scroll_home(animate=False)
        self.panel("news").scroll_home(animate=False)
        self.prompt.placeholder = f"{cmd}    Enter command…"
        self.status()
        if self.streaming or cmd.code in VIEWS | {"LATENCY"}:
            self.connect_feed()
        self.load_view(cmd)
        self.call_after_refresh(self.redraw)

    @work(group="research", exclusive=True)
    async def load_view(self, cmd):
        try:
            if cmd.code in ("GP", "VIX") and self.venue != "NYSE" and all(settings()):
                self.live_bars = await asyncio.to_thread(fyers.daily, cmd.symbol)
                self.feed = "FYERS DAILY"
                self.connect_feed()
            elif cmd.code in ("GP", "BT", "VIX"):
                today = datetime.now(ET if self.venue == "NYSE" else IST).date()
                if self.venue != "NYSE" and cmd.code != "BT":
                    self.feed = "YAHOO / FYERS SIGN-IN REQUIRED"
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
            elif cmd.code == "INDIA":
                if all(settings()):
                    self.result = await asyncio.to_thread(fyers.quotes, WATCH)
                    self.feed = f"FYERS SNAPSHOT  {datetime.now(IST):%H:%M:%S} IST"
                    self.connect_feed()
                else:
                    self.feed = "YAHOO DAILY  /  FYERS SIGN-IN REQUIRED"
                    self.result = await asyncio.to_thread(equity.delayed_quotes, WATCH)
            elif cmd.code in india.TITLES:
                self.result = await asyncio.to_thread(fyers.snapshot, cmd)
                self.feed = f"FYERS  {datetime.now(IST):%H:%M:%S} IST"
            elif cmd.code == "ECO":
                self.result = await asyncio.to_thread(macro.economic_calendar)
            elif cmd.code in ("FA", "FIL", "DES"):
                fetch = {
                    "FA": equity.financials,
                    "FIL": macro.filings,
                    "DES": equity.profile,
                }[cmd.code]
                self.result = await asyncio.to_thread(fetch, cmd.symbol)
        except fyers.SessionRejected as exc:
            self.error = str(exc)
            self.check_login(rejected=True)
        except ValueError as exc:
            self.error = str(exc)
        except Exception:  # noqa: BLE001 - contain provider and numerical library failures
            self.error = (
                "Could not load this view. Check your connection and retry with F5."
            )
        self.draw_main()

    @work(group="stream", exclusive=True)
    async def listen(self, symbols):
        try:
            async for tick in stream.ticks(symbols):
                self.connected = True
                start = self.metrics.ingest(tick)
                key = tick["symbol"]
                if self.sim and self.sim.thread.is_alive():
                    self.sim.submit(tick)
                if (
                    self.current.code == "INDIA"
                    and self.result is not None
                    and key in self.watch_keys
                ) or (
                    self.live_bars is not None and key == broker(self.current.symbol)
                ):
                    self.metrics.pending.setdefault(key, start)
                    self.ticks.setdefault(key, {}).update(tick)
                self.metrics.samples["Tick handling"].append(
                    (perf_counter_ns() - start) / 1e6
                )
        except (OSError, ValueError, RuntimeError):
            # Keep the snapshot available. A timer also refreshes via REST.
            return
        finally:
            self.connected = False

    def flush_ticks(self):
        updates, self.ticks = self.ticks, {}
        stamps = list(self.metrics.pending.values())
        self.metrics.pending.clear()
        if self.current.code == "INDIA" and self.result is not None:
            for symbol, tick in updates.items():
                self.result.setdefault(symbol, {}).update(tick)
        elif self.live_bars is not None:
            tick = updates.get(broker(self.current.symbol))
            if not tick:
                return
            try:
                self.live_bars = fyers.update_bar(self.live_bars, tick)
            except (ValueError, TypeError, OverflowError):
                return
            self.result = tick
        else:
            return
        self.feed = f"FYERS TICK  {datetime.now(IST):%H:%M:%S} IST"
        self.draw_main()
        self.call_after_refresh(self.metrics.rendered, stamps)

    def refresh_india(self):
        if self.feed.startswith("YAHOO"):
            return
        if (
            self.market == "OPEN"
            and not self.refreshing
            and not self.error
            and (
                self.live_bars is not None
                or self.current.code in ("INDIA", "OMON", "OI", "PCR", "DEPTH")
                and self.result is not None
            )
        ):
            self.refreshing = True
            self.poll_india(self.current)

    @work(group="poll", exclusive=True)
    async def poll_india(self, cmd):
        try:
            if cmd.code == "INDIA" or self.live_bars is not None:
                quotes = await asyncio.to_thread(
                    fyers.quotes, WATCH if cmd.code == "INDIA" else [cmd.symbol]
                )
                if cmd is not self.current:
                    return
                if cmd.code == "INDIA":
                    self.result = quotes
                else:
                    self.result = quotes[broker(cmd.symbol)]
                    self.live_bars = fyers.update_bar(self.live_bars, self.result)
            else:
                value = await asyncio.to_thread(fyers.snapshot, cmd)
                if cmd is not self.current:
                    return
                self.result = value
            self.feed = f"FYERS SNAPSHOT  {datetime.now(IST):%H:%M:%S} IST"
        except fyers.SessionRejected:
            if cmd is self.current:
                self.feed = "STALE  /  ENTER LOGIN"
                self.check_login(rejected=True)
        except (ValueError, TypeError, KeyError, IndexError, OverflowError):
            if cmd is self.current:
                self.feed = "STALE  /  FYERS REFRESH FAILED"
        finally:
            if cmd is self.current:
                self.refreshing = False
                self.draw_main()

    def action_watch(self, index):
        self.action_execute(WATCH[index] + " GP")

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
        if cmd.code in VIEWS | {"LATENCY"}:
            status = (
                "SIGN IN"
                if self.session_key is None
                else "STREAM OFF / F5"
                if not self.streaming or self.streaming.is_finished
                else "WAITING / CHECK TOKEN"
                if not self.connected
                else "STALE"
                if self.metrics.last and perf_counter_ns() - self.metrics.last > 5e9
                else "STREAMING"
            )
            box.border_title = (
                "LATENCY" if cmd.code == "LATENCY" else "PAPER  /  " + cmd.code
            )
            box.border_subtitle = "F7 LATENCY    F8 PAPER"
            if cmd.code == "LATENCY":
                content = self.metrics.view(
                    len(self.subscriptions)
                    if self.streaming and not self.streaming.is_finished
                    else 0,
                    status,
                )
            else:
                if self.sim is None:
                    return
                content = paper_view.view(cmd.code, self.sim, status)
                if cmd.line == "RESET PAPER":
                    content.append(
                        "\nErase simulation? Type RESET PAPER CONFIRM or RESET PAPER 500000 CONFIRM.",
                        plots.DOWN,
                    )
            self.write_panel("main", content)
            return
        title, subtitle = {
            **{
                key: (
                    label
                    if key in ("INDIA", "POS", "PORT", "VIX")
                    else f"{label}  /  {name}",
                    self.feed,
                )
                for key, label in india.TITLES.items()
            },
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
        bars = self.live_bars if self.live_bars is not None else self.bars
        if cmd.code in ("GP", "VIX"):
            returns = self.panel("returns")
            returns.border_title = f"RETURNS  /  {name}"
            self.write_panel("returns", views.performance(bars, *returns.content_size))
        content = Text("Loading " + str(cmd) + "…", plots.DIM)
        if self.error:
            content = Text(self.error, plots.DOWN)
        elif cmd.code in ("GP", "VIX") and bars is not None:
            box.border_subtitle = (
                f"{self.feed or 'DAILY'}  /  {bars.index[-1]:%d %b %Y}"
            )
            if self.live_bars is not None and self.result is not None:
                box.border_title = title + f"   LTP {india.num(self.result.get('ltp'))}"
            content = plots.chart(bars, width, height, adjusted=self.live_bars is None)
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
            if cmd.code == "INDIA":
                content = india.dashboard(self.result, width - 1)
            elif cmd.code in india.TITLES:
                content = india.snapshot(self.result, cmd.code)
            elif cmd.code == "BT":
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
        if cmd.code == "LOGIN":
            self.action_focus_prompt()
            self.check_login(manual=True)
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
