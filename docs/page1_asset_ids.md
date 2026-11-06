# Page 1 asset IDs — for UI verification

Page 1 = **top 15 by risk**, in the order the UI displays them.
`Asset Background` in the UI is the first `ai_insights` headline from the detail endpoint.


## Battery

| # | Asset ID | Risk | Priority | Asset Background |
|---:|---|---:|---|---|
| 1 | `BAT02090` | 81.9 | P1 | This pack's charging anomaly tracks the chargers it uses, not the pack itself |
| 2 | `BAT02916` | 81.8 | P1 | Charger-side causes ruled out - this anomaly is in the pack |
| 3 | `BAT01720` | 81.0 | P1 | P1 on a pack that still scores 80.6 - the risk is one dimension, not general decline |
| 4 | `BAT02140` | 67.2 | P2 | Near-identical to BAT01720, but out of warranty - same repair, different payer |
| 5 | `BAT02135` | 67.0 | P2 | This pattern has been observed three times in the last three months |
| 6 | `BAT02118` | 62.2 | P2 | Five signals moving at once, yet capacity is untouched at 100.0 - this is not an aged pack |
| 7 | `BAT01974` | 56.1 | P3 | One of only two packs on this page logging BMS faults - and both run at QIS017 |
| 8 | `BAT02122` | 56.1 | P3 | Balancing cycle performed last month, but the cells are drifting apart again |
| 9 | `BAT01935` | 56.1 | P3 | BMS fault events went from 0 to 2 - discrete failures now, not drift |
| 10 | `BAT01582` | 55.4 | P3 | Charging already near the floor at 13.0 while the cells have only just started to drift |
| 11 | `BAT02016` | 54.3 | P3 | Second 2.2.1 pack at the charging floor, this one with cells drifting too |
| 12 | `BAT02076` | 52.9 | P3 | Thermal at the absolute floor, and swap success has fallen from 97% to 67% |
| 13 | `BAT02000` | 52.8 | P3 | This pack has failed after the rains in two previous years - and that window is open now |
| 14 | `BAT02111` | 52.1 | P3 | Efficiency nearly halved, 95.4% to 48.9%, with cells, capacity and operation all perfect |
| 15 | `BAT02006` | 52.0 | P3 | The oldest pack on the page and the mildest fault - monitor, do not dispatch |

## Charger

| # | Asset ID | Risk | Priority | Asset Background |
|---:|---|---:|---|---|
| 1 | `QIS018-CHG14` | 83.7 | P1 | All 15 chargers at this station show the same efficiency loss - treat it as a site issue |
| 2 | `QIS019-CHG06` | 81.0 | P1 | This pattern has been observed three times in the last three months |
| 3 | `QIS018-CHG06` | 81.0 | P1 | Second-highest risk at QIS018, and the only unit where the fault has spread past efficiency |
| 4 | `QIS015-CHG09` | 80.4 | P2 | An efficiency ticket was closed three weeks ago, but efficiency is still falling |
| 5 | `QIS012-CHG10` | 80.2 | P2 | Chargers on firmware 1.5.0 fail roughly seven times as often as the rest of the fleet |
| 6 | `QIS017-CHG11` | 80.1 | P2 | The only QIS017 unit not on efficiency loss - and the only one on firmware 1.5.0 |
| 7 | `QIS018-CHG05` | 80.0 | P2 | One of 15 chargers at QIS018 with the same fault - not a unit-level repair |
| 8 | `QIS017-CHG13` | 79.4 | P2 | A second station showing the QIS018 pattern - 14 of 15 units, same failure mode |
| 9 | `QIS026-CHG11` | 79.0 | P2 | QIS026 runs 13 chargers on 1.4.2 with none at risk, and 2 on 1.5.0 with both at risk |
| 10 | `QIS020-CHG11` | 79.0 | P2 | Cooling fan replaced two months ago, but the unit is overheating again |
| 11 | `QIS018-CHG10` | 78.9 | P2 | The only charger at QIS018 on firmware 1.5.0 - and the site fault still applies to it |
| 12 | `QIS022-CHG03` | 78.7 | P2 | Most fault events on the page at 8 - but here 1.5.0 does not predict the fault mode |
| 13 | `QIS026-CHG15` | 78.0 | P2 | Efficiency scores at the floor, but efficiency only fell 5.3 points - the real fault is connectivity |
| 14 | `QIS018-CHG02` | 77.5 | P2 | One of only four chargers at QIS018 still above the efficiency floor |
| 15 | `QIS014-CHG07` | 77.1 | P2 | One of just 2 chargers in the fleet with thermal at the floor, and the only one at QIS014 |

