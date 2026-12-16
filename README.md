# RouteAge Compact Memory Experiment

RouteAge beat FIFO on the held workload and finished behind scan-LRU. The proposed ten-point improvement never materialized.

## Try the local example

From the repository root, use Python 3.12 and its standard library.

```sh
python3.12 -B application/a11.py visual --port 0
```

Open the local URL printed in the terminal. Select a generated workload. Hold capacity fixed and compare hit rates and lookup probes. A probe counts work inside the cache. It does not measure response time. Stop the server with Ctrl+C.

## What the comparison shows

The two-bucket policy uses compact exact keys. Over 23,277 known reads in 24 held archive blocks, the hit-rate difference was +1.461 percentage points against FIFO and −0.296 against scan-LRU at the same state budget. Conservative intervals did not clearly separate the policies. The held archive is separate from this checkout.

## Command-line check

```sh
python3.12 -B application/a11.py --output result.json
```

Choose an unused filename. The generated experiment writes JSON and will refuse to overwrite an existing file.

[Entry point](application/a11.py) · [Private case study](https://app.notion.com/p/43298b9d18098181bd12c88fbba45fa5)

## Sources and redistribution

Private review snapshot; no public distribution license is granted here.
