# Multi-Origin Agent Workload & Token-Throughput Hourly Series

SPDX-License-Identifier: Apache-2.0

Realistic multi-origin hourly production telemetry benchmark (`freq = 1h`, 840 hourly
observations per origin, 2,520 total rows from `2026-10-01T00:00:00Z` through
`2026-11-04T23:00:00Z`) across three regional AI agent routers (`us-east-agent-router`,
`eu-west-agent-router`, `ap-northeast-agent-router`).

- **Target (`target`)**: Hourly token throughput (`Mtok/h`), exhibiting dual daily (24h) and
  weekly (168h) seasonality, gradual adoption drift, transient multi-hour release/sweep regime
  spikes, and AR(1) autocorrelation.
- **Causal exogenous covariates** (strictly observed at `t - 1h`, zero lookahead):
  `active_sessions_lag1`, `queue_depth_lag1`, `cache_hit_ratio_lag1`, `batch_jobs_lag1`.
