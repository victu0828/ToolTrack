# ToolTrack: tool issue and production tracking

**English** | [繁體中文](README.zh-TW.md)

A single-user Windows desktop application. All data lives in one SQLite file on the local machine; nothing goes to the cloud. It has six modules:

| Tab | Purpose |
|---|---|
| Issues | Record and follow tool errors and anomalies, with time spent in each status |
| Runs | Run and retest times for each wafer |
| SAT | SAT, qualification, verification and other test cases, each tracked to a status and a result |
| Events | Work that is not tied to one tool, such as waiting for front-end wafers before production or preparing a new tool for move-in |
| Actions | A to-do list, one line per task, with your own categories and fields |
| Probe Cards | Which probe card is on which tool, which cards are idle, and the history of card changes (formerly a separate record sheet, merged in 0.5.5) |

The interface is available in Traditional Chinese (default) and English; switch under **File → Settings → General**.

---

## 1. Getting started on Windows

Requires Python 3.10 or later (3.11 or newer recommended). Check with `python --version` at a command prompt.

| To do this | Do this |
|---|---|
| Run the program | Double-click `run.bat` |
| Build an .exe | Double-click `build_exe.bat` |
| Run the automated tests | Double-click `run_tests.bat` |

The first time you run any of the `.bat` files, it creates a `.venv` folder and installs the required packages with pip. This takes a few minutes and needs an internet connection; after that nothing more is installed.

### Building an .exe

Double-click `build_exe.bat`. When it finishes, the program is at:

```
dist\ToolTrack\ToolTrack.exe
```

- To use it on another PC, **copy the whole `dist\ToolTrack` folder**. That PC does not need Python.
- After building, the script starts the program once as a check (a window flashes and closes) to confirm that the database, time zone and export all work.
- The build uses onedir mode (one folder), which starts faster and is less likely to be flagged by antivirus software. On a managed PC with antivirus or an application allowlist, IT may need to approve it.
- Builds can only be made on Windows, and the resulting .exe runs only on Windows.

### After the first start

Under **File → Settings**, set these up in order:

1. **Tools**: tool IDs (an ID cannot be renamed once created)
2. **Parties**: customers, ATE vendors and equipment makers, each with a type
3. **Categories**: an issue category tree, as deep as you need
4. **Test categories** and **Test templates**: categories and predefined standard tests for the SAT tab
5. **Event types** and **Event stages**: types for the Events tab, each with its own list of stages
6. **Action categories** and **Action custom fields**: categories for the Actions tab and any extra fields you want (optional)
7. **Probe card custom fields**: any extra fields you want to keep for each probe card (optional)
8. If needed, adjust **Party types** and **Pending reasons**

---

## 2. Where the data is stored

By default everything is in `%APPDATA%\ToolTrack\` (paste this into the File Explorer address bar to open it):

| File | Contents |
|---|---|
| `ToolTrack.db` | The database; all data is in this one file |
| `backups\` | Backups |
| `config.json` | Settings (time zone, language, paths, window size and so on) |
| `tooltrack.log` | Log file; look here when something goes wrong |

The locations of the database and the backup folder can both be changed in Settings.

### Backup and restore

An SQLite database is a single file, so a backup is a complete copy of that file.

| Kind | When | File name ends with | Deleted automatically? |
|---|---|---|---|
| Automatic | Once a day at startup (repeated starts on the same day keep only the latest) | `_auto.db` | Only the latest N are kept (default 10) |
| Before upgrade | Before a new version upgrades the database structure | `_pre-migration-XXXX.db` | No |
| Manual | File → Back up now | `_manual.db` | No |
| Before import | Before File → Import data (CSV) replaces the data | `_pre-import.db` | No |

It is a good idea to point the backup folder at a network drive or a synced folder in Settings, so the backups survive a failed hard drive.

**To restore**: close the program, copy the backup you want to the database location, rename it to `ToolTrack.db` to replace the existing file, and start the program again.

### Moving the data to another PC (CSV)

Day to day, the data lives in `ToolTrack.db`. To move it, export it to a single CSV file:

1. On the old PC: File → **Export data (CSV)** and save the file (the default name looks like `ToolTrack_data_2026-W50_2026-12-11.csv`).
2. On the new PC: install **the same version** of ToolTrack, start it once, then File → **Import data (CSV)** and choose the file.

Notes:

- Import **replaces** all data on the new PC with the contents of the file; it does not merge. You are asked to confirm first, and a backup is made automatically (ending in `_pre-import.db`, never deleted automatically).
- Both databases must have the same structure version (shown under Help → About). If they differ, the import is refused; update both PCs to the same version first.
- If the file is wrong, the columns do not match or the contents are inconsistent, the program explains why and leaves the database unchanged.
- The file contains every table, one section per table: `#table,table_name`, then the column names, then the rows. Empty values are written as `\N`. You can open it in Excel or Notepad to look, but **do not edit and save it in Excel**: Excel changes IDs with leading zeros and time formats on its own.
- Settings (time zone, language, column widths and so on) are not in this file; they are in `config.json`.

