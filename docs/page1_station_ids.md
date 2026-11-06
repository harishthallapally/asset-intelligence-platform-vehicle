# Station page 1 - top 15 by risk

Source: `GET /stations/risk/top?sort_by=risk&order=desc`, first 15 rows.
Asset Background text is `ai_insights[0].headline` from `GET /stations/{id}`.
26 stations in total, so page 1 is 1-15 of 26.

| # | Station | Location | Risk | Priority | Category | Asset Background |
|---|---|---|---|---|---|---|
| 1 | QIS012 | Kochi, Kerala | 86.3 | P1 | `environmental_outlier` | The only station in the fleet with an environment score below 60 - and it reads 15.7 |
| 2 | QIS014 | Nagpur, Maharashtra | 85.9 | P1 | `dimension_floor` | The only station whose charging dimension has hit the 10.0 floor - the next worst is 43.9 |
| 3 | QIS018 | Visakhapatnam, Andhra Pradesh | 85.6 | P1 | `cross_asset_gap` | Scored on swap throughput, but all 15 chargers are at risk and 4 are CRITICAL - the most at any station |
| 4 | QIS017 | Bhopal, Madhya Pradesh | 85.3 | P1 | `seasonal_climate` | Bhopal station may see reduced charging performance in ~28 days as winter sets in (typical minimum 10C) |
| 5 | QIS026 | Bengaluru, Karnataka | 82.4 | P1 | `source_mismatch` | Flagged CRITICAL on alert frequency while 13 of its 15 chargers are HEALTHY or WATCH |
| 6 | QIS025 | Mysuru, Karnataka | 82.3 | P1 | `paired_comparison` | Within 0.1 of QIS026 on risk with the same likely issue, but only 1 at-risk charger against its 2 |
| 7 | QIS016 | Surat, Gujarat | 82.0 | P1 | `regional_connectivity` | Gujarat: 1 of 3 stations offline (QIS016); regional charger connectivity 66.7% |
| 8 | QIS015 | Coimbatore, Tamil Nadu | 81.0 | P1 | `regional_connectivity` | Tamil Nadu: 1 of 2 stations offline (QIS015); regional charger connectivity 46.7% |
| 9 | QIS020 | Vadodara, Gujarat | 36.9 | P3 | `maintenance_due` | Service overdue by 68 days (due 2026-08-27) |
| 10 | QIS006 | Pune, Maharashtra | 33.7 | P3 | `frequent_failure` | 6 incidents over 12 months of service history; last was 106d ago, already 33d past the mean interval |
| 11 | QIS001 | Bengaluru, Karnataka | 28.8 | P4 | `aggregate_blind_spot` | Reads 'no significant risk' at P4, yet both of its firmware 1.5.0 chargers are at risk |
| 12 | QIS002 | Mumbai, Maharashtra | 28.0 | P4 | `maintenance_due` | Service overdue by 50 days (due 2026-09-14) |
| 13 | QIS003 | Delhi, Delhi | 27.3 | P4 | `seasonal_climate` | Delhi station may see reduced charging performance in ~28 days as winter sets in (typical minimum 7C) |
| 14 | QIS019 | Patna, Bihar | 27.1 | P4 | `seasonal_climate` | Patna station may see reduced charging performance in ~28 days as winter sets in (typical minimum 9C) |
| 15 | QIS022 | Guwahati, Assam | 25.8 | P4 | `seasonal_climate` | Guwahati station may see reduced charging performance in ~28 days as winter sets in (typical minimum 11C) |
