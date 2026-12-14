# OpenRevu user guide

[Overview and downloads](../README.md) · [Drawing shortcuts](#drawing-and-takeoff-shortcuts) · [Peer review](#peer-review-beta) · [Batch commands](#batch-commands) · [Known limits](#known-limits)

![OpenRevu start page with Open PDF and New from images buttons](start-page.png)

## Status

OpenRevu 1.0 focuses on local 2D drawings, review and estimating. It is not a full replacement for Bluebeam Revu. Group review is still beta.
Read the section "Known limits" before you use it for important work.

- The automatic tests pass on Linux, macOS, and Windows.
- The packaged program starts and passes a self-test on all three systems.
- Automated checks do not cover the full installation and desktop experience.
- Test the software on your own files before you depend on it.

## Install

### Packaged program (no Python needed)

Download the matching desktop package from the [latest release](https://github.com/vineetpadia/openrevu/releases/latest). You do not need Python. Don't download the source code ZIP to install the app.

- **Windows:** Run `*-Windows-Setup.exe` for a Start menu shortcut and uninstall entry. For portable use, extract the Windows ZIP and run `OpenRevu.exe` inside the extracted OpenRevu folder.
- **Linux:** Extract `*-Linux-Install.tar.gz` to a new folder. Run `sh Install.sh` there as your normal user. Or run `./OpenRevu/OpenRevu` from the extracted folder.
- **macOS:** Extract `*-macOS-app.zip` and move OpenRevu.app into Applications. Check the CPU architecture in the release notes first.

Keep the whole extracted folder for portable builds. Windows and macOS builds are unsigned and may be blocked by system policy. See [desktop package details](../packaging/README.md) for requirements and removal.

### From source

Use Python 3.12 (minimum 3.10).

```
python -m pip install -e ".[test]"
```

This command installs PyMuPDF and PyQt5. It also installs the optional packages for signatures and room fill.

Some functions need extra software:

| Function | What you need |
|---|---|
| OCR | The `tesseract` program on your PATH. Tested with version 5.5. |
| PDF/A export | The `gs` (Ghostscript) program on your PATH. Tested with version 10.07. |
| PDF/A check | The `verapdf` program on your PATH. Tested with version 1.31. |
| Room fill | `numpy` and `scipy`. Install them with `python -m pip install ".[fill]"` from the repository root. |
| Digital signatures | `pyhanko`. Install it with `python -m pip install ".[sign]"` from the repository root. |

## Start

Open the window:

```
openrevu drawing.pdf
```

You can open more than one file. Each file opens in its own tab.
You can also drag a PDF onto the window.

Run a batch command without the window:

```
openrevu-cli --help
```

Show the version, or check that the program works without a window:

```
openrevu --version
openrevu --selftest
```

Run the tests:

```
pytest
```

The tests do not open a visible window.

## Window layout

The window follows the Revu workflow.

| Part | What it does |
|---|---|
| **Start page** | Shows when no file is open. Use it to open a file or pick a recent file. |
| **Toolbar** | Open, save, undo, redo, Select, Pan, tool groups, zoom, and page buttons. |
| **Tool groups** | **Shapes**, **Text & Review**, **Stamp & Sign**, and **Measure**. Each button remembers the last tool that you used. Click the arrow to see all tools in the group. |
| **Properties toolbar** | Line colour, fill colour, width, and opacity. It changes the selected markup. If no markup is selected, it sets the values for new markups. |
| **Left panel** | Thumbnails, Bookmarks, Search, Layers, and Sheets. |
| **Right panel** | Properties, Tool Chest, and Measurements. |
| **Markups List** | A table of all markups, below the page. |
| **Status bar** | Shows the scale of the page, the page number, and the zoom. |

Point to an icon to see its name and shortcut.

## Working with large drawings

Choose **View → Theme → Dark** or **Light**. OpenRevu remembers the choice without changing the PDF or its print colors. Use **Ctrl + mouse wheel** to zoom around the pointer. At high zoom the full page stays visible as a preview while the detailed area sharpens after you stop scrolling.

Use **View → Back** and **Forward** (Alt+Left / Alt+Right) to revisit page jumps with the previous zoom and scroll position. Each tab has its own history; reloading the drawing clears it.

![Dark interface with the same Riverbend sheet and a filtered Markups List](dark-theme.png)

**File → Print** fits the selected sheets to the printable area. Choose the current page, a page range or all pages. The app renders in strips to limit memory use. Fit-to-paper output is not a guaranteed scale print.

## Drawing and takeoff shortcuts

The main toolbar stays focused on drawing. These tools appear in menus or when you select a markup:

| Task | How |
|---|---|
| Snap to the drawing | **F8** toggles vector endpoints and line intersections for the active canvas. Hold **Alt** to bypass snapping; **Shift** constrains segments to 45° increments. Scanned pixels are not vectors. |
| Edit a selection | **Ctrl/Shift-click** to add or remove items, or drag from empty space with Shift held. **Ctrl+A** selects the current page. Nudge with arrows (Shift for a larger step). |
| Group or align | **Ctrl+G** groups on the page; **Ctrl+Shift+G** ungroups. Right-click a selection for alignment and distribution. Properties refer to the primary markup. |
| Reshape | Select a line or polygon and drag a vertex. Alt-click a segment to insert a vertex or a handle to remove one where supported. |
| Compare views | **F6** pins the current PDF on the right. Switch tabs on the left. Pan and zoom together, or uncheck **Sync** for independent views. F6 closes the reference and restores side panels. |
| Count repeated symbols | **Measure → Find and count symbols**. Box one symbol, choose pages and sensitivity, review candidates and apply the checked counts in one undo step. Use symbols of the same size and orientation. |
| Estimate quantities | **Measure → Takeoff & estimates**, also available from the Measurements panel. |
| Organize projects | **File → Projects & revisions** opens or creates a local `.orproj` catalog. |

### Takeoff & estimates

- **Formula columns**: Add a numeric column such as `Unit price` from the Markups List header. Use `Value * [Unit price] * 1.1` for price with 10% waste. Missing inputs show `#ERR`. Formulas are read-only in Properties and included in exports.
- **Assemblies**: Give a measured subject material and labor rates per unit. Matching rates stack when subject, measurement kind and unit all match. These are simple cost assemblies, not bills of materials. Formula columns do not change assembly rates. Waste increases material only: 100 ft² at $2 material, 10% waste and $1 labor costs $320.
- **Cost review**: Switch from Measurements to By space or By subject. Check unpriced items before relying on the total. **Excel** creates an independent `.xlsx` with Summary, Takeoff and Rates sheets. Blue inputs include quantities and rates; formula totals update in the workbook. Assignments are fixed: do not reorder the rates. Changes do not flow back to the PDF. Re-export after editing drawings.
- **Spaces & legends**: Draw a named rectangular space. The smallest space containing the center of a markup wins. Draw a page or document legend to show quantities and costs. Legends refresh on edits and save. Use **Export CSV** for itemized estimates.
- **Calibration**: When changing a scale with existing measurements, choose Recalculate, Keep values or Cancel. Recalculation updates affected quantities and labels in one undo step. Keeping values can mix calibrations. A measurement uses one scale at the mean of its vertices, not multiple partial scales. The most recently added matching viewport wins. Check boundaries and totals, especially after moving a markup or replacing a sheet.

### Local projects

Add saved PDFs, link a new revision as a separate file, search by sheet or text, and compare a revision with its predecessor. The SQLite catalog contains local paths and extracted text, **not PDF backups**. Protect the catalog like the drawings. Reindex changed files. Password-protected PDFs are not indexed.

Under **Project tools**, preview saved inputs before confirming. Choose a **new** destination folder. Save pending edits first.

- **Archive** includes complete PDFs for all revisions, not just visible content. Share `project.zip` privately. **Restore** validates SHA-256 checksums and builds a new `project.orproj` with numbered PDF filenames. Keep these files together. Checksums do not establish trust. Limits: 10,000 PDFs, 1 GiB each and 16 GiB total.
- **Slip-sheet** matches sheet numbers between the last two revisions of each eligible set, transferring older markups. Verify positions and scales, especially after rotation or size changes.
- **Links** adds internal links for matching sheet numbers in selectable text within each latest PDF, not between PDFs. Batch tools reject ambiguous numbers and signed or encrypted inputs.

## Basic use

1. Open a PDF.
2. Pick a tool in the toolbar or in the **Tool Chest** panel.
3. Click or drag on the page.
4. The tool returns to **Select** after each markup. Click the pin icon (**Keep tool**) to stay in the tool.
5. To change a markup, click it. Drag it to move it. Drag the square handle to resize it.
6. Right-click a markup to copy it, delete it, set its status, or reply to it.
7. Press **Ctrl+S** to save.

Use **View → Workspace** to switch between Reading, Review and Estimating or save a named arrangement of panels and toolbars. It does not change the drawing.

Right-click a shape for **Line style** (patterns and, on lines, endpoints), or plain FreeText for **Text size**. Right-click an empty area for **Dynamic stamp here**, or choose **Sign → Dynamic stamp**. Author, date and physical page number are fixed at placement. This is not a digital signature.

Press **Ctrl+Z** to undo and **Ctrl+Y** to redo. OpenRevu keeps the last 30 steps.

| Key | Tool | Key | Tool |
|---|---|---|---|
| V | Select | T | Text |
| H | Pan | O | Callout |
| R | Rectangle | N | Note |
| E | Ellipse | I | Highlight |
| L | Line | S | Stamp |
| A | Arrow | M | Length |
| Y | Polyline | K | Count |
| C | Cloud | F | Room fill |
| P | Pen | | |

The **Insert** group has **Image**, **Snapshot** (copies a region to the clipboard as a picture),
**Copy text** (copies the text under a region), and **Link**.
Click a link with **Select** or **Pan** to follow it. Page links and web links are followed.
Links to files and programs are never opened.

### Measure a drawing

1. Pick **Calibrate** (the ruler icon in the **Measure** group). Drag across a dimension that you know.
2. Enter the real length and the unit.
3. Pick **Length**, **Area**, or another measure tool.
4. For a polyline or a polygon, click each point. Double-click to finish.
5. Open **Measurement summary** to see the totals.

**Measure → Scale presets** offers architectural, engineering and metric scales for selected pages or a default. **Manage scales** lists page scales and lets you edit detail viewports. The uncalibrated indicator refers to the page outside detail viewports. Always check a known dimension before pricing work.

You can also set the scale as a ratio. Use the menu **Measure > Set scale by ratio**, or the **Measurements** panel.
The status bar always shows the scale of the current page.

To measure a room, pick **Fill** and click inside the room. OpenRevu finds the walls.
It removes columns and other solid objects from the area.
The walls must form a closed shape. If there is a gap, OpenRevu shows an error.

![Markups, bookmarks, and the page list](bookmarks-and-page2.png)

![Measurement summary](measurement-summary.png)

## Features

### View

- Start page with recent files
- Tabs for many documents
- Continuous scroll, zoom, and fit to width
- Page thumbnails and bookmarks
- Text search with highlighted results
- Password-protected files
- Printing

### Markup

- Rectangle, ellipse, line, arrow, polyline, and revision cloud
- Freehand pen
- Highlight, underline, strikeout, and squiggly underline
- Text box, callout, and note
- Stamps with name and date, and image stamps
- Visual signature
- Redaction marks
- Pictures (**Image** tool)
- Links to a page or a web address (**Link** tool)

A markup is a standard PDF annotation. Other PDF viewers can show it.
OpenRevu stores its own data (measurement values, scales, and review status) in custom keys.
Other viewers may ignore these keys. OpenRevu also reads supported rectilinear PDF page and detail scales, lengths and polygon areas from Revu-style PDFs. It writes standard measurement data for simple lengths and polygon areas where possible. OpenRevu’s own settings take precedence after saving. Existing third-party dictionaries are preserved rather than replaced, so recalibration may not appear in another reader. Check a known dimension after exchanging files. Do not rely on standard export for cutouts, volume, counts, geospatial or unequal-axis scales.

### Edit

- Select, move, resize, and delete a markup
- Copy, paste, and duplicate (shapes, lines, pens, and text boxes)
- Right-click menu
- Change color, fill, width, opacity, subject, and comment in the **Properties** panel
- Undo and redo

### Peer review (beta)

1. Everyone opens a byte-identical, saved PDF in OpenRevu 1.0. The host can invite seven guests on a trusted LAN or VPN. The host relays edits; no external service or account is required. Older review clients cannot join.
2. Choose **File → Peer review**. The host picks their reachable IPv4 address, starts hosting, then copies the invitation. Share it privately. The temporary TCP port must be reachable from each guest.
3. On each guest computer choose **Join**, paste the invitation, and click Join. Check the member count. Hide the dialog to draw; the status bar button reopens it.
4. New shapes, clouds, ink, notes and text boxes sync, including edits, deletion, comments, author, replies and statuses. Existing annotations, measurements, groups, custom fields, stamps, spaces, highlights and document changes are not shared. Keep the review tab active and avoid changing the underlying pages. Save each copy separately.
5. During network loss keep the applications and review sessions open. A guest can **Reconnect** to merge offline changes. Concurrent edits to the same markup resolve as a whole by version counter, then writer ID (host wins ties); use Undo promptly to restore a replaced version. A full session (2,000 records including replies and deletions, or about 800 KB) requires starting over with one agreed saved copy. Disconnect before closing to invalidate the invitation.

Transport uses ephemeral X25519, pairing-code authentication and ChaCha20-Poly1305. Anyone with the invitation can act as a peer until hosting stops. This protocol has not had an independent security audit. The PDF itself is not transmitted. Protect the invitation and your local copies.

### Review

- Set a status: Accepted, Rejected, Cancelled, Completed, or Reviewed
- Add replies to a markup
- Sort and filter the **Markups List**
- Add your own columns to the list (text, number, or choice). Edit the values in the **Properties** panel.
  Right-click the list header to add or remove a column.
- Export the list to a CSV file
- Make a **Markup Summary**: a PDF report with a picture, comment, replies, status, measurement,
  and custom values for each markup (**File > Export Markup Summary**)

### Measure

- Scale by calibration or by ratio
- A separate scale for each page
- A separate scale for one area of a page (a viewport)
- Length, polyline length, perimeter, and area
- Area with cut-outs, rectangle area, and ellipse area
- Room area with the **Fill** tool
- Volume (area multiplied by depth)
- Diameter and angle
- Counts, grouped by name
- Resize a measurement. OpenRevu measures it again. Cut-outs scale with their area.
- Lengths in feet and inches, for example `12' 6 1/2"` (**Measure > Show feet and inches**)
- Measurement summary and CSV export

### Tool Chest

Right-click a shape or measurement and select **Add to Tool Chest**. Place it later from **My Tools**. Measurement presets use the destination scale, retain compatible custom fields and preserve physical volume depth. Presets are stored in a local JSON file.

### Sheets

The **Sheets** panel keeps a record for each page: sheet number, title, discipline, and revision history.
The record is stored in the PDF, on the page. It stays with the page when you move, delete, or save pages.

- **Detect** finds the sheet numbers and titles from the text size. You can edit every value in the table.
- **Revision** adds a revision (name, date, description) to the selected sheets.
- **Index** inserts a sheet index page with a link to each sheet.
- **Slip** replaces sheets with a new version of the drawings. OpenRevu pairs the sheets by sheet number
  (or by page position). The markups, links, bookmarks, scales, and revision history stay with the new sheet.
  Sheets that are only in the new file are added at the end.
- Make a bookmark for each sheet, and a link from each sheet reference (for example "see A-102") to its page.

![The Sheets panel](sheets-panel.png)

The command `openrevu-cli sheets` makes the bookmarks and links in a batch.

### Pages

- Insert a blank page, a PDF, or an image
- Delete, rotate, move, and crop pages
- Extract pages, split a document, and merge documents
- Set page labels

### Document

- Header and footer. You can use `{page}`, `{pages}`, and `{date}`.
- Text watermark and image watermark
- Bates numbers
- Flatten (put markups into the page)
- Permanent redaction of text, images, and line art
- OCR text layer
- Document properties
- Form fields: create, list, and fill
- Show and hide layers
- Comparison of two versions of a drawing set (see below)
- PDF/A export (see below)
- File size optimization
- AES-256 encryption

### Compare two versions

**Document > Compare with another PDF** pairs the sheets by sheet number, or by page position.
It reports each sheet as changed, unchanged, added, or removed. For a changed sheet it shows:

- the share of the drawing that changed. A difference of one pixel is ignored.
- the words that were added and removed.

Choose automatic translation alignment, manual offsets in points, clouds only or a plain overlay. Check the reported shifts and editable revision clouds; this does not correct rotation or rescaling. Comparison, symbol matching and OCR run in cancellable worker processes.

Comparison also makes an overlay PDF (red = only in the old version, blue = only in the new version)
and a CSV report. The command `openrevu-cli compare` does the same.

### PDF/A

**File > Export as PDF/A** makes a PDF/A-1b, 2b, or 3b copy with Ghostscript. If veraPDF is installed,
OpenRevu checks the copy and shows the result. OpenRevu never says that a file is PDF/A on its own.
It reports only what veraPDF says. Markups are flattened into the pages.
PDF/A-1 does not allow transparency. OpenRevu mixes semi-transparent markups with white. If a page
still loses its selectable text, the report says so. Use level 2b in that case.

### Tool Chest from Bluebeam

**File > Import Bluebeam tool set (.btx)** adds the tools of a Bluebeam tool set to **My Tools**.
OpenRevu reads shapes, lines, arrows, clouds, pens, text boxes, callouts, and notes.
It lists the tools that it cannot read (for example stamps), with the reason.

> The `.btx` format is not documented by Bluebeam. OpenRevu reads it from the description of the Bluebeam
> community, and the tests use files built to match that description. It has not been checked against files
> from every Bluebeam version. If an import fails on a real file, please open an issue.

### Saving and recovery

Save and Save As check for changes to the original and warn about targets that appear digitally signed. Choose **Save As** with a new name to preserve the original. Rewriting a signed file invalidates signatures; the warning is not cryptographic verification. Normal saves preserve the existing encryption and permission settings. Separately generated reports and extracts cannot inherit passwords you have not supplied. Use a separate destination for exports.

OpenRevu saves a copy of each document that has unsaved changes every minute. If the program closes
unexpectedly, it offers to restore these documents the next time you start it. A copy of a
password-protected file is encrypted. OpenRevu removes the copy when you save or close the document.

### Signatures

- Sign a PDF with a PKCS#12 certificate
- Check a signature against the trusted certificates that you supply

Use the field `verdict_ok` to decide if a signature is good.
It is true only when the signed data is unchanged, the signature is correct,
the certificate is trusted, and nobody changed the file after signing.

### Batch commands

`openrevu-cli` has these commands:

`merge`, `split`, `watermark`, `flatten`, `optimize`, `redact`, `ocr`, `encrypt`, `csv`, `summary`,
`compare`, `numbering`, `footer`, `sheets`, `report`, `pdfa`, `run`

Use `--in-password` when the input file has a password.

### Scripts

You can write your own automation in Python. The command `run` opens the input file, runs your script, and saves the result to the output file.
The script gets a variable named `doc`.

```
openrevu-cli run input.pdf output.pdf add_counts.py
```

Example script `add_counts.py`:

```python
doc.add_count(0, (100, 200), group="Door")
doc.watermark("DRAFT")
```

You can also import the library:

```python
from openrevu.core import Document

doc = Document("input.pdf")
doc.add_length(0, [(0, 0), (100, 0)])
doc.save("output.pdf")
```

All coordinates are in points (1/72 inch). The origin is the top-left corner of the page as you see it.
This is also true for rotated and cropped pages.

## Known limits

OpenRevu does not have these functions:

- **Hosted sessions.** Direct review supports eight participants, not persistent Studio Sessions or shared cloud storage. Advanced line and font styling is not synchronized.
- **A full Bluebeam tool-set import.** Only the `.btx` tool sets are read (see above), not `.bpx` or `.bax` files.
- **Shared project hosting.** Project catalogs are local, not synchronized between users.

OpenRevu has these limits:

- Comparison works on rendered pixels and words. It does not understand the drawing. It is slow on very large sheets.
- The **Fill** tool needs a closed boundary. A curved wall becomes many short straight segments.
- A count marker has a fixed size. You cannot resize it.
- Highlight, underline, strikeout and stamp markups cannot be copied or saved as tools. Measurements can be saved as tools but not copied via the clipboard.
- Undo and redo retain up to 64 MiB of snapshot bytes per document in memory. Additional snapshots use private temporary files; large PDFs can still use significant disk space and transient memory. Protected documents retain encryption. Closing a tab releases the history.
- Signature checks use only the certificates that you supply. OpenRevu does not use the system trust store.
  It does not check for revoked certificates.
- The packaged programs do not include Tesseract, Ghostscript, or veraPDF.
- Windows Setup and the macOS app wrapper have not been manually verified on native desktops.

## Contribute

A person (or a computer-use agent) can test the window by hand with `docs/testing/MANUAL_TEST_PLAN.md`.
The script `docs/testing/make_samples.py` makes the sample files that the plan uses.

Run `pytest` before you send a change. Add a test for each fix or new function.
After an editable installation, run `python docs/make_screenshots.py` from the repository root to rebuild the screenshots and the [Riverbend sample](riverbend.pdf). The script uses offscreen Qt widgets and temporary settings.

## Credits

The PDF scale and viewport support, printing, large-sheet zoom, file safety and view controls incorporate or adapt work from [mdouglass95’s OpenRevu fork](https://github.com/mdouglass95/openrevu/tree/7fe0e47), under the project’s AGPL license.

The icons come from [Lucide](https://lucide.dev) (ISC licence). The licence text is in `openrevu/icons_svg/LICENSE-lucide.txt`.

## Licence

OpenRevu uses the AGPL-3.0-or-later licence. The PyMuPDF library requires this licence.