---

## 3. Features

### Issues

- Statuses: Open / In Progress / Pending / Monitoring / Closed / Cancelled. Any status can change to any other.
- Choosing Pending requires a reason. If the reason is linked to a party type (for example, waiting for the customer fab), you also pick a party of that type. If the tool has a default party of the matching type, it is filled in automatically.
- Status is changed with **Update status / progress**. Every status change or progress note writes a log entry. The time defaults to now and can be set to an earlier time (for entries recorded after the fact), but not earlier than the previous entry and not in the future.
- **View** above the list switches between open issues, the Pending list, stale issues and all issues; combined with the **Tool** filter it shows the history of one tool. Issues with no new entry for longer than the threshold are shown in red.
- Selecting an issue shows its timeline, the time spent in each status and the full log on the right. Double-click a log entry to correct its time or note.
- The **Time statistics** sub-tab computes averages and medians for each metric by tool, category, sub-module and date range, ranks Pending reasons and shows how long each party held things up. It can be exported.
- All time statistics are computed live from the log; the database stores no statistics.

### Runs

- The upper half lists runs; the lower half shows the retests of the selected wafer.
- Calculated automatically: run time, wait time before retest and retest time. Only times are calculated; there is no yield analysis.
- The date defaults to the date of the start time and can be set by hand.
- **Open issue for this wafer** opens a new-issue dialog that is already linked to the run.

### SAT

Works the same way as the Issues tab: one test is one test item with one result.

- Each test has a tool, a category, a test name, a description of what to do, a status, a result (Pass / Fail / NA), a result note and a next step.
- **Categories**: SAT, Qualification, Verification and Test case by default. Add, rename or deactivate them under Settings → Test categories.
- **Templates**: enter predefined standard tests (name and default description) under Settings → Test templates.
  - When adding a test, choose a template to fill in the name and description; both can still be edited.
  - Choose **(custom, write your own)** to write everything yourself, for non-standard tests.
  - **Add from templates**: choose a tool and a category, and one test is opened for each template you tick.
- **Status and time**: the six statuses, Pending reasons and who is being waited on, the log of every change, the timeline, time in each status and the red mark for stale items all work exactly as for issues.
- **Result**: entered under **Update status / result**. A test must have a result before it can be closed. Changing only the result needs no extra note; the log records `Result: …` automatically.
- The list can be filtered by category and result, and grouped by category, tool, status, result or Pending reason.
- Besides averages and medians, **Time statistics** shows how many tests are Pass, Fail, NA or not yet filled in.
- **Open issue for this test** opens a new-issue dialog that is already linked to the test.
- Tests cannot be deleted; set one opened by mistake to Cancelled.

### Events

For work that does not belong to a single tool, or that happens before a tool has been registered. Works the same way as the Issues tab.