## Vehicle

| # | Asset ID | Risk | Priority | Asset Background |
|---:|---|---:|---|---|
| 1 | `EV-2W-1110` | 84.1 | P1 | Highest risk on the page at 84.1, and the least confident finding at 0.31 |
| 2 | `EV-2W-1015` | 84.0 | P1 | Similar issue reported on another vehicle running the same software version 2.2.0 |
| 3 | `EV-2W-1075` | 83.5 | P1 | Connectivity down to 26% and offline 67% of the time - but this one is on 2.2.0 |
| 4 | `EV-2W-1027` | 82.3 | P1 | All 5 vehicles on firmware 2.2.3 are P1 - and all 5 are on this page |
| 5 | `EV-2W-1112` | 82.2 | P1 | Offline two-thirds of the window - battery and motor read healthy on very little data |
| 6 | `EV-2W-1100` | 81.8 | P1 | Flagged as connectivity, but connectivity barely moved and the motor is at 30.2 |
| 7 | `EV-2W-1144` | 81.7 | P1 | The five 2.2.3 vehicles fail in three different ways - this is the third |
| 8 | `EV-2W-1158` | 81.7 | P1 | Thermal signature matches EV-2W-1038 almost exactly - same build, same three numbers |
| 9 | `EV-2W-1038` | 81.3 | P1 | Charging time up 51%, from 8,665s to 13,103s - the pack is costing depot hours |
| 10 | `EV-2W-1095` | 81.3 | P1 | Instrument cluster unit replaced three months ago, but the issue persists |
| 11 | `EV-2W-1192` | 81.0 | P1 | Range halved, 80.2 km to 35.2 km - the largest loss of any vehicle in the fleet |
| 12 | `EV-2W-1099` | 55.9 | P3 | The fleet's only vehicle with its battery dimension at the floor - 1 of 200 |
| 13 | `EV-2W-1182` | 54.7 | P3 | Fourth-worst range loss in the fleet, and one of four among those on the oldest build |
| 14 | `EV-2W-1016` | 54.1 | P3 | Motor running 29C hotter - and firmware is not the explanation here |
| 15 | `EV-2W-1180` | 53.4 | P3 | Degrading on six fronts at once, and still the most operable vehicle on the page |

## Software cohort

