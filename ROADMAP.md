# GIS to CAD Exporter — Development Roadmap

This document tracks planned work. Unchecked items have not been completed.
The order reflects export correctness first, followed by configurable labels,
arrows and lineweights. Implementation details and defaults are proposals to
confirm before coding; no single CAD lineweight convention fits every client.

## Priority 0 — Export correctness and safety

### 1. Correct US survey feet in DXF metadata

- [x] Change the US survey feet selection to use the correct DXF `INSUNITS` code: 21, not 3 (miles).
- [x] Ask for confirmation before loading a setup with ambiguous unit code 3 as US survey feet; cancel if declined.
- [x] Test metric, international feet and US survey feet in saved setups and exported DXFs.
- [x] Clarify that choosing DXF units sets metadata and does not reproject or rescale source coordinates.

### 2. Make arrow direction trustworthy

- [x] Clearly distinguish line digitization direction from confirmed flow direction.
- [x] Default arrows to off; require an explicit direction choice before drawing arrows.
- [x] Support user-selected forward or reversed digitized geometry direction across line layers.
- [x] Retain an option to disable arrows and test both built-in and custom line assets.
- [ ] Evaluate per-feature direction attributes and per-asset direction settings in a later milestone.

## Priority 1 — Customizable labels, arrows and lineweights

### 3. Label settings GUI and saved profiles

- [x] Add a label settings control for built-in and custom line and point asset types.
- [x] Allow labels to be enabled or disabled per asset type.
- [x] Allow users to select and order source fields, separators and fixed text for label content.
- [x] Allow a global default text height and per-asset overrides in drawing coordinate units.
- [x] Provide a label preview and show missing or unavailable fields clearly.
- [x] Provide a per-asset choice to include or exclude labels for abandoned features.
- [x] Apply settings to line and point assets, including point types that currently have no default labels.
- [x] Save and restore all label settings in the existing `.gis2cad.json` profile.
- [x] Preserve current label behavior when loading older profiles without these settings.
- [x] Keep per-asset text size changes from unexpectedly resizing symbols or arrows.
- [x] Validate settings and handle null, empty or missing field values predictably.
- [x] Test GUI behavior, profile round trips and exported DXF text, height and placement.
- [ ] Validate the workflow visually in QGIS and a representative CAD application.
- [ ] Evaluate labeling custom polygon assets in a later milestone.

**Design decision:** labels use any source-layer field without requiring Python expressions.

### 4. Adjustable arrow sizing and display

- [x] Provide independent controls for arrow length and full base width.
- [x] Explain arrow dimensions in drawing coordinate units and their relation to plot scale.
- [x] Provide global defaults and per-asset overrides for built-in and custom line assets.
- [x] Allow custom arrow dimensions independent of label height and point-symbol size; retain label-relative sizing as the legacy default.
- [x] Make enable/disable and minimum pipe length behavior clear, including for custom assets.
- [x] Save and restore arrow sizing and display settings in the profile.
- [x] Preserve the appearance and behavior of older profiles unless the user chooses otherwise, subject to the safety decision above.
- [x] Test arrow dimensions, direction, thresholds, disabled state and profile round trips.
- [ ] Validate sizing visually in QGIS and a representative CAD application.

### 5. Industry-appropriate CAD lineweights

- [x] Confirm whether a target CAD standard or sample drawing is available; none was provided.
- [x] Offer an optional suggested starting point plus per-asset overrides.
- [x] Preserve CAD defaults for existing workflows and older profiles.
- [x] Use DXF layer lineweights and BYLAYER entities rather than changing pipe geometry width.
- [x] Use valid DXF lineweight values and distinguish plotted millimetres from coordinate units.
- [x] Cover public, private, abandoned, symbol and label layers.
- [x] Document how CAD plot styles, viewer settings and local standards can change the result.
- [x] Save and restore the chosen values and overrides in the profile.
- [x] Inspect exported DXF layer properties with automated tests and a real sample.
- [ ] Verify the appearance and plotted output in LibreCAD or another representative CAD viewer.

**Design decision:** retain CAD defaults unless selected otherwise. The optional 0.25 / 0.18 mm starting point is an example, not a universal municipal standard.

## Priority 2 — Reliability and interoperability

### 6. Prevent loss of unsaved configuration

- [x] Detect changes to setup options since the last successful save or load.
- [x] Include field mappings, labels, arrows, lineweights and custom assets in change detection.
- [x] Prompt on plugin close only when configuration changes are unsaved.
- [x] Offer **Save**, **Discard** and **Cancel** in the close prompt.
- [x] Keep the plugin open if saving fails or the save dialog is cancelled.
- [x] Use atomic file replacement and mark the setup saved only after a successful write.
- [x] Avoid a prompt for an unchanged setup or after a successful save.
- [x] Protect unsaved changes when loading a different setup.
- [x] Remember the last successfully saved or loaded setup path in QGIS settings.
- [x] Restore that setup automatically when the export dialog is created.
- [x] Retain unavailable GeoPackage layer names and warn when restoring a setup.
- [x] Test close, Escape, save/discard/cancel, failure paths and cross-process setup restoration.
- [ ] Verify QGIS shutdown and plugin unload behavior interactively; cancellation of host shutdown is not guaranteed.