- Each event has a type, title, description, status, stage, planned date, related party, related tool and next step. **Related party, related tool, planned date and stage are all optional.**
- **Types**: production preparation, move-in, pre-SAT, SAT and other by default. Add, rename or deactivate them under Settings → Event types.
- **Status and time**: the six statuses, Pending reasons and who is being waited on, the log of every change, the timeline, time in each status and the red mark for stale items all work exactly as for issues. When Pending needs a party, the event's related party is offered first.
- **Stages**: each type has its own list of stages, maintained under Settings → Event stages and shown in ascending sort order.
  - Move-in has planning, arrival, installation, pre-SAT, SAT and handover by default; other types start with no stages, and you add your own.
  - The stage is changed under **Update status / stage**. Like a status change, it writes a log entry (with `Stage: old → new` added to the note automatically); changing only the stage needs no extra note.
  - The bottom of the metrics table in the detail view lists the total time spent in each stage; nothing more accumulates after the event ends.
  - A stage can be moved back or cleared. Status and stage are independent and never change each other.
- **Planned date**: events past their planned date and not yet finished (not Closed or Cancelled) are shown in red, and **View → Overdue** shows only those. The planned date itself does not count as overdue.
- The list can be filtered by type and tool, and grouped by type, status, stage, related party, tool or Pending reason.
- **Time statistics** works as for issues and also shows how many events are overdue.
- Events cannot be deleted; set one opened by mistake to Cancelled.
- If you change an event's type while editing it, its stage no longer belongs to the new type, so it is cleared and a log entry is written.

### Actions

A simple to-do list, one line per task.

**Three ways to add:**

| Method | How |
|---|---|
| Quick add (the top row) | Type the tool number and the task, then press Enter. Tool and category stay filled in, so you can enter several in a row |
| New action… | Opens a dialog where you can also set the owner, due date and custom fields; the task can span several lines |
| Paste several lines… | Choose the tool, category and so on, then paste several lines of text; each line becomes one action. Blank lines are skipped, and leading "-", "•", "☐", "1." or "2)" are removed |

**The tool field only needs a number:**

- Typing `3` finds the tool whose ID ends in the number 3, for example `PRB-03` or `T3`. Leading zeros are not needed.
- You can also type the full ID, its beginning or any part of it (case-insensitive), or pick from the drop-down list.
- Leave it empty for no tool.
- If what you type matches several tools (for example both `PRB-03` and `CP-03`), or none, the program tells you which and asks for more characters. It never guesses.

**Done:** click the box (☐) in the first column to mark a task done and record the time; click again to undo. The toolbar button and the right-click menu do the same. Done tasks are greyed out and hidden when **Show** is set to Open.

**Due dates:** a task past its due date and not done shows the date in bold red (the due date itself does not count as overdue). The counts of open and overdue tasks are shown above the list. Open tasks are sorted by due date, nearest first, with undated tasks last.

**Editing and deleting:** double-click a row (outside the first column) or click **Edit action**. Every field can be changed, including done, completion time and creation time. Actions can be deleted after confirmation.

**What you define yourself:**

- The task is free text.
- **Categories**: add, rename or deactivate them under Settings → Action categories. There are no built-in categories.
- **Custom fields**: add your own fields under Settings → Action custom fields (for example lot, priority or meeting). Each field adds a column to the list and a box to the add and edit dialogs; the content is free text, searchable, and included in exports and reports. Deactivating a field hides it but keeps what was entered, and reactivating brings it back. Fields are text only, with no drop-down lists or number formats.

### Probe Cards

Records which probe card is on which tool. The tab is organized by tool.

> **Note:** the probe card record sheet used to be kept separately, as a standalone record outside this tool. As of version 0.5.5 it is merged into ToolTrack and kept on this tab.

**Tools table (top).** One row per tool, taken from the tools you set up in Settings, showing the card that is mounted now.

- Type a card ID straight into the **Probe card** cell (double-click the cell, or select it and start typing). A new ID mounts that card, a different ID changes the card, and clearing the cell removes it. Card IDs are not case-sensitive.
- Or use **Mount / change probe card…** and **Remove probe card**, which also let you set the time and add a note.
- If the ID is not known yet, the program asks before adding the new card; it never creates one silently.

