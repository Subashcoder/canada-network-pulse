# Canada Network Pulse

**How do Canadian internet and mobile networks actually perform, compared with what coverage maps claim?**

An Azure + Databricks lakehouse that joins crowdsourced speed tests, licensed radio sites and official coverage data across Canada, modelled in dbt with tests, incremental loads and SCD2 history.

> 🚧 **Status:** in progress (Dec 2026 – Jan 2027). See [`docs/PROGRESS.md`](docs/PROGRESS.md).

---

## The questions

1. **Claimed vs measured:** where does the National Broadband Data report 50/10 Mbps while measured speeds fall short?
2. **Peak-hour quality by ISP:** how much do throughput and latency drop in the evening, by operator and province?
3. **Spectrum vs experience:** does mid-band (3500/3800 MHz) site density track mobile speeds?
4. **Rural–urban gap:** is it closing, quarter over quarter?

Findings: *coming in Week 5* → [`docs/FINDINGS.md`](docs/FINDINGS.md)

## Architecture

```mermaid
flowchart LR
  A[M-Lab NDT · daily] --> F[Azure Functions]
  B[ISED site data · monthly] --> F
  D[Broadband map · yearly] --> F
  E[StatCan census geo] --> F
  C[Ookla tiles · quarterly] --> G[Data Factory]
  F --> H[(ADLS Gen2)]
  G --> H
  H --> I[Bronze · Auto Loader] --> J[dbt · staging → marts] --> L[Databricks SQL] --> M[Power BI]
```

**Stack:**
- Azure: Functions, ADLS Gen2, Key Vault, Data Factory
- Azure Databricks: Unity Catalog, Auto Loader, Jobs, H3
- dbt Core (dbt-databricks)
- Terraform, GitHub Actions, Power BI

## Data model

*Lineage graph and model diagram: coming in Week 3.*

| Layer | Models |
|---|---|
| Staging | `stg_mlab__speed_tests`, `stg_ised__sites`, `stg_ookla__tiles`, `stg_nbd__coverage_hex`, `stg_statcan__csd` |
| Dimensions | `dim_date`, `dim_time_band`, `dim_geography`, `dim_operator` (SCD2), `dim_site` (SCD2), `dim_frequency_band` |
| Facts | `fct_speed_test`, `fct_network_quality_daily`, `fct_tile_performance_quarterly`, `fct_site_monthly`, `fct_coverage_hex` |
| Marts | `mart_isp_peak_hour_kqi`, `mart_claimed_vs_measured`, `mart_midband_density_vs_speed`, `mart_rural_urban_gap` |

## Design decisions

See [`docs/decisions/`](docs/decisions/).

## How to run

*Coming in Week 6.*

## Data sources and attribution

- **M-Lab:** NDT data, via BigQuery (`measurement-lab.ndt.ndt7_union`)
- **ISED:** Spectrum Licence Site Data and National Broadband Data, under the Open Government Licence – Canada
- **Statistics Canada:** 2021 Census boundary files and population counts, under the Statistics Canada Open Licence
- **Ookla:** Speedtest® by Ookla® Global Fixed and Mobile Network Performance Maps. Based on analysis by Ookla of Speedtest Intelligence® data for [DATA TIME PERIOD]. Provided by Ookla and accessed [DAY MONTH YEAR]. Ookla trademarks used under license.

Details: [`docs/DATA_SOURCES.md`](docs/DATA_SOURCES.md)

---

*Portfolio project by [Subash Rokka](https://linkedin.com/in/subash-rokka).*