### 7. Export error handling and reporting

- [x] Report background export exceptions clearly and restore the GUI to a usable state.
- [x] Report skipped features, missing fields, unsupported geometry and output failures.
- [x] Test partial exports, failure paths and warnings, including the background worker.
- [x] Preserve existing output if an export fails; never overwrite the input GeoPackage.
- [x] Report zero-feature exports as failures instead of saving empty drawings.
- [x] Warn about invalid polygon topology while preserving exportable outlines.
- [ ] Validate failure and partial-export messages interactively in QGIS and a CAD viewer.
- [ ] Evaluate broader geometry-validity checks beyond the current reported cases.

### 8. Repeatable tests and sample data

- [ ] Create a small, redistributable or reproducible test fixture with documented provenance and licensing.
- [ ] Cover rendering states, geometry types, missing values, units and profile compatibility.
- [ ] Document how to run the headless tests and how to inspect a DXF in CAD software.
- [ ] Rebuild and validate the local Galveston sample before using it as a reference fixture.

### 9. Customizable built-in symbols and regional libraries

The current hydrant, valve and other built-in point symbols are generic; they are not verified as Alberta or municipality-specific standards. Existing custom assets can use basic shapes, but do not replace a built-in asset's symbol.

- [ ] Confirm the target municipality or consultant standard, including example hydrant and valve symbols.
- [ ] Provide a GUI to choose an alternate symbol for each built-in point asset while preserving the current defaults.
- [ ] Investigate importing user-supplied named **DXF blocks**; treat DWG conversion as a separate compatibility question, not an existing feature.
- [ ] Provide a symbol preview and controls for insertion point, reference orientation and size in drawing units.
- [ ] Preserve GIS-driven rotation, labels, XDATA, layer assignment, BYLAYER lineweights and abandoned styling when replacing symbols.
- [ ] Store symbol choices and library references in saved setup profiles; define a portable path or packaging strategy.
- [ ] Warn clearly if a symbol library, block, font or dependency is unavailable; do not silently substitute another symbol.
- [ ] Handle nested blocks and unsupported external references safely and report import limitations.
- [ ] Verify rights and redistribution terms before bundling any municipal or third-party library.
- [ ] Test symbol selection, profile reload, missing libraries and representative CAD output.

**Research references:** [Calgary CAD standards and downloads](https://www.calgary.ca/development/cad-standards.html), including its [standard symbol PDF catalogues](https://www.calgary.ca/content/dam/www/cs/iis/documents/cad/standard-symbols.zip); and [Red Deer Design Guidelines, Appendix A digital drawing standards](https://www.reddeer.ca/media/reddeerca/city-services/engineering/publications/Design-Guidelines.pdf). These are municipality-specific examples, not a confirmed province-wide symbol standard. Calgary's standards page notes third-party copyright in parts of the standards.

### 10. CAD interoperability enhancements

- [x] Add opt-in point-symbol rotation from a GIS field with documented angle conventions and symbol reference.
- [x] Embed selected or all GIS fields in DXF XDATA with safe size checks and source identity.
- [x] Provide optional CSV extraction from the original DXF for attribute inspection.
- [x] Preserve rotation and attribute choices in setup profiles; keep older setups opted out.
- [x] Test typed values, multipart entities, rotation, CSV extraction and failure safety.
- [ ] Support configurable CAD layer names per asset type.
- [ ] Verify XDATA display and round-trip preservation in target CAD applications; do not assume LibreCAD preserves it.

## Priority 3 — Documentation and distribution

- [x] Reconcile README feature status and limitations with the implemented custom polygon outlines.
- [ ] Document setup compatibility, coordinate units, symbol sizes and lineweights.
- [ ] Evaluate ArcGIS annotation conversion after core export and labeling are reliable.
- [ ] Add a toolbar icon and accurate repository, tracker and author metadata.
- [ ] Test installation on supported platforms before pursuing QGIS Plugin Manager distribution.

## References for lineweight design

- [ezdxf lineweights: valid values and DXF units](https://ezdxf.readthedocs.io/en/stable/concepts/lineweights.html)
- [Autodesk: DXF layer table properties](https://help.autodesk.com/cloudhelp/2026/ENU/AutoCAD-DXF/files/GUID-D94802B0-8BE8-4AC9-8054-17197688AFDB.htm)
- [Autodesk: plot style table settings](https://www.autodesk.com/support/technical/article/caas/sfdcarticles/sfdcarticles/Plot-style-table-settings-explained.html)
- [ISO 128-2:2022 overview](https://www.iso.org/standard/83355.html) — general technical drawing conventions, not a substitute for a project's municipal CAD standard.
