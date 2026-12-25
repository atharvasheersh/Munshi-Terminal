# Munshi local latency replay

Windows, Python 3.11, Textual headless driver, 122 × 31 cells. Times are milliseconds on one development machine. FYERS Standard was retained. The Indian session was closed and the token was expired, so these are offline measurements. They exclude exchange, broker, network and physical monitor delay.

| Workload | Samples | p50 | p95 | p99 |
| --- | ---: | ---: | ---: | ---: |
| Original INDIA, 1 s timer | 172 | 861.75 | 990.96 | 1019.28 |
| Updated INDIA, 100 ms timer | 600 | 58.39 | 132.20 | 167.78 |
| Paper evaluation without fill | 200 | 0.305 | 0.510 | 0.733 |
| Paper fill through SQLite commit | 200 | 3.298 | 4.202 | 5.600 |

The updated dashboard median fell by 93.2%. The 100 ms cadence is a scheduling interval. Post-refresh p95 exceeded 100 ms. A previous updated run returned 60.00 / 123.61 / 149.89 ms. Timing varies with host load.

## Reproduce

With the main environment activated and Munshi installed in editable mode, run these separately from the checkout root.

```powershell
python benchmarks/replay.py
python benchmarks/fills.py
```

For the baseline, run the replay from a separate checkout at `f715586` with its own editable installation. That commit added the replay to the unchanged `4a3a728` terminal. The same replay was used before and after. The original version had no paper engine to benchmark.

The replay supplies 600 synthetic ticks at an aggregate 50 Hz in round-robin order across the same 14 symbols for 12 seconds. It replaces the stream and REST source, leaving the real Textual timer, dashboard formatting and refresh callbacks in place. It times the first pending update for each symbol through Textual's post-refresh callback. A newer value may replace an older one before rendering. Hence 13 nonempty refreshes and 172 symbol batches originally, versus 120 refreshes and 600 symbol batches after the change. The harness also verifies the last price. The paper worker is inactive during this comparison.

The separate paper replay uses a temporary SQLite database, a simulated open session and 200 alternating single-unit purchases and sales. Each accepted order sees a zero-size quote followed by a fillable bid/ask. Measurements start when the quote enters the worker queue and include dispatch, matching and any fill transaction with WAL and full synchronization. They exclude order submission, later mark checkpoints and UI rendering. All 200 fills and an empty final portfolio are required.

## Live diagnostics

`LATENCY` retains 2,048 samples per row using a monotonic clock. SDK-to-terminal starts at the Python SDK callback and includes JSON and pipe transfer. Tick handling includes dispatch to the paper queue and buffering for display. Pending-to-refresh samples visible symbols only. Paper decisions and fills are measured separately on the worker. The stages overlap, so adding their percentiles does not produce end-to-end latency. Exchange timestamps are used for freshness checks only.
