# RouteAge Compact Memory Experiment

A cache idea can sound elegant and still lose to an ordinary baseline. Measure a compact eviction design against alternatives and keep its negative result visible.

## Run locally

Use Python 3.12 and the standard library. Run from this directory. 

    python3.12 -B application/a11.py visual --port 0

Open the printed loopback URL and stop with Ctrl+C.

## Demonstration

Compare recovery and read costs on a bundled fictional workload. The original research improvement target was not met.

## A fair cache comparison can return a useful negative

RouteAge uses an exact-key compact state and a two-bucket policy; FIFO and scan-LRU provide simpler policy baselines at the same state budget. Hit rate and lookup probes are reported independently. The key question was the marginal gain from the replacement choice, not whether a larger cache can beat a smaller one. Workload generators support repeatable comparison, while the separately held archive avoids choosing only friendly workloads.

In 24 held archive blocks, comprising 23,277 known reads, RouteAge gained 1.461 percentage points over FIFO and lost 0.296 versus scan-LRU. Conservative intervals did not clearly separate the policies and the prespecified ten-point gain was missed. Probes measure operations worth inspecting, not end-to-end latency; workload locality and implementation overhead can change the tradeoff. A stronger follow-up would pre-register workload types, compare same-byte budgets at several scales, and add wall-clock and tail latency.

**Reproduce:** From the Python 3.12 repository root use `python3.12 -B application/a11.py visual --port 0`, select a bundled generated workload and compare hit rates and probes at the same capacity. Stop with Ctrl+C. The prior archive is not shipped with the executable demo.

## Checkout map

- [application/a11.py](application/a11.py)

## Case study

[Portfolio case index](https://opposite-pudding-f4d.notion.site/Will-Patel-Projects-Life-Selected-Cases-43d98b9d1809817ba545c5c5d28013b0)

## Sources and redistribution

Portfolio demonstration. Copyright remains with the author; no public reuse license has been granted. See source notices for third-party data.