**Idle cards.** The line at the top of the tab shows how many cards are idle and which ones. The card list at the bottom left shows idle cards by default; switch it to mounted, all, or retired.

**Card change records (bottom right).** Every mount, removal and move is recorded with its time. Select a tool to see what went on and off it, or select a card to see where it has been. The time and note of a record can be edited, and any record can be deleted with **Delete this record**:

- Deleting a card's latest record puts the card back where it was before that change.
- Deleting an earlier record joins the card's remaining records together; the card's current location does not change. If a record ends up describing no move at all (from A to A), it is removed as well.
- If the deletion would put the card back on a tool that now holds another card, the program asks you to remove that card first.

**Rules.**

- A tool holds one card at a time. Mounting a new card removes the old one automatically, and the old one becomes idle.
- A card is in one place at a time. Entering it on another tool moves it there directly.
- Times must stay in order for each card: a change cannot be dated before that card's previous record.
- A card that is no longer used can be retired, which takes it off the idle list; it must be removed from its tool first. Any card can also be deleted, together with its change records, even while it is mounted (the tool is then left without a card). For a card that is simply no longer used, retiring is the better choice because the history is kept.

**Your own fields.** Add fields under Settings → Probe card custom fields (for example model, pin count or vendor). The data belongs to the card and moves with it to another tool. Each field adds a column to both tables and a box to the card dialog; the content is free text and searchable. Deactivating a field hides it but keeps what was entered.

Both tables can be sorted by clicking any header (the defaults are tool ID and card ID) and exported. Probe cards are not part of the daily and weekly reports.

### Changing saved data

Saved data on the Issues, Runs, SAT and Events tabs can always be changed, in two ways (for Actions, see the previous section):

| What to change | How |
|---|---|
| Details (description, tool, category, sub-module, title, planned date, next step, opening time…) | Select the item and click **Edit details**, or **double-click** it in the list. On Runs the buttons are **Edit run** and **Edit retest** |
| Status, Pending reason and who is being waited on, a test's result, an event's stage | Click **Update status / progress** (**Update status / result** for SAT, **Update status / stage** for Events). These leave a log entry, so they are kept apart from the details |
| The status, Pending reason, party, time or note of one log entry (and the stage, for events) | Select the entry in the log table on the right and click **Edit this record**, or double-click it |
| An extra entry, or an entry that is wrong as a whole | Select it in the log table and click **Delete this record**. The opening entry cannot be deleted on its own |
| A whole issue, test or event that should not exist | Select it in the list and click **Delete issue**, **Delete test** or **Delete event** (also in the right-click menu) |

- **Right-click** in a list or log table to see every action available for that row.
- After an entry is edited or deleted, the whole log is rebuilt: each entry's previous status equals the new status of the entry before it, the item's current status equals the last entry, and the timeline and time statistics are recalculated.
- Editing an entry follows the same rules as updating the status: Pending needs a reason, a reason linked to a type needs a party, and the time must lie between the entries before and after it.
- The note of an entry is never rewritten automatically. For example, after changing the stage of an event's log entry, edit the `Stage: old → new` text in the same dialog yourself.
- A test's result is not part of the log, so editing or deleting entries never changes it; use **Update status / result**. A test cannot become Closed without a result.
- The previous status and the entry time cannot be edited directly: the previous status follows from the entry before, and the entry time is when the entry was actually typed in.
- Deleting an issue, test or event removes it together with all of its log entries, and cannot be undone. The confirmation message names the item and says how many log entries go with it. Other data linked to it (for example a run or a SAT test linked to the issue) is not deleted; only the link is removed. If you only want to stop working on something but keep its history, set it to Cancelled instead.
- Runs, retests, actions and probe cards can be deleted as well.

### Daily and weekly reports

**Reports → Export daily report… / Export weekly report…** produces one Excel file.

