# OpenRevu

**Open-source PDF markup, takeoff and review for construction drawings.** Measure a plan, price materials and labor, compare revisions, or review a sheet with a colleague. OpenRevu runs locally on Windows, macOS and Linux. No account or subscription required.

[Download v1.0.0](#download) · [Try the sample plan](#try-the-sample-plan) · [User guide](docs/guide.md) · [Report an issue](https://github.com/vineetpadia/openrevu/issues)

![Riverbend floor plan in OpenRevu with three color-coded rooms, a revision cloud, 676 square feet of carpet tile, 52 feet of trim and three doors](docs/main-window.png)

## Download

Choose one **v1.0.0** desktop package. Python is included.

| Platform | Download | Install |
| --- | --- | --- |
| Windows x64 | [Windows Setup](https://github.com/vineetpadia/openrevu/releases/download/v1.0.0/OpenRevu-1.0.0-Windows-Setup.exe) | Run Setup, then open OpenRevu from the Start menu. |
| macOS · Apple Silicon | [Mac app](https://github.com/vineetpadia/openrevu/releases/download/v1.0.0/OpenRevu-1.0.0-macOS-app.zip) | Extract the ZIP and move `OpenRevu.app` to Applications. Not for Intel Macs. |
| Linux x86-64 | [Linux installer](https://github.com/vineetpadia/openrevu/releases/download/v1.0.0/OpenRevu-1.0.0-Linux-Install.tar.gz) | Extract into a new folder. Run `sh Install.sh` there as your normal user. Tested on Ubuntu 22.04. |

Windows and macOS builds are unsigned. System policy may warn or block installation. See [all release files and checksums](https://github.com/vineetpadia/openrevu/releases/latest) or [installation and removal instructions](packaging/README.md).

**Before bidding:** Work on copies and verify measurements before using them in a bid. See [known limits](docs/guide.md#known-limits).

## New in 1.0

- **Scale setup:** Pick an architectural, engineering or metric preset for selected pages. Edit detail viewports and see which sheets still need calibration.
- **Estimating:** Add material waste, check unpriced items and compare costs by room or subject. Export editable quantities and rates to a formula-linked Excel workbook.
- **Project tools:** Archive and restore revisions, batch slip-sheet sets and add internal sheet hyperlinks. Preview the changes before writing to a new folder.
- **Markup:** Right-click to change line patterns, endpoints or text size. Place a stamp with the current author, date and page number.
- **Workspaces:** Switch between Reading, Review and Estimating or save your own panel layout under **View → Workspace**.
- **Group review (beta):** Invite up to seven guests without a cloud account. Everyone must use the new review protocol.

### Drawing essentials

- **Large sheets:** Ctrl-wheel zoom stays under the pointer. OpenRevu renders the visible detail at high zoom and prints selected pages in strips to reduce memory use.
- **Safer saves:** Save and Save As warn before replacing an externally changed original or a PDF that appears signed. A failed replacement leaves your work open.
- **Measurement exchange:** Import supported Revu-style scales, detail viewports, lengths and areas. Simple lengths and polygon areas can also carry standard PDF measurement data. [Compatibility limits](docs/guide.md#markup) apply.
- **Navigation:** Use **Alt+Left** and **Alt+Right** to revisit page jumps. Choose **View → Theme → Dark** for darker controls without changing the drawing.

<details>
<summary>Preview the dark theme</summary>

![OpenRevu dark theme with a full-color floor plan and filtered takeoff quantities](docs/dark-theme.png)

</details>

Thanks to [mdouglass95](https://github.com/mdouglass95/openrevu) for the fork contributions adapted in 0.6.

## Try the sample plan

[Download Riverbend Studio](https://raw.githubusercontent.com/vineetpadia/openrevu/master/docs/riverbend.pdf) to follow along. This three-sheet PDF contains the unmarked drawings from the screenshots, with the scale already set to **¼ inch = 1 foot**.

1. **Check the scale.** On A-101, press **F8** to snap to vector endpoints. Use **Length** to measure the top edge of room 101 from grid 1 to grid 2. It should read **16 ft**. On your own drawings, calibrate against a known dimension first.
2. **Measure the floor.** Pick **Area**, click the four corners of room 101 along the wall centerlines, and double-click the last corner to finish. The room is 16 × 13 ft, or **208 ft²**. Set the markup’s subject to `Carpet tile` in Properties.
3. **Price the work.** Open **Measure → Takeoff & estimates → Assemblies**. Name an assembly `Floor finishes`, choose `Carpet tile`, and enter **$3.50** for material and **$1.25** for labor per square foot. Save it. Room 101 should total **$988**.
4. **Count fixtures.** On E-101, choose **Measure → Find and count symbols**. Draw a tight box around one rectangular light, search the current page and review the matches before placing counts. There are **18 lights** to find.

The example below adds the other two rooms, trim and doors. Use **Spaces & legends** to assign room names and place a live summary on the sheet, or choose **Excel** for a workbook with Summary, Takeoff and Rates sheets. Workbook changes do not sync back to the PDF.

![Takeoff workspace with itemized materials and labor for three rooms, base trim and doors, totaling $4,638](docs/takeoff.png)

## Compare drawing revisions

Press **F6** to pin the current drawing on the right, then switch tabs on the left. Pan and zoom together or turn off synchronization to inspect different details. In this example, the wall between the lab and studio moved **4 feet** between revisions A and B.

![Synchronized split view with the marked-up revision B on the left and the original revision A on the right](docs/split-view.png)

For a change report, use **Document → Compare with another PDF**. Match sheets by number or page position, adjust alignment, and export an overlay with editable revision clouds. Alignment corrects shifts, not rotation or scale changes.

**File → Projects & revisions** keeps a searchable local catalog of saved PDFs. Link each revision as a separate file. The `.orproj` catalog stores paths and extracted text, not backup copies of your drawings.

![Project browser showing floor, furniture and lighting plans for two revisions, with a Latest only filter](docs/projects.png)

## Review with a team

**File → Peer review** connects up to eight computers on a trusted LAN or VPN. Everyone opens identical saved copies of the same PDF. The host starts the review, shares the invitation privately and relays edits while connected. Guests choose **Join with an invitation**.

![Peer review dialog ready to accept an invitation](docs/peer-review.png)

New shapes, notes, text boxes and ink sync over an encrypted connection, along with their replies and statuses. **The PDF, existing annotations and measurements stay local.** Each reviewer saves their own copy. Keep the invitation private and disconnect to revoke it. Read about [reconnection, conflicting edits and session limits](docs/guide.md#peer-review-beta).

## More tools

| Workflow | Where to start |
| --- | --- |
| Mark up drawings | [Drawing shortcuts](docs/guide.md#drawing-and-takeoff-shortcuts) for snapping, grouping, alignment and vertex editing. Save reusable shapes and measurements in the [Tool Chest](docs/guide.md#tool-chest). |
| Manage sheet sets | [Sheets](docs/guide.md#sheets) for sheet detection, linked indexes, revision history and slip-sheet replacement. |
| Prepare PDFs | [Document tools](docs/guide.md#document) for redaction, forms, flattening, encryption and OCR. OCR requires Tesseract; PDF/A export and validation require Ghostscript and veraPDF respectively. |
| Automate repetitive work | [Batch commands and Python examples](docs/guide.md#batch-commands) for merging, comparing and reporting. |

## Run from source

Use Python 3.12 in a virtual environment. From the repository root:

```sh
python -m pip install -e ".[test]"
openrevu docs/riverbend.pdf
```

Run `python -m pytest -q` for the automated suite or `openrevu --selftest` for a startup, markup and save check. See the [manual test plan](docs/testing/MANUAL_TEST_PLAN.md) and [screenshot generator](docs/make_screenshots.py).

OpenRevu is an independent alternative to Bluebeam Revu and is not affiliated with Bluebeam, Inc. Licensed under [AGPL-3.0-or-later](LICENSE). [Third-party notices](THIRD_PARTY_NOTICES.md) · [Lucide icons](openrevu/icons_svg/LICENSE-lucide.txt)
