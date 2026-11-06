# Station page 1 - top 15 by risk (live)

Source: `GET /stations/risk/top?sort_by=risk&order=desc`, first 15 rows.
Asset Background text is `ai_insights[0].headline` from `GET /stations/{id}`.
`scored_at` 2026-11-03T16:00:00. 26 stations in total, so page 1 is 1-15 of 26.

| # | Station | Location | Risk | Priority | insight_count | has_insights | Asset Background |
|---|---|---|---|---|---|---|---|
| 1 | QIS012 | Kochi, Kerala | 86.3 | P1 | 1 | False | Station environmental risk (HVAC / temperature) - risk 86.3 (CRITICAL), 48 hours |
| 2 | QIS014 | Nagpur, Maharashtra | 85.9 | P1 | 1 | False | Station-wide charging performance degradation - risk 85.9 (CRITICAL), 48 hours |
| 3 | QIS018 | Visakhapatnam, Andhra Pradesh | 85.6 | P1 | 1 | True | Station throughput / swap performance degradation - risk 85.6 (CRITICAL), 48 hours |
| 4 | QIS017 | Bhopal, Madhya Pradesh | 85.3 | P1 | 1 | True | Station throughput / swap performance degradation - risk 85.3 (CRITICAL), 48 hours |
| 5 | QIS026 | Bengaluru, Karnataka | 82.4 | P1 | 1 | False | Station reliability risk (alert/fault frequency) - risk 82.4 (CRITICAL), 48 hours |
| 6 | QIS025 | Mysuru, Karnataka | 82.3 | P1 | 1 | False | Station reliability risk (alert/fault frequency) - risk 82.3 (CRITICAL), 48 hours |
| 7 | QIS016 | Surat, Gujarat | 82.0 | P1 | 1 | False | Station throughput / swap performance degradation - risk 82.0 (CRITICAL), 48 hours |
| 8 | QIS015 | Coimbatore, Tamil Nadu | 81.0 | P1 | 1 | False | Tamil Nadu: 1 of 2 stations offline (QIS015); regional charger connectivity 46.7% |
| 9 | QIS020 | Vadodara, Gujarat | 36.9 | P3 | 1 | True | Service overdue by 68 days (due 2026-08-27) |
| 10 | QIS006 | Pune, Maharashtra | 33.7 | P3 | 1 | True | 6 incidents over 12 months of service history; last was 106d ago, already 33d past the mean interval |
| 11 | QIS001 | Bengaluru, Karnataka | 28.8 | P4 | 1 | False | No significant risk identified - risk 28.8 (LOW), No immediate risk - continue monitoring |
| 12 | QIS002 | Mumbai, Maharashtra | 28.0 | P4 | 1 | False | Service overdue by 50 days (due 2026-09-14) |
| 13 | QIS003 | Delhi, Delhi | 27.3 | P4 | 1 | True | Delhi station may see reduced charging performance in ~28 days as winter sets in (typical minimum 7C) |
| 14 | QIS019 | Patna, Bihar | 27.1 | P4 | 1 | False | Patna station may see reduced charging performance in ~28 days as winter sets in (typical minimum 9C) |
| 15 | QIS022 | Guwahati, Assam | 25.8 | P4 | 1 | True | Guwahati station may see reduced charging performance in ~28 days as winter sets in (typical minimum 11C) |