1. Choose a date: the day itself for a daily report, or any day in the week for a weekly report. A week runs from Monday to Sunday (ISO week); the dialog shows the week number, the period and the file name.
2. Tick what to include: the five modules (Issues, Runs, SAT, Events, Actions), plus optionally the change log and, in the details, items that are still open but had no change this week. Daily and weekly reports remember their own choices.
3. Choose where to save. File names include the ISO week and dates: `ToolTrack_Daily_2026-W50_2026-12-11.xlsx`, `ToolTrack_Weekly_2026-W50_2026-12-07_2026-12-13.xlsx`.

File contents:

| Sheet | Contents |
|---|---|
| Summary | **Activity in the period**: items opened, closed, cancelled and reopened, log updates and so on. The daily report shows Day / Week / Total side by side; the weekly report shows each day from Monday to Sunday, then Week and Total.<br>**Open items**: Open, In Progress, Pending, Monitoring, total and stale (plus overdue, for events). The daily report compares week start, previous day and the day; the weekly report shows week start and the end of each day. The last column is the change (increases in red, decreases in green) |
| Issues / SAT / Events | One row per item: status at the end of the period, Pending reason and party, change on the day (daily report only), changes this week, latest note this week, opening time, last entry and days since the last update. **Yellow means changed on the day, blue means changed this week**; rows without color are still open but did not change this week |
| Runs | The week's runs: week, date, weekday, wafer, tool, start and end, run time, failed dies, number of retests and retest time |
| Actions | Actions added or completed that week, plus those still open: tool, category, task, owner, due date, custom fields, status at the end of the period (open / done / overdue), change on the day and changes this week. The summary sheet also shows how many were added and completed, and how the open and overdue counts changed |
| Change log | Every status change in Issues, SAT and Events that week, in time order; the first three columns are week, date and weekday |

Notes:

- In a daily report, "Week" counts up to and including the report date; "Total" counts from the earliest data to the end of the report period.
- Days of the week that have not happened yet are left blank. Today's open-item counts are taken at the moment the report is generated.
- All figures are calculated from the status log at the time of export and are not stored. If log times or statuses are later corrected, exporting again gives the new figures.
- Pass / Fail / NA for SAT means the current result of tests completed during the period.
- Sheets are set to landscape and fit to one page wide, ready to print or save as PDF.

### General

- All windows and dialogs can be resized, splitters can be dragged, and window sizes are remembered.
- Column widths:
  - A table you have not adjusted stretches its columns in proportion to fill the window.
  - Once you drag a column edge, that table behaves like Excel: only the dragged column changes, the others stay fixed, a horizontal scroll bar appears when the table is wider than the window, and resizing the window no longer adjusts it.
  - Adjusted widths are remembered and restored next time.
  - To go back to automatic widths, right-click the table header and choose **Reset to automatic column widths**.
- Sorting: in the Issues, Runs, SAT, Events and Actions lists, click any column header to step through three orders:
  1. **Last changed** (the default): the most recently changed record first.
  2. **Ascending** by the clicked column, marked ▲ in the header.
  3. **Descending** by the clicked column, marked ▼.

  A third click goes back to last changed; clicking another column starts with ascending on that column. Each column is ordered by what it means:

  | Column | Order |
  |---|---|
  | ID, linked issue | As numbers: #2 comes before #10 |
  | Tool, Wafer ID and other text (category, content, owner, party, note, custom fields) | Case-insensitive, with digits read as numbers: Tool2 comes before Tool10. Chinese text follows character code order, so identical values end up together |
  | Status | Workflow order: Open → In Progress → Pending → Monitoring → Closed → Cancelled |
  | Stage (Events) | The stage order set in Settings |
  | Result (SAT) | Pass → Fail → NA |
  | Done (Actions) | Ascending puts open actions first. Clicking the header only sorts; clicking a box below marks the action done |
  | Fail die, retest count | As numbers |
  | Times, dates, durations | Chronological, or by length for durations |

  Records with no value in the column (not finished, no due date, no owner) always come last. Records with the same value are ordered by last change, most recent first. The current order is shown above the list, and each list remembers its own order for next time. When a list is grouped, the order applies inside each group, and exports follow the order on screen.
