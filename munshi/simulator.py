"""A single FIFO consumer owns SQLite. No I/O or rendering on the quote path."""

import sqlite3
import time
from pathlib import Path
from queue import Empty, Queue, SimpleQueue
from threading import Thread

from .paper import Book


class Simulator:
    def __init__(self, path=Path(".local/paper.sqlite3")):
        self.inbox = Queue()
        self.samples = SimpleQueue()
        self.state = None
        self.message = "Opening local paper account…"
        self.thread = Thread(target=self.run, args=(path,), name="paper")
        self.thread.start()

    def close(self):
        self.inbox.put(None)
        self.thread.join()

    def submit(self, args):
        self.inbox.put((args, time.time(), time.perf_counter_ns()))

    def run(self, path):
        book = None
        try:
            path.parent.mkdir(exist_ok=True, parents=True)
            book = Book(path)
            self.state = book.snapshot()
            self.message = "Ready"
            saved = time.monotonic()
            published = 0
            dirty = False
            changed = False
            while True:
                try:
                    item = self.inbox.get(timeout=0.1 if changed else None)
                except Empty:
                    self.state = book.snapshot()
                    changed = False
                    continue
                if item is None:
                    break
                event, arrival, start = item
                if isinstance(event, tuple):
                    try:
                        self.message = book.command(event, arrival)
                    except ValueError as exc:
                        self.message = str(exc)
                    self.state = book.snapshot()
                elif event["symbol"] in book.symbols:
                    changed = True
                    event.setdefault("arrival", arrival)
                    fills = book.tick(event, time.time())
                    self.samples.put(
                        (
                            "Paper fill + commit" if fills else "Paper decision",
                            (time.perf_counter_ns() - start) / 1e6,
                        )
                    )
                    if fills:
                        self.message = f"{fills} filled on {event['symbol']}"
                    now = time.monotonic()
                    dirty = True
                    if fills or now - saved >= 5:
                        book.checkpoint()
                        saved = now
                    if (
                        fills
                        or now - published >= 0.1
                        or book.symbols != self.state["symbols"]
                    ):
                        self.state = book.snapshot()
                        changed = False
                        published = now
            if dirty:
                book.checkpoint()
        except (sqlite3.Error, OSError, ValueError, OverflowError):
            self.message = (
                "Paper stopped. Check storage and close any other paper session."
            )
            self.state = None
        finally:
            if book:
                book.db.close()