| # | Asset ID | Risk | Priority | Asset Background |
|---:|---|---:|---|---|
| 1 | `APP-AND-11-LOWRAM-VI` | 82.2 | P1 | Every out-of-memory cohort in the fleet is a low-RAM Android cohort |
| 2 | `APP-AND-14-LOWRAM-SA` | 81.3 | P1 | ANR rate steps up on app version 4.12.0 across four Android cohorts |
| 3 | `APP-AND-11-LOWRAM` | 81.2 | P1 | Highest-risk cohort on the page - and it is on the clean release, 4.11.0 |
| 4 | `APP-AND-12-MID-SA` | 81.0 | P1 | Android 11 and 12 fail four times as often as 13 through 15 |
| 5 | `APP-AND-11-MID-SA` | 81.0 | P1 | Main thread blocking went from 410 ms to 2,015 ms - that is the ANR, in one number |
| 6 | `APP-AND-11-MID-MO` | 69.4 | P2 | Blocks the main thread longer than the P1 cohort, 2,751 ms, yet only ranks P2 |
| 7 | `APP-AND-12-LOWRAM` | 68.7 | P2 | Half the memory pressure of APP-AND-11-LOWRAM, and almost exactly half the damage |
| 8 | `APP-AND-12-LOWRAM-VI` | 65.0 | P2 | Every client dimension intact - stability a perfect 100.0 - and the network at the floor |
| 9 | `APP-AND-11-LOWRAM-XI` | 64.2 | P2 | Retries rose five-fold to 11.18% - the client is now adding load to a failing backend |
| 10 | `APP-AND-11-LOWRAM-SA` | 61.8 | P2 | Our own footprint grew 156 MB, 297 to 453 - the opposite of the device-pressure cohorts |
| 11 | `APP-AND-12-MID-MO` | 57.6 | P3 | Three Bluetooth cohorts, three different stations - the cabinets are the variable, not the app |
| 12 | `APP-AND-14-HIGH` | 55.4 | P3 | Only 2 of the 39 HIGH-device cohorts carry any finding - and both are Bluetooth |
| 13 | `APP-AND-15-LOWRAM` | 53.0 | P3 | Our memory use is flat - another app on the device is causing the terminations |
| 14 | `APP-IOS-18-MID-AP` | 50.9 | P3 | This is backend latency, not an app regression - no client release is implicated |
| 15 | `APP-AND-13-LOWRAM-MO` | 45.3 | P3 | Ranks last at risk 45.3, yet produces more OOM terminations than the cohort above it |

## Station

| # | Asset ID | Risk | Priority | Asset Background |
|---:|---|---:|---|---|
| 1 | `QIS012` | 86.3 | P1 | Station environmental risk (HVAC / temperature) - risk 86.3 (CRITICAL), 48 hours |
| 2 | `QIS014` | 85.9 | P1 | Station-wide charging performance degradation - risk 85.9 (CRITICAL), 48 hours |
| 3 | `QIS018` | 85.6 | P1 | Station throughput / swap performance degradation - risk 85.6 (CRITICAL), 48 hours |
| 4 | `QIS017` | 85.3 | P1 | Station throughput / swap performance degradation - risk 85.3 (CRITICAL), 48 hours |
| 5 | `QIS026` | 82.4 | P1 | Station reliability risk (alert/fault frequency) - risk 82.4 (CRITICAL), 48 hours |
| 6 | `QIS025` | 82.3 | P1 | Station reliability risk (alert/fault frequency) - risk 82.3 (CRITICAL), 48 hours |
| 7 | `QIS016` | 82.0 | P1 | Station throughput / swap performance degradation - risk 82.0 (CRITICAL), 48 hours |
| 8 | `QIS015` | 81.0 | P1 | Tamil Nadu: 1 of 2 stations offline (QIS015); regional charger connectivity 46.7% |
| 9 | `QIS020` | 36.9 | P3 | Service overdue by 68 days (due 2026-08-27) |
| 10 | `QIS006` | 33.7 | P3 | 6 incidents over 12 months of service history; last was 106d ago, already 33d past the mean interval |
| 11 | `QIS001` | 28.8 | P4 | No significant risk identified - risk 28.8 (LOW), No immediate risk - continue monitoring |
| 12 | `QIS002` | 28.0 | P4 | Service overdue by 50 days (due 2026-09-14) |
| 13 | `QIS003` | 27.3 | P4 | Delhi station may see reduced charging performance in ~28 days as winter sets in (typical minimum 7C) |
| 14 | `QIS019` | 27.1 | P4 | Patna station may see reduced charging performance in ~28 days as winter sets in (typical minimum 9C) |
| 15 | `QIS022` | 25.8 | P4 | Guwahati station may see reduced charging performance in ~28 days as winter sets in (typical minimum 11C) |