- Every list has **Export** to Excel (.xlsx) or CSV, which saves what is currently shown after filtering. Default file names include the ISO week and date (for example `issues_2026-W50_2026-12-11.xlsx`). Excel files are formatted: frozen header row, borders, column widths fitted to the content and filters enabled.
- All times are stored in UTC and shown in the time zone set in Settings (Asia/Taipei by default; Asia/Tokyo and others are available).

---

## 4. Version management

### Software version

Semantic versioning, `MAJOR.MINOR.PATCH`, **defined only in `src/tooltrack/version.py`**. The window title, the About dialog, `pyproject.toml` and the build configuration all read it from there.

### Using git

**First time only**, open a command prompt in the project folder:

```
git init
git config user.name "Your Name"
git config user.email "you@example.com"
release.bat
```

`release.bat` runs the tests, commits all current files as one version and tags it with `v` plus the version number (for example `v0.5.2`).

To publish to GitHub or a company GitLab, first create an **empty** repository on the site (do not let it generate a README), then:

```
git remote add origin <repository URL>
git push -u origin HEAD --follow-tags
```

**For each new release:**

1. Change the version number in `src/tooltrack/version.py` (the only place it needs changing)
2. Add a section `## new version (date)` with this release's changes at the top of `CHANGELOG.md`
3. Double-click `release.bat`; to push to the remote as well, run `release.bat --push` at a command prompt
4. Double-click `build_exe.bat` to rebuild

What `release.bat` checks:

| Situation | Result |
|---|---|
| `CHANGELOG.md` has no section for this version | No release; you are asked to add it first |
| A tag for this version already exists (the version number was not changed) | No release; you are asked to change the version number first |
| Not all tests pass | No release (add `--skip-tests` if you really want to skip them) |
| All checks pass | The commit title is `ToolTrack v<version>` and the body is the CHANGELOG section; then the tag is added |

Notes:

- The version number is never incremented automatically. You decide what the next version is; the tool only checks that the version number, CHANGELOG and tag agree.
- To save work in progress, use the usual `git add -A` and `git commit -m "message"`; you do not have to release every time. A release includes any uncommitted changes.
- To list versions: `git tag`. To look at an old version: `git checkout v0.5.2`, then `git checkout main` (or your branch name) to come back.
- The database, settings and backups live in `%APPDATA%\ToolTrack`, not in the project folder, so they never end up in git. `.gitignore` also excludes `.venv`, `build`, `dist`, `*.db` and `*.log`.
- `.gitattributes` keeps Windows line endings in `.bat` files, so they still run after a checkout from git.

### Database structure version

Independent of the software version, kept in the database as a sequence number (0001, 0002, …) and shown under Help → About. At startup the program checks it:

| Situation | Action |
|---|---|
| No database | Create a new one |
| Same version | Open it |
| Database older than the program | Back it up, then upgrade it automatically |
| Database newer than the program | Refuse to open it and ask for a newer program |

The rules for structure changes are in `src/tooltrack/core/migrations/README.md`.

---

## 5. Project structure

```
ToolTrack/
├─ run.bat / build_exe.bat / run_tests.bat / setup.bat
├─ release.bat / release.py  Release: commit and tag the version
├─ tooltrack.spec            PyInstaller build configuration
├─ run_tooltrack.py          Program entry point
├─ src/tooltrack/
│  ├─ version.py             Single source of the version number
│  ├─ main.py                Startup sequence
│  ├─ app/                   Shell: main window, settings, daily and weekly reports (the only place that reads all five modules)
│  ├─ core/                  Shared core: database, migrations, backup, time, configuration, Chinese/English text, export, CSV transfer, shared tables
│  │  ├─ workflow*.py        Rules and views shared by issues, tests and events (status, log, time statistics, tracking lists)
│  │  └─ migrations/         Database structure changes (one per module)
│  ├─ issues/                Module A: issues
│  ├─ runs/                  Module B: runs
│  ├─ sat/                   Module C: SAT tests
│  ├─ events/                Module D: events
│  ├─ actions/               Module E: actions
│  └─ probecards/            Module F: probe cards
└─ tests/                    Tests, one folder per module
```

