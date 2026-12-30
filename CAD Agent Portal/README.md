# CAD evidence packets, 2026

Our clients' 2026 evidence packets from the appraisal districts (CADs), collected 2026-12-29 and 2026-12-30.
For each county, the packets from the agent portal and from Google Drive were merged into one tested zip, and packets that Drive lacked were uploaded.

No client details in this file: it can go in Git. Issues with specific accounts are in `evidence/known_file_issues.md`, which Git ignores.

## Folders

| Folder | What goes in it |
|---|---|
| `evidence/<County>/` | One merged zip of client packets, plus list files (CSV, TXT) |
| `evidence/_countywide/<County>/` | Documents about the whole county, not one client |
| `evidence_json/<County>/` | Converter output only. Never save downloads here |

- Git ignores both evidence folders, because they hold client data. Keep it that way.
- PDF names must be unique within a county, across all its zips.
- Loose PDFs are not kept. They live only inside the zip.

Convert one county at a time, from the project root. Never point the converter at `_countywide` or at the whole `evidence` folder.

```bash
uv run tools/evidence_converter/evidence_pdf_to_json.py "CAD Agent Portal/evidence/<County>"
```

Add `--force` if a PDF was replaced.

## Status by county

"JSON" is the number of files in `evidence_json/` on 2026-12-30.

| # | County | PDFs in zip | Added to Drive | JSON | Clients still without a packet |
|---|---|---|---|---|---|
| 1 | Tarrant | 2,177 | 37 | 2,177 | 44 current clients |
| 2 | Denton | 2,760 | 11 | 2,760 | 11 current clients |
| 3 | Fort Bend | 1,134 | 0 | 1,134 | 22 current clients |
| 4 | Montgomery | 642 | 150 | 642 | 3 current clients |
| 5 | Williamson | 786 | 316 | 786 | 37 clients |
| 6 | Bexar | 371 | 0 | 371 | 236 protests |
| 7 | El Paso | 273 | 0 | 273 | 47 properties |
| 8 | Hays | 88 | 13 | 88 | 84 appeals |
| 9 | Rockwall | 38 | 0 | 38 | 11 properties |
| 10 | Brazoria | - | - | - | Skipped: new county, no portal login yet |
| 11 | Galveston | - | - | - | Skipped: new county, no portal login yet |
| 12 | Collin | 1,897 | 0 | 1,894 | 23 protests |
| 13 | Travis | 1,279 | 5 | 1,279 | 1,020 of 2,293 protests |
| 14 | Dallas | 6,706 | 0 | 2,162 | 4,001 of 6,153 protests |
| 15 | Harris | 2,377 | 107 | Not converted yet | 1,673 of 4,039 protests |

The last column is not measured the same way everywhere, so don't add it up or compare counties with it.
It was decided on 2026-12-30 to leave these gaps as they are.

### Why packets are missing

- **Fort Bend:** the portal needs the VPN and a login. Backup: <https://www.fbcad.org/arb-protest-evidence-packet-request/>.
- **Bexar:** BCAD removed 2026 protest documents from its portal on September 4, 2026, so only what Drive had is left. The rest would need a request to BCAD.
- **El Paso:** what EPCAD sent us covers 273 of our 320 properties. The portal was not checked for the other 47.
- **Travis:** 587 are not in our portal account, 370 have an expired agent status, 49 show "Needs AOA", 10 are active with no evidence published, and 4 are marked published but were not in the bulk download. Matched by account number, so some of the 587 may be number mismatches.
- **Dallas:** the hearing-notice PINs that were tried gave no 2026 evidence, and not all were tried. Another 643 accounts have only the equity report.
- **Harris:** 1,657 are not on HCAD's list for us. The other 16 are listed with no packet posted.
- **Rockwall:** the portal says "No presentation found" for all 11.

## Good to know about the files

- **Dallas:** the 6,706 PDFs cover 2,162 accounts, because DCAD splits a packet into separate reports. The converter writes one JSON per account.
- **Tarrant:** 8 PDFs in `commercial_letters_not_evidence/` are letters, not packets, and were not uploaded to Drive.
- **Collin:** 3 PDFs in `our_own_packets_not_cad/` are ours, not the CAD's. The field review cards are in `_countywide/Collin`, because their names clash with the packets.
- **Travis:** two packets are clearer in the portal's version than in Drive's, so the zip holds the portal's.
- **Countywide documents** exist for Collin, Harris, Hays and Travis.

## How to download from each portal

Someone on our team logs in. Only read and download: never click Withdraw, Accept, Reject, Settle or E-File.

| Portal type | Counties | How |
|---|---|---|
| TrueProdigy | Tarrant, Denton, Montgomery, Rockwall, Travis | My Properties > download icon > "Bulk Download All Evidence in Zip file", then get the file from Download Log |
| BIS | Fort Bend, Williamson, Hays, Collin | No bulk button: packets are fetched one property at a time. Needs the VPN |
| BIS, no login available | El Paso | Drive only |
| DCAD | Dallas | Drive only. Its evidence pages need the PIN from each hearing notice |
| HCAD | Harris | Packets are fetched account by account. Logs you off after about 20 idle minutes |
| BCAD | Bexar | Login works, but 2026 evidence is gone (see above) |

- **Next year, start early:** download during protest season, because a CAD can take evidence down afterwards, as Bexar did.
- **TrueProdigy:** "Download All" ignores search filters and always returns every client. The error list explains missing packets. File links expire within minutes.
- **VPN:** the BIS portals timed out without it, but it slows Google Drive, so turn it off for Drive downloads.
- **Failed downloads:** if Chrome's `.crdownload` file disappears, the download may have failed. Count it as done only when the finished zip exists and passes a test.
- **Google Drive** splits large folders into several zips that can arrive minutes apart.
- **Drive uploads:** never overwrite a file. If a packet differs from Drive's, upload it under a new name.