Each module has its own `models.py` (tables), `service.py` (rules and calculations, no UI code) and `ui/` (views). Modules never import each other and depend only on the shared core. When Runs or SAT needs to open an issue, the main window passes the request to the Issues module. A test enforces this rule.

Issues, tests and events follow exactly the same status workflow, so its rules and views live in the shared core (`core/workflow.py`, `workflow_stats.py`, `workflow_widgets.py`, `workflow_views.py`). Each module builds on them and adds only its own fields, so a change to the workflow rules is made in one place and applies to all three.

To add interface text, write `tr("中文")` in the code and add the English to `core/i18n_en.py`. If one is missed, a test points it out.

---

## 6. Requirements and design decisions

Implemented from requirements document v0.3.4. Where the document was unclear, these decisions were made:

- The `pending_reason` column is named `pending_reason_id` (it stores an id).
- `pending_reasons` has an extra column, `requires_note`, which marks reasons that need a note (by default only "other"), instead of relying on the reason's name.
- `tools.customer_id` is not restricted by type; it is filled in automatically only when the type linked to the Pending reason matches the type of the tool's default party.
- When Pending uses a reason linked to a type, the party being waited on is required.
- `issues.created_at` stores the opening time (which can be entered after the fact); the actual time each entry was typed in is in `issue_log.created_at`.
- `closed_at` is set only on entering Closed and cleared on reopening; it is not set for Cancelled.
- Issues, tests and events cannot be deleted (set one opened by mistake to Cancelled); runs and retests can be deleted after confirmation.
- From the second retest on, the wait time counts from the end of the previous retest (the first counts from the end of the run).
- Summary statistics exclude cancelled issues; issues still open are counted up to now.
- Time statistics use calendar time, without excluding nights or weekends.
- The stale threshold (default 7 days) and the number of automatic backups kept (default 10) can both be changed in Settings.
- The default party types and Pending reasons are created in Chinese. They are data, not interface text, so they are not translated when the interface is switched to English; rename them in Settings if needed.
- There is no full-text search (FTS5); lists are filtered by keyword.

The SAT redesign in 0.2.0 (requested after requirements v0.3.4):

- One test has exactly one result; there are no longer sessions and item tables.
- Tests follow exactly the same status workflow as issues, plus a result field. A result is required before closing and is kept on reopening.
- The test tables are `sat_categories`, `sat_templates`, `sat_tests` and `sat_test_log`.
- The old `sat_sessions` and `sat_items` tables stay in the database unused (a MINOR version never drops tables); their items were copied into test records during the upgrade.
- Old data had dates without times, so converted opening times are set to 00:00 UTC on that date (8:00 in Taipei).

The Events module in 0.3.0 (requested after requirements v0.3.4):

- The event tables are `event_types`, `event_stages`, `events` and `event_log`.
- `events.party_id` is the party waited on while Pending (the same field as for issues); `events.related_party_id` is the party the event concerns. The two are kept separate.
- `event_log.stage_id` records the stage after that entry. Time spent in each stage is calculated from it on the fly and not stored.
- Planned dates are stored as local dates (`YYYY-MM-DD`), and whether one is overdue is judged against today in the configured time zone.
- Events cannot be linked to issues, because an event need not have a tool while an issue must.

---

## 7. Troubleshooting

- If the program shows an error message, send the developer the message and the last few dozen lines of `%APPDATA%\ToolTrack\tooltrack.log`.
- If `build_exe.bat` fails, scroll up to the first error message. Common causes are pip being unable to reach the internet (a company proxy) or antivirus software blocking the build.
- "The database was created by a newer version of the program" means the program on this PC is older than the database; use the newer version.

---

## 8. License

This project is licensed under the MIT License; see [`LICENSE`](LICENSE). In short, you may use, modify and distribute it freely as long as the copyright and license notice are kept, and the author gives no warranty.

The built .exe also contains third-party packages such as PySide6 (Qt, LGPL), SQLAlchemy, Alembic and openpyxl, each under its own license.

---

Developed with AI assistance.
